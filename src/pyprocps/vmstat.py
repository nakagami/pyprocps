#!/usr/bin/env python3
"""vmstat - report virtual memory statistics"""

import argparse
import sys
import time
from datetime import datetime

UNIT_FACTORS = {
    'k': 1000,
    'K': 1024,
    'm': 1000000,
    'M': 1048576,
}


_prev_sample = None


def read_uptime() -> float:
    try:
        with open('/proc/uptime') as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 1.0


def read_meminfo() -> dict[str, int]:
    info = {}
    try:
        with open('/proc/meminfo') as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    info[parts[0].rstrip(':')] = int(parts[1])
    except (OSError, ValueError):
        pass
    return info


def read_vmstat() -> dict[str, int]:
    info = {}
    try:
        with open('/proc/vmstat') as f:
            for line in f:
                parts = line.split()
                if len(parts) == 2:
                    info[parts[0]] = int(parts[1])
    except (OSError, ValueError):
        pass
    return info


def read_proc_stat() -> dict[str, object]:
    cpu = [0] * 10
    data = {'cpu': cpu, 'intr': 0, 'ctxt': 0, 'procs_running': 0, 'procs_blocked': 0, 'processes': 0}
    try:
        with open('/proc/stat') as f:
            for line in f:
                parts = line.split()
                if not parts:
                    continue
                key = parts[0]
                if key == 'cpu':
                    vals = [int(x) for x in parts[1:11]]
                    while len(vals) < 10:
                        vals.append(0)
                    data['cpu'] = vals
                elif key in ('intr', 'ctxt', 'procs_running', 'procs_blocked', 'processes') and len(parts) >= 2:
                    data[key] = int(parts[1])
    except (OSError, ValueError):
        pass
    return data


def read_sample() -> dict[str, object]:
    meminfo = read_meminfo()
    vmstat = read_vmstat()
    stat = read_proc_stat()
    return {
        'time': time.time(),
        'uptime': read_uptime(),
        'meminfo': meminfo,
        'vmstat': vmstat,
        'stat': stat,
    }


def get_unit_factor(unit: str | None) -> int:
    return UNIT_FACTORS.get(unit or '', 1024)


def scaled(kib: int, factor: int) -> int:
    if factor == 1024:
        return kib
    return (kib * 1024) // factor


def sample_rate(cur: int, prev: int | None, elapsed: float, uptime: float) -> int:
    if prev is None:
        elapsed = uptime if uptime > 0 else 1.0
        prev = 0
    if elapsed <= 0:
        elapsed = 1.0
    delta = max(cur - prev, 0)
    return int(delta / elapsed)


def cpu_percentages(cur: list[int], prev: list[int] | None) -> tuple[int, int, int, int, int, int]:
    if prev is None:
        delta = cur[:]
    else:
        delta = [max(c - p, 0) for c, p in zip(cur, prev)]
    total = sum(delta) or 1
    us = (delta[0] + delta[1]) * 100 // total
    sy = (delta[2] + delta[5] + delta[6]) * 100 // total
    idle = delta[3] * 100 // total
    wa = delta[4] * 100 // total
    st = delta[7] * 100 // total
    gu = (delta[8] + delta[9]) * 100 // total if len(delta) > 8 else 0
    return us, sy, idle, wa, st, gu


def format_header(active: bool) -> list[str]:
    mem_labels = ('inact', 'active') if active else ('buff', 'cache')
    return [
        'procs -----------memory---------- ---swap-- -----io---- -system-- -------cpu-------',
        f" r  b   swpd   free {mem_labels[0]:>6} {mem_labels[1]:>6}   si   so    bi    bo   in   cs us sy id wa st gu",
    ]


def format_header_wide(active: bool) -> list[str]:
    mem_labels = ('inact', 'active') if active else ('buff', 'cache')
    return [
        '--procs-- -----------------------memory---------------------- ---swap-- -----io---- -system-- ----------cpu----------',
        f" r  b      swpd      free {mem_labels[0]:>8} {mem_labels[1]:>8}     si     so      bi      bo    in    cs us sy id wa st gu",
    ]


