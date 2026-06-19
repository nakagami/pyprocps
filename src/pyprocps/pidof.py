#!/usr/bin/env python3
"""pidof - find the process ID of a running program"""

import getopt
import os
import sys


def read_cmdline(pid: int) -> list[str]:
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as handle:
            data = handle.read().rstrip(b'\0')
        if not data:
            return []
        return [part.decode('utf-8', errors='replace') for part in data.split(b'\0') if part]
    except OSError:
        return []


def read_comm(pid: int) -> str:
    try:
        with open(f'/proc/{pid}/stat') as handle:
            data = handle.read()
        start = data.index('(')
        end = data.rindex(')')
        return data[start + 1:end]
    except (OSError, ValueError):
        return ''


def read_exe(pid: int) -> str:
    try:
        return os.readlink(f'/proc/{pid}/exe')
    except OSError:
        return ''


def read_root(pid: int) -> str:
    try:
        return os.readlink(f'/proc/{pid}/root')
    except OSError:
        return ''


def parse_pid_list(text: str) -> set[int]:
    result = set()
    for part in text.replace(';', ',').replace(':', ',').split(','):
        if not part:
            continue
        if part == '%PPID':
            result.add(os.getppid())
        else:
            result.add(int(part))
    return result


def matches(name: str, cmdline: list[str], exe: str, comm: str, include_scripts: bool, with_workers: bool) -> bool:
    candidates = set()
    full_name = name
    base_name = os.path.basename(name)
    if cmdline:
        arg0 = cmdline[0]
        # processes starting with '-' are login shells
        if arg0.startswith('-'):
            arg0 = arg0[1:]
        candidates.update({arg0, os.path.basename(arg0)})
        # if arg0 contains a space, process probably uses setproctitle; match against comm
        if ' ' in arg0 and comm:
            candidates.add(comm)
    if exe:
        candidates.update({exe, os.path.basename(exe)})
    if include_scripts and len(cmdline) > 1:
        candidates.update({cmdline[1], os.path.basename(cmdline[1])})
    if with_workers and not cmdline and comm:
        candidates.update({comm, os.path.basename(comm)})
    return full_name in candidates or base_name in candidates


def process_ids(pid: int, lightweight: bool) -> list[int]:
    if not lightweight:
        return [pid]
    try:
        return [int(entry) for entry in sorted(os.listdir(f'/proc/{pid}/task'), key=int)]
    except OSError:
        return [pid]


def print_usage(fp=sys.stdout) -> None:
    prog = os.path.basename(sys.argv[0])
    print('\nUsage:', file=fp)
    print(f' {prog} [options] [program [...]]\n', file=fp)
    print('Options:', file=fp)
    print(' -s, --single-shot         return one PID only', file=fp)
    print(' -c, --check-root          omit processes with different root', file=fp)
    print(' -q,                       quiet mode, only set the exit code', file=fp)
    print(' -w, --with-workers        show kernel workers too', file=fp)
    print(' -x                        also find shells running the named scripts', file=fp)
    print(' -o, --omit-pid <PID,...>  omit processes with PID', file=fp)
    print(' -t, --lightweight         list threads too', file=fp)
    print(' -S, --separator SEP       use SEP as separator put between PIDs', file=fp)
    print(' -h, --help     display this help and exit', file=fp)
    print(' -V, --version  output version information and exit', file=fp)
    print('\nFor more details see pidof(1).', file=fp)


def main() -> int:
    opt_single_shot = False
    opt_scripts_too = False
    opt_check_root = False
    opt_with_workers = False
    opt_lightweight = False
    opt_quiet = False
    separator = ' '
    omit_pids: set[int] = set()

    # pre-scan for -h/--help and -V/--version to match C getopt behaviour
    # where -h triggers exit before remaining bundled chars are processed
    for arg in sys.argv[1:]:
        if arg == '--':
            break
        if arg in ('--help', '--version'):
            break
        if arg.startswith('-') and not arg.startswith('--'):
            if 'h' in arg[1:]:
                print_usage()
                return 0
            if 'V' in arg[1:]:
                print('pidof from pyprocps')
                return 0

    try:
        opts, names = getopt.getopt(
            sys.argv[1:],
            'scd:nqxwtmo:S:Vh',
            ['single-shot', 'check-root', 'omit-pid=', 'separator=',
             'quiet', 'with-workers', 'lightweight', 'help', 'version'],
        )
    except getopt.GetoptError as e:
        print(f'pidof: {e}', file=sys.stderr)
        print_usage(sys.stderr)
        return 1

    for opt, arg in opts:
        if opt in ('-s', '--single-shot'):
            opt_single_shot = True
        elif opt in ('-c', '--check-root'):
            if os.geteuid() == 0:
                opt_check_root = True
        elif opt in ('-q', '--quiet'):
            opt_quiet = True
            opt_single_shot = True
        elif opt in ('-x',):
            opt_scripts_too = True
        elif opt in ('-w', '--with-workers'):
            opt_with_workers = True
        elif opt in ('-t', '--lightweight'):
            opt_lightweight = True
        elif opt in ('-o', '--omit-pid'):
            try:
                omit_pids |= parse_pid_list(arg)
            except ValueError:
                print(f'pidof: illegal omit pid value ({arg})', file=sys.stderr)
                return 1
        elif opt in ('-S', '-d', '--separator'):
            separator = arg
        elif opt in ('-V', '--version'):
            print('pidof from pyprocps')
            return 0
        elif opt in ('-h', '--help'):
            print_usage()
            return 0

    self_root = read_root(os.getpid()) if opt_check_root else ''
    found = []
    seen: set[int] = set()

    for entry in sorted((name for name in os.listdir('/proc') if name.isdigit()), key=int):
        pid = int(entry)
        if pid in omit_pids:
            continue
        if opt_check_root and read_root(pid) != self_root:
            continue
        cmdline = read_cmdline(pid)
        comm = read_comm(pid)
        if not cmdline and not opt_with_workers:
            continue
        exe = read_exe(pid)
        if not any(matches(name, cmdline, exe, comm, opt_scripts_too, opt_with_workers) for name in names):
            continue
        for proc_id in process_ids(pid, opt_lightweight):
            if proc_id in omit_pids or proc_id in seen:
                continue
            seen.add(proc_id)
            found.append(proc_id)
            if opt_single_shot:
                break
        if opt_single_shot and found:
            break

    if found and not opt_quiet:
        print(separator.join(str(pid) for pid in found))
    return 0 if found else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
