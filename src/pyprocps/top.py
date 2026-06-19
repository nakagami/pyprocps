#!/usr/bin/env python3
"""top - display Linux processes"""

# /proc/uptime, /proc/loadavg, /proc/stat, /proc/meminfo
# /proc/[pid]/stat, /proc/[pid]/status, /proc/[pid]/cmdline

import curses
import os
import pwd
import time
import argparse

HZ = os.sysconf('SC_CLK_TCK')        # typically 100
PAGE_SIZE = os.sysconf('SC_PAGE_SIZE')  # typically 4096


# ── /proc readers ─────────────────────────────────────────────────────────────

def read_uptime():
    """Return uptime in seconds."""
    with open('/proc/uptime') as f:
        return float(f.read().split()[0])


def read_loadavg():
    """Return (load1, load5, load15)."""
    with open('/proc/loadavg') as f:
        p = f.read().split()
        return float(p[0]), float(p[1]), float(p[2])


def read_cpu_stats():
    """Return list of (name, [user, nice, system, idle, iowait, irq, softirq, steal])."""
    cpus = []
    with open('/proc/stat') as f:
        for line in f:
            if not line.startswith('cpu'):
                break
            parts = line.split()
            vals = [int(x) for x in parts[1:9]]
            while len(vals) < 8:
                vals.append(0)
            cpus.append((parts[0], vals))
    return cpus


def read_meminfo():
    """Return dict of /proc/meminfo values (kB)."""
    info = {}
    with open('/proc/meminfo') as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2:
                info[parts[0].rstrip(':')] = int(parts[1])
    return info


def read_process_stat(pid):
    """Parse /proc/[pid]/stat. Returns dict or None on error."""
    try:
        with open(f'/proc/{pid}/stat') as f:
            data = f.read()

        # comm may contain spaces; find the outermost parentheses
        c_start = data.index('(')
        c_end = data.rindex(')')
        comm = data[c_start + 1:c_end]
        rest = data[c_end + 2:].split()

        # field numbers from man proc(5), adjusted for stripped pid+comm:
        # rest[0]=state, rest[11]=utime, rest[12]=stime, rest[15]=priority,
        # rest[16]=nice, rest[17]=num_threads, rest[19]=starttime,
        # rest[20]=vsize (bytes), rest[21]=rss (pages)
        return {
            'pid':     pid,
            'comm':    comm,
            'state':   rest[0],
            'utime':   int(rest[11]),
            'stime':   int(rest[12]),
            'priority': int(rest[15]),
            'nice':    int(rest[16]),
            'vsize':   int(rest[20]),   # bytes
            'rss':     int(rest[21]),   # pages
        }
    except (OSError, ValueError, IndexError):
        return None


def read_process_status(pid):
    """Parse /proc/[pid]/status. Returns dict or None on error."""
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
                    info['vmrss'] = int(parts[1])      # kB
                elif key == 'VmSize':
                    info['vmsize'] = int(parts[1])     # kB
                elif key == 'RssFile':
                    info['rssfile'] = int(parts[1])    # kB
                elif key == 'RssShmem':
                    info['rssshmem'] = int(parts[1])   # kB
        return info
    except (OSError, ValueError, IndexError):
        return None


def get_all_pids():
    return [int(n) for n in os.listdir('/proc') if n.isdigit()]


# ── formatting helpers ─────────────────────────────────────────────────────────

_uid_cache: dict = {}


def uid_to_user(uid: int) -> str:
    if uid not in _uid_cache:
        try:
            _uid_cache[uid] = pwd.getpwuid(uid).pw_name
        except KeyError:
            _uid_cache[uid] = str(uid)
    return _uid_cache[uid]


def fmt_mem(kib: int) -> str:
    """Format kB value the way top does (k/m/g suffix)."""
    if kib < 1000:
        return str(kib)
    if kib < 1024 * 1024:
        return f'{kib / 1024:.1f}m'
    return f'{kib / 1024 / 1024:.1f}g'