def format_vmstat_line(sample: dict[str, object], prev: dict[str, object] | None,
                       active: bool, wide: bool, unit: str | None, timestamp: bool) -> str:
    meminfo = sample['meminfo']
    vmstat = sample['vmstat']
    stat = sample['stat']
    prev_stat = prev['stat'] if prev else None
    prev_vm = prev['vmstat'] if prev else None
    elapsed = sample['time'] - prev['time'] if prev else sample['uptime']
    factor = get_unit_factor(unit)

    swap_used = max(meminfo.get('SwapTotal', 0) - meminfo.get('SwapFree', 0), 0)
    free = meminfo.get('MemFree', 0)
    left = meminfo.get('Inactive', 0) if active else meminfo.get('Buffers', 0)
    right = meminfo.get('Active', 0) if active else meminfo.get('Cached', 0) + meminfo.get('SReclaimable', 0)

    bi = sample_rate(vmstat.get('pgpgin', 0), prev_vm.get('pgpgin') if prev_vm else None, elapsed, sample['uptime'])
    bo = sample_rate(vmstat.get('pgpgout', 0), prev_vm.get('pgpgout') if prev_vm else None, elapsed, sample['uptime'])
    si = sample_rate(vmstat.get('pswpin', 0), prev_vm.get('pswpin') if prev_vm else None, elapsed, sample['uptime'])
    so = sample_rate(vmstat.get('pswpout', 0), prev_vm.get('pswpout') if prev_vm else None, elapsed, sample['uptime'])
    intr = sample_rate(stat.get('intr', 0), prev_stat.get('intr') if prev_stat else None, elapsed, sample['uptime'])

    # cs is divided by total CPU ticks (not wall-clock seconds), matching procps behavior
    cpu_cur = stat.get('cpu', [0] * 10)
    cpu_prv = prev_stat.get('cpu', [0] * 10) if prev_stat else None
    if cpu_prv is None:
        cpu_delta = cpu_cur[:]
    else:
        cpu_delta = [max(c - p, 0) for c, p in zip(cpu_cur, cpu_prv)]
    div = sum(cpu_delta) or 1
    ctxt_cur = stat.get('ctxt', 0)
    ctxt_prv = prev_stat.get('ctxt', 0) if prev_stat else 0
    ctxt_delta = max(ctxt_cur - ctxt_prv, 0) if prev_stat else ctxt_cur
    ctxt = int(ctxt_delta / div)

    us, sy, idle, wa, st, gu = cpu_percentages(cpu_cur, cpu_prv)

    if wide:
        line = (
            f"{stat.get('procs_running', 0):>2} {stat.get('procs_blocked', 0):>2}"
            f" {scaled(swap_used, factor):>9} {scaled(free, factor):>9} {scaled(left, factor):>8} {scaled(right, factor):>8}"
            f" {si:>6} {so:>6} {bi:>7} {bo:>7} {intr:>5} {ctxt:>5}"
            f" {us:>2} {sy:>2} {idle:>2} {wa:>2} {st:>2} {gu:>2}"
        )
    else:
        line = (
            f"{stat.get('procs_running', 0):>2} {stat.get('procs_blocked', 0):>2}"
            f" {scaled(swap_used, factor):>6} {scaled(free, factor):>6} {scaled(left, factor):>6} {scaled(right, factor):>6}"
            f" {si:>4} {so:>4} {bi:>5} {bo:>5} {intr:>4} {ctxt:>4}"
            f" {us:>2} {sy:>2} {idle:>2} {wa:>2} {st:>2} {gu:>2}"
        )
    if timestamp:
        line += ' ' + datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    return line


def print_forks() -> int:
    stat = read_proc_stat()
    print(f"{stat.get('processes', 0)} forks")
    return 0


STAT_LABELS = [
    ('MemTotal', 'memory total'),
    ('MemFree', 'free memory'),
    ('MemAvailable', 'available memory'),
    ('Buffers', 'buffer memory'),
    ('Cached', 'cache memory'),
    ('SwapCached', 'swap cache'),
    ('Active', 'active memory'),
    ('Inactive', 'inactive memory'),
    ('SwapTotal', 'total swap'),
    ('SwapFree', 'free swap'),
    ('Dirty', 'dirty memory'),
    ('Writeback', 'writeback'),
    ('AnonPages', 'anon pages'),
    ('Mapped', 'mapped'),
    ('Slab', 'slab'),
    ('SReclaimable', 'reclaimable slab'),
    ('SUnreclaim', 'unreclaimable slab'),
    ('PageTables', 'page tables'),
    ('NFS_Unstable', 'NFS unstable'),
    ('Bounce', 'bounce'),
    ('WritebackTmp', 'writeback tmp'),
    ('CommitLimit', 'commit limit'),
    ('Committed_AS', 'committed AS'),
    ('VmallocTotal', 'vmalloc total'),
    ('VmallocUsed', 'vmalloc used'),
    ('VmallocChunk', 'vmalloc chunk'),
    ('HugePages_Total', 'hugepages total'),
    ('HugePages_Free', 'hugepages free'),
    ('Hugepagesize', 'hugepages size'),
]


def print_stats() -> int:
    info = read_meminfo()
    seen = set()
    for key, label in STAT_LABELS:
        if key in info:
            print(f"{info[key]:>10}  {label}")
            seen.add(key)
    for key in sorted(info):
        if key in seen:
            continue
        print(f"{info[key]:>10}  {key.replace('_', ' ').lower()}")
    return 0


