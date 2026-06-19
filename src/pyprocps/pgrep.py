#!/usr/bin/env python3
"""pgrep/pkill - look up or signal processes based on name and other attributes"""

import argparse
import grp
import os
import pwd
import re
import sys

HZ = os.sysconf('SC_CLK_TCK')
SIGNALS = {
    'HUP': 1, 'INT': 2, 'QUIT': 3, 'ILL': 4, 'TRAP': 5, 'ABRT': 6, 'BUS': 7,
    'FPE': 8, 'KILL': 9, 'USR1': 10, 'SEGV': 11, 'USR2': 12, 'PIPE': 13,
    'ALRM': 14, 'TERM': 15, 'STKFLT': 16, 'CHLD': 17, 'CONT': 18, 'STOP': 19,
    'TSTP': 20, 'TTIN': 21, 'TTOU': 22, 'URG': 23, 'XCPU': 24, 'XFSZ': 25,
    'VTALRM': 26, 'PROF': 27, 'WINCH': 28, 'IO': 29, 'PWR': 30, 'SYS': 31,
}


def parse_signal(text: str) -> int:
    value = text.strip()
    if value.startswith('-'):
        value = value[1:]
    if value.upper().startswith('SIG'):
        value = value[3:]
    if value.isdigit():
        return int(value)
    signum = SIGNALS.get(value.upper())
    if signum is None:
        raise ValueError(f'invalid signal: {text}')
    return signum


def is_signal_name(text: str) -> bool:
    value = text.upper()
    if value.startswith('SIG'):
        value = value[3:]
    return value in SIGNALS or text.isdigit()


def read_proc_stat(path: str) -> dict | None:
    try:
        with open(path) as handle:
            data = handle.read()
        left = data.index('(')
        right = data.rindex(')')
        rest = data[right + 2:].split()
        return {
            'comm': data[left + 1:right],
            'state': rest[0],
            'ppid': int(rest[1]),
            'pgrp': int(rest[2]),
            'session': int(rest[3]),
            'tty_nr': int(rest[4]),
            'starttime': int(rest[19]),
        }
    except (OSError, ValueError, IndexError):
        return None


def read_status(pid: int) -> dict:
    info = {'ruid': -1, 'euid': -1, 'rgid': -1, 'egid': -1}
    try:
        with open(f'/proc/{pid}/status') as handle:
            for line in handle:
                parts = line.split()
                if not parts:
                    continue
                if parts[0] == 'Uid:':
                    info['ruid'] = int(parts[1])
                    info['euid'] = int(parts[2])
                elif parts[0] == 'Gid:':
                    info['rgid'] = int(parts[1])
                    info['egid'] = int(parts[2])
    except (OSError, ValueError, IndexError):
        return info
    return info


def read_cmdline(pid: int) -> list[str]:
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as handle:
            data = handle.read().rstrip(b'\0')
        if not data:
            return []
        return [part.decode('utf-8', errors='replace') for part in data.split(b'\0') if part]
    except OSError:
        return []


def tty_name(tty_nr: int) -> str:
    if tty_nr == 0:
        return '?'
    major = (tty_nr >> 8) & 0xfff
    minor = (tty_nr & 0xff) | ((tty_nr >> 20) << 8)
    if major == 136:
        return f'pts/{minor}'
    if major == 4:
        return f'tty{minor}' if minor < 64 else f'ttyS{minor - 64}'
    return '?'


def read_tty(pid: int, tty_nr: int) -> str:
    try:
        target = os.readlink(f'/proc/{pid}/fd/0')
        if target.startswith('/dev/'):
            return target[5:]
    except OSError:
        pass
    return tty_name(tty_nr)


