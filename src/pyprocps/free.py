#!/usr/bin/env python3
"""free - display amount of free and used memory in the system"""

import argparse
import sys
import time

FREE_HUMANREADABLE = 1 << 1
FREE_LOHI          = 1 << 2
FREE_WIDE          = 1 << 3
FREE_TOTAL         = 1 << 4
FREE_SI            = 1 << 5
FREE_REPEAT        = 1 << 6
FREE_REPEATCOUNT   = 1 << 7
FREE_COMMITTED     = 1 << 8
FREE_LINE          = 1 << 9

_IEC_SUFFIXES = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
_SI_SUFFIXES  = ['B', 'kB',  'MB',  'GB',  'TB',  'PB']


def read_meminfo() -> dict:
    info = {}
    with open('/proc/meminfo') as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2:
                info[parts[0].rstrip(':')] = int(parts[1])
    return info


def get_mem_values(info: dict) -> dict:
    """Derive all needed memory values (in kibibytes) from /proc/meminfo."""
    total        = info.get('MemTotal', 0)
    free         = info.get('MemFree', 0)
    shared       = info.get('Shmem', 0)
    buffers      = info.get('Buffers', 0)
    cached       = info.get('Cached', 0)
    sreclaimable = info.get('SReclaimable', 0)
    cached_all   = cached + sreclaimable
    available    = info.get('MemAvailable', free)
    used         = total - free - buffers - cached_all

    swap_total = info.get('SwapTotal', 0)
    swap_free  = info.get('SwapFree', 0)
    swap_used  = swap_total - swap_free

    low_total = info.get('LowTotal', 0)
    low_free  = info.get('LowFree', 0)
    low_used  = low_total - low_free

    high_total = info.get('HighTotal', 0)
    high_free  = info.get('HighFree', 0)
    high_used  = high_total - high_free

    commit_limit = info.get('CommitLimit', 0)
    committed_as = info.get('Committed_AS', 0)

    return {
        'mem_total':      total,
        'mem_used':       used,
        'mem_free':       free,
        'mem_shared':     shared,
        'mem_buffers':    buffers,
        'mem_cached_all': cached_all,
        'mem_cached':     cached,
        'mem_available':  available,
        'swap_total':     swap_total,
        'swap_used':      swap_used,
        'swap_free':      swap_free,
        'low_total':      low_total,
        'low_used':       low_used,
        'low_free':       low_free,
        'high_total':     high_total,
        'high_used':      high_used,
        'high_free':      high_free,
        'commit_limit':   commit_limit,
        'committed_as':   committed_as,
    }


def scale_size(value_kb: int, exponent: int, si: bool, human: bool) -> str:
    """
    Format a kibibyte value for display.
      exponent 0 = default (KiB)
      exponent 1 = bytes
      exponent 2 = KiB / kB
      exponent 3 = MiB / MB
      exponent 4 = GiB / GB
      exponent 5 = TiB / TB
      exponent 6 = PiB / PB
    """
    base     = 1000 if si else 1024
    value_b  = value_kb * 1024

    if human:
        suffixes = _SI_SUFFIXES if si else _IEC_SUFFIXES
        v = float(value_b)
        for i, suf in enumerate(suffixes):
            if abs(v) < base or i == len(suffixes) - 1:
                if i == 0:
                    return f'{int(v)}{suf}'
                return f'{v:.1f}{suf}' if v < 10 else f'{v:.0f}{suf}'
            v /= base
        return f'{int(v)}{suffixes[-1]}'

    if exponent == 0:
        return str(value_kb)
    if exponent == 1:
        return str(value_b)
    # exponent 2..6
    if si:
        v = value_b / (base ** (exponent - 1))
    else:
        v = value_kb / (1024 ** (exponent - 2))
    return str(int(v))


def print_head_col(label: str) -> None:
    """Print label left-aligned in a 9-char field."""
    try:
        import unicodedata
        width = sum(
            2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1
            for c in label
        )
        spaces = max(9 - width, 0)
    except Exception:
        spaces = max(9 - len(label), 0)
    print(label + ' ' * spaces, end='')


