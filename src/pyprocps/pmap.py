#!/usr/bin/env python3
"""pmap - report memory map of a process"""

import argparse
import os
import sys


def read_process_name(pid: int) -> str:
    for path, binary in ((f'/proc/{pid}/cmdline', True), (f'/proc/{pid}/comm', False)):
        try:
            mode = 'rb' if binary else 'r'
            with open(path, mode) as f:
                data = f.read()
            if binary:
                if data:
                    return data.replace(b'\x00', b' ').decode('utf-8', errors='replace').strip()
            else:
                text = str(data).strip()
                if text:
                    return text
        except OSError:
            continue
    return str(pid)


def parse_maps_line(line: str) -> dict[str, object] | None:
    parts = line.rstrip().split(None, 5)
    if len(parts) < 5:
        return None
    addr, perms, offset, dev, inode = parts[:5]
    mapping = parts[5] if len(parts) > 5 else ''
    start_s, end_s = addr.split('-', 1)
    start = int(start_s, 16)
    end = int(end_s, 16)
    return {
        'start': start,
        'end': end,
        'perms': perms,
        'offset': offset,
        'dev': dev,
        'inode': inode,
        'mapping': mapping,
        'rss': 0,
        'dirty': 0,
    }


def read_maps(pid: int) -> list[dict[str, object]]:
    rows = []
    with open(f'/proc/{pid}/maps') as f:
        for line in f:
            row = parse_maps_line(line)
            if row:
                rows.append(row)
    return rows


def read_smaps_details(pid: int) -> list[dict[str, int]]:
    details = []
    current = None
    with open(f'/proc/{pid}/smaps') as f:
        for raw in f:
            if '-' in raw and raw[:1] in '0123456789abcdef':
                if current is not None:
                    details.append(current)
                current = {'rss': 0, 'dirty': 0}
            elif current is not None:
                parts = raw.split()
                if len(parts) >= 2:
                    if parts[0] == 'Rss:':
                        current['rss'] = int(parts[1])
                    elif parts[0] in ('Private_Dirty:', 'Shared_Dirty:'):
                        current['dirty'] += int(parts[1])
    if current is not None:
        details.append(current)
    return details


def mapping_name(row: dict[str, object], args: argparse.Namespace) -> str:
    mapping = str(row['mapping'])
    if args.device:
        return str(row['dev'])
    if not mapping:
        return ''
    if args.show_path or mapping.startswith('['):
        return mapping
    return os.path.basename(mapping) or mapping


def mode_string(perms: str) -> str:
    chars = list(perms[:4])
    while len(chars) < 4:
        chars.append('-')
    return ''.join(chars)


def parse_range(spec: str | None) -> tuple[int | None, int | None]:
    if not spec:
        return None, None
    low_s, _, high_s = spec.partition(',')
    low = int(low_s, 16) if low_s else None
    high = int(high_s, 16) if high_s else None
    return low, high


def in_range(start: int, end: int, low: int | None, high: int | None) -> bool:
    if low is not None and end <= low:
        return False
    if high is not None and start >= high:
        return False
    return True


def print_pid_maps(pid: int, args: argparse.Namespace) -> int:
    try:
        maps = read_maps(pid)
        if args.extended:
            details = read_smaps_details(pid)
            for row, detail in zip(maps, details):
                row['rss'] = detail['rss']
                row['dirty'] = detail['dirty']
    except OSError as exc:
        print(f'pmap: cannot read PID {pid}: {exc}', file=sys.stderr)
        return 1

    low, high = parse_range(args.range)
    rows = [row for row in maps if in_range(int(row['start']), int(row['end']), low, high)]
    total_kb = sum((int(row['end']) - int(row['start'])) // 1024 for row in rows)

    if not args.quiet:
        print(f'{pid}:   {read_process_name(pid)}')
        if args.extended:
            print(f"{'Address':<18}{'Kbytes':>8}{'RSS':>7}{'Dirty':>7} {'Mode':<5} Mapping")
        else:
            print(f"{'Address':<18}{'Kbytes':>8} {'Mode':<5} Mapping")

    for row in rows:
        size_kb = (int(row['end']) - int(row['start'])) // 1024
        addr = f"{int(row['start']):016x}"
        if args.extended:
            print(f"{addr:<18}{size_kb:>7}K{int(row['rss']):>6}K{int(row['dirty']):>6}K {mode_string(str(row['perms'])):<5} {mapping_name(row, args)}")
        else:
            print(f"{addr:<18}{size_kb:>7}K {mode_string(str(row['perms'])):<5} {mapping_name(row, args)}")

    if not args.quiet:
        print(f" total {total_kb:>16}K")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='report memory map of a process')
    parser.add_argument('-x', '--extended', action='store_true', help='show RSS and dirty pages')
    parser.add_argument('-d', '--device', action='store_true', help='show device in mapping column')
    parser.add_argument('-q', '--quiet', action='store_true', help='suppress header and footer')
    parser.add_argument('-A', '--range', metavar='LOW[,HIGH]', help='limit to address range')
    parser.add_argument('-p', '--show-path', action='store_true', help='show full path names')
    parser.add_argument('pids', nargs='+', help='process IDs')
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    rc = 0
    for index, pid_s in enumerate(args.pids):
        try:
            pid = int(pid_s)
        except ValueError:
            print(f'pmap: invalid PID: {pid_s}', file=sys.stderr)
            rc = 1
            continue
        if index and not args.quiet:
            print()
        rc |= print_pid_maps(pid, args)
    return rc


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(file=sys.stderr)
        raise SystemExit(130)
