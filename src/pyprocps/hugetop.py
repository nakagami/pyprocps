#!/usr/bin/env python3
"""hugetop - display system and per-process huge page information"""

import argparse
import curses
import os
import sys
import time
from pathlib import Path

HUGEPAGE_ROOT = Path('/sys/devices/system/node')


def format_size(kb: int, human: bool) -> str:
    if not human:
        return f'{kb}K'
    if kb >= 1048576:
        return f'{kb / 1048576:.1f}G'
    if kb >= 1024:
        return f'{kb / 1024:.1f}M'
    return f'{kb}K'


def read_nodes() -> list[dict[str, object]]:
    nodes = []
    for node_dir in sorted(HUGEPAGE_ROOT.glob('node[0-9]*')):
        sizes = []
        for hp_dir in sorted((node_dir / 'hugepages').glob('hugepages-*kB')):
            size_kb = int(hp_dir.name.split('-')[1][:-2])
            try:
                total = int((hp_dir / 'nr_hugepages').read_text().strip())
                free = int((hp_dir / 'free_hugepages').read_text().strip())
            except OSError:
                continue
            sizes.append({'size_kb': size_kb, 'total': total, 'free': free})
        if sizes:
            nodes.append({'name': node_dir.name, 'sizes': sizes})
    return nodes


def read_process_name(pid: int) -> str:
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            data = f.read().rstrip(b'\x00')
        if data:
            return data.replace(b'\x00', b' ').decode('utf-8', errors='replace')
    except OSError:
        pass
    try:
        with open(f'/proc/{pid}/comm') as f:
            return f.read().strip()
    except OSError:
        return str(pid)


def read_process_hugepages() -> list[dict[str, object]]:
    rows = []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        pid = int(name)
        shared = 0
        private = 0
        try:
            with open(f'/proc/{pid}/smaps') as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        if parts[0] == 'Shared_Hugetlb:':
                            shared += int(parts[1])
                        elif parts[0] == 'Private_Hugetlb:':
                            private += int(parts[1])
        except OSError:
            continue
        if shared or private:
            rows.append({'pid': pid, 'shared': shared, 'private': private, 'command': read_process_name(pid)})
    rows.sort(key=lambda row: (row['shared'] + row['private'], row['pid']), reverse=True)
    return rows


def summary_title() -> str:
    return 'hugetop - ' + time.strftime('%a %b %d %H:%M:%S %Y')


def node_line(node: dict[str, object], human: bool) -> str:
    parts = []
    for info in node['sizes']:
        parts.append(f"{format_size(int(info['size_kb']), human)} - {int(info['free'])}/{int(info['total'])}")
    return f"{node['name']}: " + ', '.join(parts)


def print_once(nodes: list[dict[str, object]], rows: list[dict[str, object]], args) -> int:
    print(summary_title())
    if args.numa:
        for node in nodes:
            print(node_line(node, args.human))
    else:
        merged = {'name': 'node(s)', 'sizes': []}
        totals = {}
        for node in nodes:
            for info in node['sizes']:
                bucket = totals.setdefault(int(info['size_kb']), {'size_kb': int(info['size_kb']), 'total': 0, 'free': 0})
                bucket['total'] += int(info['total'])
                bucket['free'] += int(info['free'])
        merged['sizes'] = [totals[k] for k in sorted(totals)]
        print(node_line(merged, args.human))
    print('     PID     SHARED    PRIVATE COMMAND')
    for row in rows:
        print(f"{int(row['pid']):>8} {format_size(int(row['shared']), args.human):>10} {format_size(int(row['private']), args.human):>10} {row['command']}")
    return 0


def run_curses(stdscr, args) -> int:
    curses.curs_set(0)
    stdscr.nodelay(True)
    while True:
        nodes = read_nodes()
        rows = read_process_hugepages()
        stdscr.erase()
        stdscr.addnstr(0, 0, summary_title(), max(stdscr.getmaxyx()[1] - 1, 0), curses.A_REVERSE)
        line = 1
        if args.numa:
            for node in nodes:
                if line >= stdscr.getmaxyx()[0]:
                    break
                stdscr.addnstr(line, 0, node_line(node, args.human), max(stdscr.getmaxyx()[1] - 1, 0))
                line += 1
        else:
            merged = {'name': 'node(s)', 'sizes': []}
            totals = {}
            for node in nodes:
                for info in node['sizes']:
                    bucket = totals.setdefault(int(info['size_kb']), {'size_kb': int(info['size_kb']), 'total': 0, 'free': 0})
                    bucket['total'] += int(info['total'])
                    bucket['free'] += int(info['free'])
            merged['sizes'] = [totals[k] for k in sorted(totals)]
            stdscr.addnstr(line, 0, node_line(merged, args.human), max(stdscr.getmaxyx()[1] - 1, 0))
            line += 1
        stdscr.addnstr(line, 0, '     PID     SHARED    PRIVATE COMMAND', max(stdscr.getmaxyx()[1] - 1, 0), curses.A_BOLD)
        line += 1
        for row in rows:
            if line >= stdscr.getmaxyx()[0]:
                break
            text = f"{int(row['pid']):>8} {format_size(int(row['shared']), args.human):>10} {format_size(int(row['private']), args.human):>10} {row['command']}"
            stdscr.addnstr(line, 0, text, max(stdscr.getmaxyx()[1] - 1, 0))
            line += 1
        stdscr.refresh()
        until = time.monotonic() + args.delay
        while time.monotonic() < until:
            ch = stdscr.getch()
            if ch in (ord('q'), ord('Q')):
                return 0
            time.sleep(0.1)


def main() -> int:
    parser = argparse.ArgumentParser(description='display huge page information')
    parser.add_argument('-d', '--delay', type=float, default=3.0, help='update delay')
    parser.add_argument('-n', '--numa', action='store_true', help='show per-NUMA-node data')
    parser.add_argument('-o', '--once', action='store_true', help='display once and exit')
    parser.add_argument('-H', '--human', action='store_true', help='human-readable sizes')
    args = parser.parse_args()

    nodes = read_nodes()
    if not nodes:
        print('hugetop: no huge pages or NUMA information available', file=sys.stderr)
        return 1
    if args.once:
        return print_once(nodes, read_process_hugepages(), args)
    return curses.wrapper(run_curses, args)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