def uptime_seconds() -> float:
    try:
        with open('/proc/uptime') as handle:
            return float(handle.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def parse_int_set(text: str) -> set[int]:
    result = set()
    for part in text.split(','):
        if part:
            result.add(int(part))
    return result


def parse_user_set(text: str) -> set[int]:
    result = set()
    for part in text.split(','):
        if not part:
            continue
        if part.isdigit():
            result.add(int(part))
        else:
            result.add(pwd.getpwnam(part).pw_uid)
    return result


def parse_group_set(text: str) -> set[int]:
    result = set()
    for part in text.split(','):
        if not part:
            continue
        if part.isdigit():
            result.add(int(part))
        else:
            result.add(grp.getgrnam(part).gr_gid)
    return result


def parse_terminals(text: str) -> set[str]:
    result = set()
    for part in text.split(','):
        if part:
            result.add(part[5:] if part.startswith('/dev/') else part)
    return result


def read_pidfile(path: str) -> set[int]:
    with open(path) as handle:
        data = handle.read().strip().replace(',', ' ')
    return {int(part) for part in data.split() if part}


def ancestors() -> set[int]:
    result = set()
    pid = os.getpid()
    while pid > 1 and pid not in result:
        result.add(pid)
        stat = read_proc_stat(f'/proc/{pid}/stat')
        if not stat:
            break
        pid = stat['ppid']
    return result


def extract_signal(argv: list[str], mode: str) -> tuple[list[str], int]:
    signum = SIGNALS['TERM']
    args = list(argv)
    if mode == 'pkill' and len(args) > 1 and args[1].startswith('-') and args[1] not in {
        '-e', '--echo', '-f', '--full', '-g', '--pgroup', '-G', '--group', '-i', '--ignore-case',
        '-n', '--newest', '-o', '--oldest', '-O', '--older', '-p', '--pid', '-P', '--parent',
        '-s', '--session', '-t', '--terminal', '-u', '--euid', '-U', '--uid', '-x', '--exact',
        '-F', '--pidfile', '-r', '--runstates', '-A', '--ignore-ancestors', '-w', '--lightweight',
        '-l', '--list-name', '-a', '--list-full', '-v', '--inverse', '-d', '--delimiter', '--quiet',
        '-c', '--count', '-h', '--help', '--'
    }:
        signum = parse_signal(args[1])
        del args[1]
    elif mode == 'pkill':
        index = 1
        while index < len(args) - 1:
            if args[index] == '-s' and is_signal_name(args[index + 1]) and ',' not in args[index + 1]:
                signum = parse_signal(args[index + 1])
                del args[index:index + 2]
                break
            index += 1
    return args, signum


def compile_matcher(pattern: str | None, full: bool, exact: bool, ignore_case: bool):
    if pattern is None:
        return lambda proc: True
    flags = re.IGNORECASE if ignore_case else 0
    if exact:
        target = pattern.casefold() if ignore_case else pattern
        def matcher(proc: dict) -> bool:
            value = proc['fullcmd'] if full else proc['comm']
            if ignore_case:
                value = value.casefold()
            return value == target
        return matcher
    regex = re.compile(pattern, flags)
    def matcher(proc: dict) -> bool:
        value = proc['fullcmd'] if full else proc['comm']
        return regex.search(value) is not None
    return matcher


def collect_processes() -> list[dict]:
    procs = []
    for entry in os.listdir('/proc'):
        if not entry.isdigit():
            continue
        pid = int(entry)
        stat = read_proc_stat(f'/proc/{pid}/stat')
        if not stat:
            continue
        status = read_status(pid)
        args = read_cmdline(pid)
        fullcmd = ' '.join(args) if args else f'[{stat["comm"]}]'
        procs.append({
            'pid': pid,
            'comm': stat['comm'],
            'state': stat['state'],
            'ppid': stat['ppid'],
            'pgrp': stat['pgrp'],
            'session': stat['session'],
            'tty_nr': stat['tty_nr'],
            'tty': read_tty(pid, stat['tty_nr']),
            'starttime': stat['starttime'],
            'ruid': status['ruid'],
            'euid': status['euid'],
            'rgid': status['rgid'],
            'egid': status['egid'],
            'fullcmd': fullcmd,
        })
    return procs


def thread_ids(pid: int) -> list[int]:
    try:
        return [int(entry) for entry in sorted(os.listdir(f'/proc/{pid}/task'), key=int)]
    except OSError:
        return [pid]


def main() -> int:
    mode = 'pkill' if os.path.basename(sys.argv[0]).startswith('pkill') else 'pgrep'
    try:
        argv, signum = extract_signal(sys.argv, mode)
    except ValueError as exc:
        print(f'{mode}: {exc}', file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('-f', '--full', action='store_true')
    parser.add_argument('-g', '--pgroup')
    parser.add_argument('-G', '--group')
    parser.add_argument('-i', '--ignore-case', action='store_true')
    parser.add_argument('-n', '--newest', action='store_true')
    parser.add_argument('-o', '--oldest', action='store_true')
    parser.add_argument('-O', '--older', type=float)
    parser.add_argument('-p', '--pid')
    parser.add_argument('-P', '--parent')
    parser.add_argument('-s', '--session')
    parser.add_argument('-t', '--terminal')
    parser.add_argument('-u', '--euid')
    parser.add_argument('-U', '--uid')
    parser.add_argument('-x', '--exact', action='store_true')
    parser.add_argument('-F', '--pidfile')
    parser.add_argument('-r', '--runstates')
    parser.add_argument('-A', '--ignore-ancestors', action='store_true')
    parser.add_argument('-w', '--lightweight', action='store_true')
    parser.add_argument('-h', '--help', action='help')
    parser.add_argument('pattern', nargs='?')
    if mode == 'pgrep':
        parser.add_argument('-l', '--list-name', action='store_true')
        parser.add_argument('-a', '--list-full', action='store_true')
        parser.add_argument('-v', '--inverse', action='store_true')
        parser.add_argument('-d', '--delimiter', default='\n')
        parser.add_argument('--quiet', action='store_true')
        parser.add_argument('-c', '--count', action='store_true')
    else:
        parser.add_argument('-e', '--echo', action='store_true')
    args = parser.parse_args(argv[1:])
    if args.newest and args.oldest:
        print(f'{mode}: -n and -o are mutually exclusive', file=sys.stderr)
        return 1
    has_criteria = any([
        args.pattern, args.pid, args.parent, args.pgroup, args.session,
        args.group, args.euid, args.uid, args.terminal, args.pidfile,
        args.runstates, args.older is not None, args.newest, args.oldest,
    ])
    if not has_criteria:
        print(f'{mode}: no matching criteria specified', file=sys.stderr)
        print(f"Try `{mode} --help' for more information.", file=sys.stderr)
        return 2
    try:
        pids = parse_int_set(args.pid) if args.pid else None
        parents = parse_int_set(args.parent) if args.parent else None
        pgrps = parse_int_set(args.pgroup) if args.pgroup else None
        sessions = parse_int_set(args.session) if args.session else None
        rgids = parse_group_set(args.group) if args.group else None
        euids = parse_user_set(args.euid) if args.euid else None
        ruids = parse_user_set(args.uid) if args.uid else None
        ttys = parse_terminals(args.terminal) if args.terminal else None
        pidfile = read_pidfile(args.pidfile) if args.pidfile else None
        matcher = compile_matcher(args.pattern, args.full, args.exact, args.ignore_case)
    except (OSError, KeyError, ValueError, re.error) as exc:
        print(f'{mode}: {exc}', file=sys.stderr)
        return 1
    state_set = set(args.runstates.replace(',', '')) if args.runstates else None
    ignore_set = ancestors() if args.ignore_ancestors else set()
    now_uptime = uptime_seconds()
    matches = []
    for proc in collect_processes():
        if proc['pid'] in ignore_set:
            continue
        if pids is not None and proc['pid'] not in pids:
            continue
        if pidfile is not None and proc['pid'] not in pidfile:
            continue
        if parents is not None and proc['ppid'] not in parents:
            continue
        if pgrps is not None and proc['pgrp'] not in pgrps:
            continue
        if sessions is not None and proc['session'] not in sessions:
            continue
        if rgids is not None and proc['rgid'] not in rgids:
            continue
        if euids is not None and proc['euid'] not in euids:
            continue
        if ruids is not None and proc['ruid'] not in ruids:
            continue
        if ttys is not None and proc['tty'] not in ttys:
            continue
        if state_set is not None and proc['state'] not in state_set:
            continue
        if args.older is not None:
            age = now_uptime - (proc['starttime'] / HZ)
            if age < args.older:
                continue
        matched = matcher(proc)
        if mode == 'pgrep' and args.inverse:
            matched = not matched
        if matched:
            matches.append(proc)
    if args.newest:
        matches = [max(matches, key=lambda proc: proc['starttime'])] if matches else []
    elif args.oldest:
        matches = [min(matches, key=lambda proc: proc['starttime'])] if matches else []
    selected = []
    seen = set()
    for proc in sorted(matches, key=lambda item: item['pid']):
        ids = thread_ids(proc['pid']) if args.lightweight else [proc['pid']]
        for ident in ids:
            if ident in seen:
                continue
            seen.add(ident)
            selected.append((ident, proc))
    if mode == 'pgrep':
        if args.count:
            if not args.quiet:
                print(len(selected))
            return 0 if selected else 1
        if not args.quiet and selected:
            rows = []
            for ident, proc in selected:
                if args.list_full:
                    rows.append(f'{ident} {proc["fullcmd"]}')
                elif args.list_name:
                    rows.append(f'{ident} {proc["comm"]}')
                else:
                    rows.append(str(ident))
            sys.stdout.write(args.delimiter.join(rows) + '\n')
        return 0 if selected else 1
    signaled = 0
    failed = False
    for ident, proc in selected:
        try:
            os.kill(ident, signum)
            signaled += 1
            if args.echo:
                print(f'{ident} {proc["comm"]}')
        except OSError as exc:
            print(f'pkill: {ident}: {exc}', file=sys.stderr)
            failed = True
    if signaled == 0:
        return 1
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
