#!/usr/bin/env python3
"""slabtop - display kernel slab cache information"""

import argparse
import curses
import sys
import time

SORT_DEFAULT = 'o'


def human_size(kib: float) -> str:
    units = ['K', 'M', 'G', 'T']
    value = kib
    unit = units[0]
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f'{value:.1f}{unit}'
        value /= 1024
    return f'{value:.1f}T'


def parse_slabinfo() -> list[dict[str, object]]:
    caches = []
    with open('/proc/slabinfo') as f:
        for line in f:
            if line.startswith('slabinfo') or line.startswith('#'):
                continue
            parts = line.split()
            if len(parts) < 16:
                continue
            active_objs = int(parts[1])
            num_objs = int(parts[2])
            objsize = int(parts[3])
            objperslab = int(parts[4])
            pagesperslab = int(parts[5])
            active_slabs = int(parts[13])
            num_slabs = int(parts[14])
            cache_size = num_objs * objsize / 1024.0
            use_pct = (active_objs * 100.0 / num_objs) if num_objs else 0.0
            caches.append({
                'name': parts[0],
                'active_objs': active_objs,
                'num_objs': num_objs,
                'obj_size': objsize,
                'objs_per_slab': objperslab,
                'pages_per_slab': pagesperslab,
                'active_slabs': active_slabs,
                'num_slabs': num_slabs,
                'cache_size': cache_size,
                'use_pct': use_pct,
            })
    return caches


def sort_key(cache: dict[str, object], mode: str):
    mapping = {
        'a': cache['active_objs'],
        'b': cache['objs_per_slab'],
        'c': cache['cache_size'],
        'l': cache['num_slabs'],
        'n': cache['name'],
        'o': cache['num_objs'],
        's': cache['obj_size'],
        'u': cache['use_pct'],
    }
    return mapping.get(mode, cache['num_objs'])


def sort_caches(caches: list[dict[str, object]], mode: str) -> list[dict[str, object]]:
    reverse = mode != 'n'
    return sorted(caches, key=lambda cache: sort_key(cache, mode), reverse=reverse)


def summary_lines(caches: list[dict[str, object]], human: bool) -> list[str]:
    active_objs = sum(int(c['active_objs']) for c in caches)
    total_objs = sum(int(c['num_objs']) for c in caches)
    active_slabs = sum(int(c['active_slabs']) for c in caches)
    total_slabs = sum(int(c['num_slabs']) for c in caches)
    active_caches = sum(1 for c in caches if int(c['active_objs']))
    total_caches = len(caches)
    active_size = sum(int(c['active_objs']) * int(c['obj_size']) for c in caches) / 1024.0
    total_size = sum(float(c['cache_size']) for c in caches)
    sizes = [int(c['obj_size']) / 1024.0 for c in caches] or [0.0]

    def pct(a: float, b: float) -> float:
        return (a * 100.0 / b) if b else 0.0

    def size_text(kib: float) -> str:
        return human_size(kib) if human else f'{kib:.2f}K'

    return [
        f' Active / Total Objects (% used)    : {active_objs} / {total_objs} ({pct(active_objs, total_objs):.1f}%)',
        f' Active / Total Slabs (% used)      : {active_slabs} / {total_slabs} ({pct(active_slabs, total_slabs):.1f}%)',
        f' Active / Total Caches (% used)     : {active_caches} / {total_caches} ({pct(active_caches, total_caches):.1f}%)',
        f' Active / Total Size (% used)       : {size_text(active_size)} / {size_text(total_size)} ({pct(active_size, total_size):.1f}%)',
        f' Minimum / Average / Maximum Object : {min(sizes):.2f}K / {(sum(sizes) / len(sizes)):.2f}K / {max(sizes):.2f}K',
    ]


def print_once(caches: list[dict[str, object]], sort_mode: str, human: bool) -> int:
    for line in summary_lines(caches, human):
        print(line)
    print()
    print('    OBJS   ACTIVE  USE OBJ SIZE  SLABS OBJ/SLAB CACHE SIZE NAME')
    for cache in sort_caches(caches, sort_mode):
        size = human_size(float(cache['cache_size'])) if human else f"{float(cache['cache_size']):.1f}K"
        print(f"{int(cache['num_objs']):>8} {int(cache['active_objs']):>8} {float(cache['use_pct']):>3.0f}%"
              f" {int(cache['obj_size']) / 1024.0:>7.2f}K {int(cache['num_slabs']):>6} {int(cache['objs_per_slab']):>8} {size:>10} {cache['name']}")
    return 0


def run_curses(stdscr, args) -> int:
    curses.curs_set(0)
    stdscr.nodelay(True)
    sort_mode = args.sort
    while True:
        try:
            caches = parse_slabinfo()
        except OSError as exc:
            stdscr.erase()
            stdscr.addstr(0, 0, f'slabtop: {exc}')
            stdscr.refresh()
            time.sleep(args.delay)
            continue
        stdscr.erase()
        for idx, line in enumerate(summary_lines(caches, args.human)):
            stdscr.addnstr(idx, 0, line, max(stdscr.getmaxyx()[1] - 1, 0))
        stdscr.addnstr(6, 0, '    OBJS   ACTIVE  USE OBJ SIZE  SLABS OBJ/SLAB CACHE SIZE NAME', max(stdscr.getmaxyx()[1] - 1, 0), curses.A_BOLD)
        width = stdscr.getmaxyx()[1]
        for row, cache in enumerate(sort_caches(caches, sort_mode), start=7):
            if row >= stdscr.getmaxyx()[0]:
                break
            size = human_size(float(cache['cache_size'])) if args.human else f"{float(cache['cache_size']):.1f}K"
            line = (f"{int(cache['num_objs']):>8} {int(cache['active_objs']):>8} {float(cache['use_pct']):>3.0f}%"
                    f" {int(cache['obj_size']) / 1024.0:>7.2f}K {int(cache['num_slabs']):>6} {int(cache['objs_per_slab']):>8} {size:>10} {cache['name']}")
            stdscr.addnstr(row, 0, line, max(width - 1, 0))
        stdscr.refresh()
        until = time.monotonic() + args.delay
        while time.monotonic() < until:
            ch = stdscr.getch()
            if ch in (ord('q'), ord('Q')):
                return 0
            if ch != -1:
                key = chr(ch)
                if key in 'abclnosu':
                    sort_mode = key
                    break
            time.sleep(0.1)


def main() -> int:
    parser = argparse.ArgumentParser(description='display kernel slab cache information')
    parser.add_argument('-d', '--delay', type=float, default=3.0, help='update delay')
    parser.add_argument('-o', '--once', action='store_true', help='display once and exit')
    parser.add_argument('-s', '--sort', default=SORT_DEFAULT, choices=list('abclnosu'), help='sort field')
    parser.add_argument('--human', action='store_true', help='show human-readable sizes')
    args = parser.parse_args()

    if args.once:
        try:
            return print_once(parse_slabinfo(), args.sort, args.human)
        except OSError as exc:
            print(f'slabtop: {exc}', file=sys.stderr)
            return 1
    return curses.wrapper(run_curses, args)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
