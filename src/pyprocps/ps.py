#!/usr/bin/env python3
"""ps - report a snapshot of current processes"""

# /proc/[pid]/stat, /proc/[pid]/status, /proc/[pid]/cmdline
# /proc/stat (btime), /proc/meminfo

import os
import pwd
import time

HZ        = os.sysconf('SC_CLK_TCK')
PAGE_SIZE = os.sysconf('SC_PAGE_SIZE')

_uid_cache: dict = {}


def uid_to_user(uid: int) -> str:
    if uid not in _uid_cache:
        try:
            _uid_cache[uid] = pwd.getpwuid(uid).pw_name
        except KeyError:
            _uid_cache[uid] = str(uid)
    return _uid_cache[uid]


def read_boot_time() -> int:
    with open('/proc/stat') as f:
        for line in f:
            if line.startswith('btime'):
                return int(line.split()[1])
    return 0


def read_meminfo() -> dict:
    info = {}
    with open('/proc/meminfo') as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2:
                info[parts[0].rstrip(':')] = int(parts[1])
    return info


def read_process_stat(pid: int) -> dict | None:
    try:
        with open(f'/proc/{pid}/stat') as f:
            data = f.read()
        c_start = data.index('(')
        c_end   = data.rindex(')')
        comm    = data[c_start + 1:c_end]
        rest    = data[c_end + 2:].split()
        # field offsets (0-indexed from rest[]):
        # 0=state 1=ppid 2=pgrp 3=session 4=tty_nr 5=tpgid 6=flags
        # 11=utime 12=stime 15=priority 16=nice 17=num_threads
        # 19=starttime 20=vsize(bytes) 21=rss(pages)
        return {
            'pid':         pid,
            'comm':        comm,
            'state':       rest[0],
            'pgrp':        int(rest[2]),
            'session':     int(rest[3]),
            'tty_nr':      int(rest[4]),
            'tpgid':       int(rest[5]),
            'utime':       int(rest[11]),
            'stime':       int(rest[12]),
            'nice':        int(rest[16]),
            'num_threads': int(rest[17]),
            'starttime':   int(rest[19]),
            'vsize':       int(rest[20]),
            'rss':         int(rest[21]),
        }
    except (OSError, ValueError, IndexError):
        return None


def read_process_status(pid: int) -> dict | None:
    try:
        info = {}
        with open(f'/proc/{pid}/status') as f:
            for line in f:
                parts = line.split()
                if not parts:
                    continue
                key = parts[0].rstrip(':')
                if key == 'Uid':
                    info['uid'] = int(parts[1])
                elif key == 'VmRSS':
                    info['vmrss'] = int(parts[1])
                elif key == 'VmSize':
                    info['vmsize'] = int(parts[1])
                elif key == 'VmLck':
                    info['vmlck'] = int(parts[1])
        return info
    except (OSError, ValueError, IndexError):
        return None


def read_process_cmdline(pid: int) -> str:
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            data = f.read()
        if data:
            # Split on null bytes (arg separator), join with space, keep trailing
            # space if present in the last arg (some daemons modify their cmdline)
            args = data.rstrip(b'\x00').split(b'\x00')
            return b' '.join(args).decode('utf-8', errors='replace')
    except OSError:
        pass
    return ''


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


def stat_flags(s: dict, pid: int, vmlck: int = 0) -> str:
    """Build STAT string: state + modifier flags."""
    flags = s['state']
    if s['nice'] < 0:
        flags += '<'
    elif s['nice'] > 0:
        flags += 'N'
    if vmlck > 0:
        flags += 'L'
    if pid == s['session']:
        flags += 's'
    if s['num_threads'] > 1:
        flags += 'l'
    if s['tpgid'] != -1 and s['pgrp'] == s['tpgid']:
        flags += '+'
    return flags


def fmt_start(starttime: int, boot_time: int) -> str:
    """Format start time: HH:MM today, MonD this year, YYYY otherwise."""
    start_dt = time.localtime(boot_time + starttime / HZ)
    now      = time.localtime()
    if start_dt.tm_yday == now.tm_yday and start_dt.tm_year == now.tm_year:
        return time.strftime('%H:%M', start_dt)
    if start_dt.tm_year == now.tm_year:
        return f"{time.strftime('%b', start_dt)}{start_dt.tm_mday}"
    return str(start_dt.tm_year)


def fmt_time(utime: int, stime: int) -> str:
    """Format cumulative CPU time as mm:ss (ps aux style)."""
    total = (utime + stime) // HZ
    return f'{total // 60}:{total % 60:02d}'


def fmt_time_hhmmss(utime: int, stime: int) -> str:
    """Format cumulative CPU time as HH:MM:SS (default ps style)."""
    total = (utime + stime) // HZ
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f'{h:02d}:{m:02d}:{s:02d}'


def cpu_pct(utime: int, stime: int, starttime: int, boot_time: int) -> float:
    """Lifetime %CPU."""
    elapsed = time.time() - (boot_time + starttime / HZ)
    if elapsed <= 0:
        return 0.0
    return min(100.0 * (utime + stime) / HZ / elapsed, 999.9)


def fmt_user(user: str) -> str:
    """Truncate username to 8 chars; if longer, show first 7 + '+'."""
    if len(user) > 8:
        return user[:7] + '+'
    return user



#  USER    (8, left)  PID (8, right)
#  %CPU %MEM (5 each)  VSZ (7)  RSS (6)
#  TTY (10: space + 9 left)  STAT (4 left)
#  START (6: space + 5)  TIME (7: 3 spaces + 4 right)  COMMAND