def fmt_time(jiffies: int) -> str:
    """Format cumulative CPU time as mm:ss.cc."""
    cs = jiffies * 100 // HZ
    hundredths = cs % 100
    total_s = cs // 100
    secs = total_s % 60
    mins = total_s // 60
    return f'{mins:2d}:{secs:02d}.{hundredths:02d}'


def fmt_uptime(seconds: float) -> str:
    days = int(seconds // 86400)
    rem = seconds % 86400
    hours = int(rem // 3600)
    mins = int((rem % 3600) // 60)
    if days:
        return f'{days} day{"s" if days > 1 else ""}, {hours:2d}:{mins:02d}'
    if hours:
        return f'{hours:2d}:{mins:02d}'
    return f'{mins} min'


def count_users() -> int:
    """Count logged-in users via /var/run/utmp (struct utmp, 384 bytes each)."""
    try:
        import struct
        UTMP_SIZE = 384
        USER_PROCESS = 7
        users = set()
        with open('/var/run/utmp', 'rb') as f:
            while True:
                rec = f.read(UTMP_SIZE)
                if len(rec) < UTMP_SIZE:
                    break
                ut_type = struct.unpack_from('h', rec, 0)[0]
                if ut_type == USER_PROCESS:
                    ut_user = rec[44:76].rstrip(b'\x00').decode('utf-8', errors='replace')
                    ut_line = rec[76:108].rstrip(b'\x00').decode('utf-8', errors='replace')
                    users.add((ut_user, ut_line))
        return len(users) or 1
    except OSError:
        return 1


# ── process data collection ────────────────────────────────────────────────────

def collect_processes(prev_cpu_times: dict, total_cpu_delta: int) -> list:
    """Return list of process info dicts."""
    procs = []
    for pid in get_all_pids():
        stat = read_process_stat(pid)
        if stat is None:
            continue
        status = read_process_status(pid)
        if status is None:
            continue

        uid = status.get('uid', 0)
        virt = status.get('vmsize', stat['vsize'] // 1024)
        res  = status.get('vmrss',  stat['rss'] * PAGE_SIZE // 1024)
        shr  = status.get('rssfile', 0) + status.get('rssshmem', 0)

        pr_val = stat['priority']
        pr_str = 'rt' if pr_val == -100 else str(pr_val)

        curr_time = stat['utime'] + stat['stime']
        delta = curr_time - prev_cpu_times.get(pid, curr_time)
        cpu_pct = 100.0 * delta / total_cpu_delta if total_cpu_delta > 0 else 0.0

        # Default display: use short comm name (like real top), not full cmdline
        cmd_display = stat['comm']

        procs.append({
            'pid':          pid,
            'user':         uid_to_user(uid),
            'pr':           pr_str,
            'ni':           stat['nice'],
            'virt':         virt,
            'res':          res,
            'shr':          shr,
            'state':        stat['state'],
            'cpu_pct':      cpu_pct,
            'mem_pct':      0.0,   # filled by caller
            'time_jiffies': curr_time,
            'cmd':          cmd_display,
            'utime':        stat['utime'],
            'stime':        stat['stime'],
        })
    return procs


# ── summary builders ───────────────────────────────────────────────────────────

def build_header_lines(prev_cpu: list, curr_cpu: list, meminfo: dict,
                       processes: list) -> list[str]:
    """Return the 6 summary lines shown at the top of top output."""
    # line 1: uptime / load
    uptime_secs = read_uptime()
    load1, load5, load15 = read_loadavg()
    now = time.strftime('%H:%M:%S')
    n_users = count_users()
    line1 = (f'top - {now} up {fmt_uptime(uptime_secs)}, '
             f' {n_users} user{"s" if n_users != 1 else ""}, '
             f' load average: {load1:.2f}, {load5:.2f}, {load15:.2f}')

    # line 2: task counts
    total  = len(processes)
    run    = sum(1 for p in processes if p['state'] == 'R')
    sleep  = sum(1 for p in processes if p['state'] in ('S', 'D', 'I'))
    stop   = sum(1 for p in processes if p['state'] == 'T')
    zombie = sum(1 for p in processes if p['state'] == 'Z')
    line2 = (f'Tasks: {total:3d} total,  {run:3d} running, '
             f'{sleep:3d} sleeping,  {stop:3d} stopped,  {zombie:3d} zombie')

    # line 3: CPU percentages
    prev_agg = next((v for n, v in prev_cpu if n == 'cpu'), [0] * 8)
    curr_agg = next((v for n, v in curr_cpu if n == 'cpu'), [0] * 8)
    dt = sum(curr_agg) - sum(prev_agg)
    if dt > 0:
        def pct(i): return 100.0 * (curr_agg[i] - prev_agg[i]) / dt
        us, ni, sy, id_, wa, hi, si, st = (pct(0), pct(1), pct(2), pct(3),
                                            pct(4), pct(5), pct(6), pct(7))
    else:
        us = ni = sy = id_ = wa = hi = si = st = 0.0
    line3 = (f'%Cpu(s): {us:4.1f} us, {sy:4.1f} sy, {ni:4.1f} ni, '
             f'{id_:4.1f} id, {wa:4.1f} wa, {hi:4.1f} hi, {si:4.1f} si, {st:4.1f} st')

    # lines 4-5: memory
    total_mib = meminfo.get('MemTotal', 0) / 1024
    free_mib  = meminfo.get('MemFree',  0) / 1024
    buf_cache  = (meminfo.get('Buffers', 0) + meminfo.get('Cached', 0)) / 1024
    used_mib  = total_mib - free_mib - buf_cache
    avail_mib = meminfo.get('MemAvailable', 0) / 1024
    line4 = (f'MiB Mem : {total_mib:8.1f} total, {free_mib:8.1f} free, '
             f'{used_mib:8.1f} used, {buf_cache:8.1f} buff/cache')

    sw_total = meminfo.get('SwapTotal', 0) / 1024
    sw_free  = meminfo.get('SwapFree',  0) / 1024
    sw_used  = sw_total - sw_free
    line5 = (f'MiB Swap: {sw_total:8.1f} total, {sw_free:8.1f} free, '
             f'{sw_used:8.1f} used. {avail_mib:8.1f} avail Mem')

    return [line1, line2, line3, line4, line5]


PROC_HEADER = (f"{'PID':>7} {'USER':<9} {'PR':>3} {'NI':>3} "
               f"{'VIRT':>7} {'RES':>6} {'SHR':>6} {'S':1} "
               f"{'%CPU':>5} {'%MEM':>5} {'TIME+':>9} COMMAND")

# Number of columns before the COMMAND field
_PROC_HEADER_PREFIX_LEN = len(PROC_HEADER) - len('COMMAND')


def _cmd_col_width(total_cols: int) -> int:
    # Use cols-1 to avoid terminal line-wrap at last column (matches original top)
    return max(total_cols - 1 - _PROC_HEADER_PREFIX_LEN, 8)


def fmt_proc_row(p: dict, col_width: int) -> str:
    cmd = p['cmd']
    if len(cmd) > col_width:
        cmd = cmd[:col_width - 1] + '+'
    return (f"{p['pid']:>7} {p['user']:<9.9} {p['pr']:>3} {p['ni']:>3} "
            f"{fmt_mem(p['virt']):>7} {fmt_mem(p['res']):>6} {fmt_mem(p['shr']):>6} "
            f"{p['state']:1} {p['cpu_pct']:>5.1f} {p['mem_pct']:>5.1f} "
            f"{fmt_time(p['time_jiffies']):>9} {cmd}")


# ── interactive (curses) mode ──────────────────────────────────────────────────

SORT_KEYS = {'P': 'cpu_pct', 'M': 'mem_pct', 'T': 'time_jiffies'}


def interactive_top(stdscr, delay: float):
    curses.curs_set(0)
    curses.use_default_colors()
    if curses.has_colors():
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_WHITE)  # header bar
    stdscr.nodelay(True)
    stdscr.timeout(int(delay * 1000))

    sort_key = 'cpu_pct'
    prev_cpu = read_cpu_stats()
    prev_times: dict = {}

    while True:
        curr_cpu = read_cpu_stats()
        cpu_agg_prev = next((v for n, v in prev_cpu if n == 'cpu'), [0] * 8)
        cpu_agg_curr = next((v for n, v in curr_cpu if n == 'cpu'), [0] * 8)
        total_delta = sum(cpu_agg_curr) - sum(cpu_agg_prev)

        meminfo = read_meminfo()
        total_mem_kb = meminfo.get('MemTotal', 1)

        procs = collect_processes(prev_times, total_delta)
        for p in procs:
            p['mem_pct'] = 100.0 * p['res'] / total_mem_kb

        prev_times = {p['pid']: p['utime'] + p['stime'] for p in procs}

        procs.sort(key=lambda p: p[sort_key], reverse=True)

        rows, cols = stdscr.getmaxyx()
        stdscr.erase()
        row = 0

        for line in build_header_lines(prev_cpu, curr_cpu, meminfo, procs):
            stdscr.addnstr(row, 0, line, cols - 1)
            row += 1

        prev_cpu = curr_cpu

        row += 1  # blank line between summary and process list

        try:
            stdscr.addnstr(row, 0, PROC_HEADER, cols - 1,
                           curses.color_pair(1) | curses.A_BOLD)
        except curses.error:
            pass
        row += 1

        cmd_col_width = _cmd_col_width(cols)
        for p in procs[:rows - row - 1]:
            try:
                stdscr.addnstr(row, 0, fmt_proc_row(p, cmd_col_width), cols - 1)
            except curses.error:
                pass
            row += 1
            if row >= rows - 1:
                break

        stdscr.refresh()

        key = stdscr.getch()
        if key in (ord('q'), ord('Q')):
            break
        if 0 <= key < 0x110000 and chr(key).upper() in SORT_KEYS:
            sort_key = SORT_KEYS[chr(key).upper()]


# ── batch mode ─────────────────────────────────────────────────────────────────

def batch_top(delay: float, iterations: int, sort_key: str = 'cpu_pct'):
    prev_cpu = read_cpu_stats()
    prev_times: dict = {}

    for i in range(iterations):
        if i > 0:
            time.sleep(delay)

        curr_cpu = read_cpu_stats()
        cpu_agg_prev = next((v for n, v in prev_cpu if n == 'cpu'), [0] * 8)
        cpu_agg_curr = next((v for n, v in curr_cpu if n == 'cpu'), [0] * 8)
        total_delta = sum(cpu_agg_curr) - sum(cpu_agg_prev)

        meminfo = read_meminfo()
        total_mem_kb = meminfo.get('MemTotal', 1)

        procs = collect_processes(prev_times, total_delta)
        for p in procs:
            p['mem_pct'] = 100.0 * p['res'] / total_mem_kb

        prev_times = {p['pid']: p['utime'] + p['stime'] for p in procs}

        procs.sort(key=lambda p: p[sort_key], reverse=True)

        for line in build_header_lines(prev_cpu, curr_cpu, meminfo, procs):
            print(line)

        prev_cpu = curr_cpu
        print()
        print(PROC_HEADER)

        try:
            cols = os.get_terminal_size().columns
        except OSError:
            cols = 80
        cmd_width = _cmd_col_width(cols)

        for p in procs:
            print(fmt_proc_row(p, cmd_width))

        if i < iterations - 1:
            print()


# ── entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description='display Linux processes')
    parser.add_argument('-d', '--delay', type=float, default=3.0,
                        help='seconds between updates (default: 3.0)')
    parser.add_argument('-b', '--batch', action='store_true',
                        help='batch mode (non-interactive)')
    parser.add_argument('-n', '--iterations', type=int, default=1,
                        help='number of iterations (default: 1, batch mode only)')
    args = parser.parse_args()

    if args.batch:
        batch_top(args.delay, args.iterations)
    else:
        curses.wrapper(interactive_top, args.delay)


if __name__ == '__main__':
    main()