def print_output(m: dict, exponent: int, flags: int) -> None:
    si    = bool(flags & FREE_SI)
    human = bool(flags & FREE_HUMANREADABLE)

    def s(v):
        return scale_size(v, exponent, si, human)

    if flags & FREE_LINE:
        print(f"SwapUse {s(m['swap_used']):>11} ", end='')
        print(f"CachUse {s(m['mem_buffers'] + m['mem_cached_all']):>11} ", end='')
        print(f" MemUse {s(m['mem_used']):>11} ", end='')
        print(f"MemFree {s(m['mem_free']):>11} ", end='')
        return

    # Header
    if flags & FREE_WIDE:
        print("               total        used        free      shared     buffers       cache   available")
    else:
        print("               total        used        free      shared  buff/cache   available")

    # Mem row
    print_head_col("Mem:")
    print(f"{s(m['mem_total']):>11}", end='')
    print(f" {s(m['mem_used']):>11}", end='')
    print(f" {s(m['mem_free']):>11}", end='')
    print(f" {s(m['mem_shared']):>11}", end='')
    if flags & FREE_WIDE:
        print(f" {s(m['mem_buffers']):>11}", end='')
        print(f" {s(m['mem_cached_all']):>11}", end='')
    else:
        print(f" {s(m['mem_buffers'] + m['mem_cached_all']):>11}", end='')
    print(f" {s(m['mem_available']):>11}")

    # Low/High rows
    if flags & FREE_LOHI:
        print_head_col("Low:")
        print(f"{s(m['low_total']):>11} {s(m['low_used']):>11} {s(m['low_free']):>11}")
        print_head_col("High:")
        print(f"{s(m['high_total']):>11} {s(m['high_used']):>11} {s(m['high_free']):>11}")

    # Swap row
    print_head_col("Swap:")
    print(f"{s(m['swap_total']):>11} {s(m['swap_used']):>11} {s(m['swap_free']):>11}")

    # Total row
    if flags & FREE_TOTAL:
        print_head_col("Total:")
        print(f"{s(m['mem_total'] + m['swap_total']):>11}", end='')
        print(f" {s(m['mem_used']  + m['swap_used']):>11}", end='')
        print(f" {s(m['mem_free']  + m['swap_free']):>11}")

    # Committed row
    if flags & FREE_COMMITTED:
        uncommitted = m['commit_limit'] - m['committed_as']
        print_head_col("Comm:")
        print(f"{s(m['commit_limit']):>11} {s(m['committed_as']):>11} {s(uncommitted):>11}")


def main():
    parser = argparse.ArgumentParser(
        prog='free',
        description='Display amount of free and used memory in the system',
        add_help=False,
    )
    unit = parser.add_mutually_exclusive_group()
    unit.add_argument('-b', '--bytes', dest='exponent', action='store_const', const=1)
    unit.add_argument('--kilo',        dest='exponent', action='store_const', const=2)
    unit.add_argument('--mega',        dest='exponent', action='store_const', const=3)
    unit.add_argument('--giga',        dest='exponent', action='store_const', const=4)
    unit.add_argument('--tera',        dest='exponent', action='store_const', const=5)
    unit.add_argument('--peta',        dest='exponent', action='store_const', const=6)
    unit.add_argument('-k', '--kibi',  dest='exponent', action='store_const', const=2)
    unit.add_argument('-m', '--mebi',  dest='exponent', action='store_const', const=3)
    unit.add_argument('-g', '--gibi',  dest='exponent', action='store_const', const=4)
    unit.add_argument('--tebi',        dest='exponent', action='store_const', const=5)
    unit.add_argument('--pebi',        dest='exponent', action='store_const', const=6)
    unit.add_argument('-h', '--human', dest='human',    action='store_true')
    parser.add_argument('--si',        action='store_true')
    parser.add_argument('-l', '--lohi',      action='store_true')
    parser.add_argument('-L', '--line',      action='store_true')
    parser.add_argument('-t', '--total',     action='store_true')
    parser.add_argument('-v', '--committed', action='store_true')
    parser.add_argument('-w', '--wide',      action='store_true')
    parser.add_argument('-s', '--seconds',   type=float, metavar='N')
    parser.add_argument('-c', '--count',     type=int,   metavar='N')
    parser.add_argument('--help',    action='store_true')
    parser.add_argument('-V', '--version', action='store_true')

    args = parser.parse_args()

    if args.help:
        parser.print_help()
        sys.exit(0)

    if args.version:
        print('free from pyprocps')
        sys.exit(0)

    flags = 0
    if getattr(args, 'human', False):
        flags |= FREE_HUMANREADABLE
    if args.si:
        flags |= FREE_SI
    if args.lohi:
        flags |= FREE_LOHI
    if args.line:
        flags |= FREE_LINE
    if args.total:
        flags |= FREE_TOTAL
    if args.committed:
        flags |= FREE_COMMITTED
    if args.wide:
        flags |= FREE_WIDE

    exponent = args.exponent if args.exponent is not None else 0

    # SI-mode unit options set both the exponent and the SI flag
    if args.exponent in (2, 3, 4, 5, 6):
        # Distinguish SI (--kilo/--mega/...) from IEC (--kibi/--mebi/...)
        # argparse mutually-exclusive group doesn't track which option was used,
        # so we re-parse sys.argv for the SI long options.
        si_opts = {'--kilo', '--mega', '--giga', '--tera', '--peta'}
        if any(o in sys.argv for o in si_opts):
            flags |= FREE_SI

    repeat_interval = args.seconds if args.seconds is not None else None
    repeat_counter  = args.count   if args.count   is not None else 0

    if repeat_interval is not None:
        if repeat_interval <= 0:
            print('free: seconds argument is not a positive number', file=sys.stderr)
            sys.exit(1)
        flags |= FREE_REPEAT

    if repeat_counter > 0:
        flags |= FREE_REPEAT | FREE_REPEATCOUNT
    elif args.count is not None and repeat_counter < 1:
        print('free: count argument must be >= 1', file=sys.stderr)
        sys.exit(1)

    while True:
        info = read_meminfo()
        m    = get_mem_values(info)
        print_output(m, exponent, flags)
        sys.stdout.flush()

        if flags & FREE_REPEATCOUNT:
            repeat_counter -= 1
            if repeat_counter < 1:
                break

        if flags & FREE_REPEAT:
            print()
            time.sleep(repeat_interval if repeat_interval is not None else 1.0)
        else:
            break


if __name__ == '__main__':
    main()