HEADER = (
    f"{'USER':<8}{'PID':>8}"
    f" {'%CPU':>4} {'%MEM':>4}"
    f" {'VSZ':>6} {'RSS':>5}"
    f" {'TTY':<9}{'STAT':<4}"
    f" {'START':<5}{'TIME':>7}"
    f" COMMAND"
)


def fmt_row(p: dict) -> str:
    # Build fixed-width prefix: USER+PID+%CPU+%MEM+VSZ+RSS = up to pos 38 (normal)
    prefix = (
        f"{fmt_user(p['user']):<8}{p['pid']:>8}"
        f" {p['cpu_pct']:>4.1f} {p['mem_pct']:>4.1f}"
        f" {p['vsz']:>6} {p['rss']:>5}"
    )
    # STAT is always at column 49; TTY fills whatever space is left before it
    STAT_COL = 49
    tty_area = STAT_COL - len(prefix)          # chars available for " TTY..."
    tty_field = max(tty_area - 1, 1)           # minus 1 for the separator space
    return (
        f"{prefix}"
        f" {p['tty']:<{tty_field}}{p['stat']:<4}"
        f" {p['start']:<5}{p['time']:>7}"
        f" {p['cmd']}"
    )


def collect_processes(boot_time: int, total_mem_kb: int) -> list:
    procs = []
    for pid in sorted(int(n) for n in os.listdir('/proc') if n.isdigit()):
        stat = read_process_stat(pid)
        if stat is None:
            continue
        status = read_process_status(pid)
        if status is None:
            continue

        uid  = status.get('uid', 0)
        vsz  = status.get('vmsize', stat['vsize'] // 1024)
        rss  = status.get('vmrss',  stat['rss'] * PAGE_SIZE // 1024)

        cmdline = read_process_cmdline(pid)
        if not cmdline:
            cmdline = f'[{stat["comm"]}]'

        procs.append({
            'user':    uid_to_user(uid),
            'pid':     pid,
            'comm':    stat['comm'],
            'utime':   stat['utime'],
            'stime':   stat['stime'],
            'cpu_pct': cpu_pct(stat['utime'], stat['stime'],
                               stat['starttime'], boot_time),
            'mem_pct': (rss * 1000 // total_mem_kb) / 10.0 if total_mem_kb else 0.0,
            'vsz':     vsz,
            'rss':     rss,
            'tty':     tty_name(stat['tty_nr']),
            'stat':    stat_flags(stat, pid, status.get('vmlck', 0)),
            'start':   fmt_start(stat['starttime'], boot_time),
            'time':    fmt_time(stat['utime'], stat['stime']),
            'cmd':     cmdline,
        })
    return procs


def current_tty() -> str:
    """Return the tty name of the calling process (e.g. 'pts/1')."""
    try:
        full = os.ttyname(0)          # e.g. /dev/pts/1
        # strip /dev/ prefix
        if full.startswith('/dev/'):
            return full[5:]
        return full
    except OSError:
        pass
    # Fallback: read from /proc/self/stat
    stat = read_process_stat(os.getpid())
    if stat:
        return tty_name(stat['tty_nr'])
    return '?'


# ── ax format (ps ax / ps x) ──────────────────────────────────────────────────

HEADER_AX = f"{'PID':>5} {'TTY':<9} {'STAT':<4} {'TIME':>8} COMMAND"


def fmt_row_ax(p: dict) -> str:
    t = fmt_time(p['utime'], p['stime'])
    return f"{p['pid']:>5} {p['tty']:<9} {p['stat']:<4} {t:>8} {p['cmd']}"


# ── default format (ps with no args) ─────────────────────────────────────────

HEADER_DEFAULT = f"{'PID':>5} {'TTY':<9} {'TIME':>8} CMD"


def fmt_row_default(p: dict) -> str:
    t = fmt_time_hhmmss(p['utime'], p['stime'])
    return f"{p['pid']:>5} {p['tty']:<9} {t:>8} {p['comm']}"


def main():
    import argparse
    parser = argparse.ArgumentParser(description='report process status',
                                     add_help=False)
    # Support bare 'aux' positional as well as '-aux' / '-a' etc.
    parser.add_argument('options', nargs='?', default='')
    parser.add_argument('-h', '--help', action='store_true')
    args, _ = parser.parse_known_args()

    # Parse flags: a/x/e = show all processes; u = full format (aux style)
    raw = ' '.join([args.options] + _).replace('-', '')
    show_all  = 'a' in raw or 'x' in raw or 'e' in raw
    show_user = 'u' in raw

    boot_time    = read_boot_time()
    total_mem_kb = read_meminfo().get('MemTotal', 1)
    procs        = collect_processes(boot_time, total_mem_kb)

    if show_user:
        # aux / u style: full format with USER, %CPU, %MEM, VSZ, RSS, START
        print(HEADER)
        for p in procs:
            print(fmt_row(p))
    elif show_all:
        # ax / x style: PID TTY STAT TIME COMMAND for all processes
        print(HEADER_AX)
        for p in procs:
            print(fmt_row_ax(p))
    else:
        # Default: PID TTY TIME CMD, only processes on the same TTY
        my_tty = current_tty()
        print(HEADER_DEFAULT)
        for p in procs:
            if p['tty'] == my_tty:
                print(fmt_row_default(p))


if __name__ == '__main__':
    main()