def print_slabs() -> int:
    try:
        with open('/proc/slabinfo') as f:
            sys.stdout.write(f.read())
        return 0
    except OSError as exc:
        print(f'vmstat: cannot read /proc/slabinfo: {exc}', file=sys.stderr)
        return 1


def parse_diskstats() -> list[dict[str, object]]:
    rows = []
    try:
        with open('/proc/diskstats') as f:
            for line in f:
                parts = line.split()
                if len(parts) < 14:
                    continue
                rows.append({
                    'major': int(parts[0]),
                    'minor': int(parts[1]),
                    'name': parts[2],
                    'reads': int(parts[3]),
                    'reads_merged': int(parts[4]),
                    'read_sectors': int(parts[5]),
                    'read_ms': int(parts[6]),
                    'writes': int(parts[7]),
                    'writes_merged': int(parts[8]),
                    'write_sectors': int(parts[9]),
                    'write_ms': int(parts[10]),
                    'io_in_progress': int(parts[11]),
                    'io_ms': int(parts[12]),
                    'weighted_io_ms': int(parts[13]),
                })
    except (OSError, ValueError):
        pass
    return rows


DISK_HEADER = 'disk- ------------reads------------ ------------writes----------- -----IO------\n     total merged sectors      ms  total merged sectors      ms    cur    ms'


def print_disk(rows: list[dict[str, object]]) -> int:
    print(DISK_HEADER)
    for row in rows:
        print(f"{row['name']:<5} {row['reads']:>8} {row['reads_merged']:>6} {row['read_sectors']:>7} {row['read_ms']:>7}"
              f" {row['writes']:>6} {row['writes_merged']:>6} {row['write_sectors']:>7} {row['write_ms']:>7}"
              f" {row['io_in_progress']:>6} {row['io_ms']:>5}")
    return 0


def print_disk_sum(rows: list[dict[str, object]]) -> int:
    total = {k: 0 for k in ('reads', 'reads_merged', 'read_sectors', 'read_ms', 'writes', 'writes_merged', 'write_sectors', 'write_ms', 'io_in_progress', 'io_ms')}
    for row in rows:
        for key in total:
            total[key] += int(row[key])
    print(DISK_HEADER)
    print(f"sum   {total['reads']:>8} {total['reads_merged']:>6} {total['read_sectors']:>7} {total['read_ms']:>7}"
          f" {total['writes']:>6} {total['writes_merged']:>6} {total['write_sectors']:>7} {total['write_ms']:>7}"
          f" {total['io_in_progress']:>6} {total['io_ms']:>5}")
    return 0


def run_default(args: argparse.Namespace) -> int:
    global _prev_sample
    delay = args.delay if args.delay is not None else None
    count = args.count if args.count is not None else None
    printed = 0

    while True:
        sample = read_sample()
        show_line = not (args.no_first and _prev_sample is None and delay is not None)
        if show_line:
            headers = format_header_wide(args.active) if args.wide else format_header(args.active)
            if printed == 0 or (not args.one_header and printed % 20 == 0):
                for line in headers:
                    print(line)
            print(format_vmstat_line(sample, _prev_sample, args.active, args.wide, args.unit, args.timestamp))
            printed += 1
        _prev_sample = sample
        if delay is None:
            break
        if count is not None and printed >= count:
            break
        time.sleep(max(delay, 0.0))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='report virtual memory statistics', add_help=True)
    parser.add_argument('delay', nargs='?', type=float)
    parser.add_argument('count', nargs='?', type=int)
    parser.add_argument('-a', '--active', action='store_true', help='show active/inactive memory')
    parser.add_argument('-f', '--forks', action='store_true', help='display number of forks since boot')
    parser.add_argument('-m', '--slabs', action='store_true', help='display slabinfo')
    parser.add_argument('-n', '--one-header', action='store_true', help='print header only once')
    parser.add_argument('-s', '--stats', action='store_true', help='display memory statistics table')
    parser.add_argument('-d', '--disk', action='store_true', help='display disk statistics')
    parser.add_argument('-D', '--disk-sum', action='store_true', help='display summary disk statistics')
    parser.add_argument('-p', '--partition', metavar='DISK', help='display one partition from /proc/diskstats')
    parser.add_argument('-S', '--unit', choices=sorted(UNIT_FACTORS), help='display sizes in unit')
    parser.add_argument('-t', '--timestamp', action='store_true', help='append a timestamp')
    parser.add_argument('-w', '--wide', action='store_true', help='wider output')
    parser.add_argument('-y', '--no-first', action='store_true', help='skip first output')
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.forks:
        return print_forks()
    if args.stats:
        return print_stats()
    if args.slabs:
        return print_slabs()
    if args.disk or args.disk_sum or args.partition:
        rows = parse_diskstats()
        if args.partition:
            rows = [row for row in rows if row['name'] == args.partition]
        if args.disk_sum:
            return print_disk_sum(rows)
        return print_disk(rows)
    return run_default(args)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        raise SystemExit(130)
