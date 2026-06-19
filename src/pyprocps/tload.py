#!/usr/bin/env python3
"""tload - graphical representation of system load average"""

import argparse
import os
import sys
import time


def read_loadavg() -> tuple[float, float, float]:
    with open('/proc/loadavg') as handle:
        fields = handle.read().split()
    return float(fields[0]), float(fields[1]), float(fields[2])


def terminal_size(handle) -> tuple[int, int]:
    try:
        size = os.get_terminal_size(handle.fileno())
        return size.lines, size.columns
    except OSError:
        return 24, 80


def scale_rows(rows: int, scale: float) -> list[int]:
    marks = []
    level = 1.0
    while level < scale:
        row = rows - 1 - int(level * rows / scale)
        if 0 <= row < rows:
            marks.append(row)
        level += 1.0
    return marks


def render(graph: list[list[str]], loads: tuple[float, float, float], scale: float) -> str:
    rows = len(graph)
    cols = len(graph[0]) if rows else 0
    frame = [line[:] for line in graph]
    for row in scale_rows(rows, scale):
        for col in range(cols):
            if frame[row][col] == ' ':
                frame[row][col] = '-'
    label = f' {loads[0]:.2f}, {loads[1]:.2f}, {loads[2]:.2f}'
    if rows:
        for index, char in enumerate(label[:cols]):
            frame[0][index] = char
    return '\033[H' + '\n'.join(''.join(line) for line in frame)


def main() -> int:
    parser = argparse.ArgumentParser(description='graphical representation of system load average')
    parser.add_argument('-s', '--scale', type=float)
    parser.add_argument('-d', '--delay', type=int, default=5)
    parser.add_argument('tty', nargs='?')
    args = parser.parse_args()
    handle = open(args.tty, 'w') if args.tty else sys.stdout
    try:
        rows, cols = terminal_size(handle)
        scale = args.scale if args.scale is not None else 1.0
        graph = [[' ' for _ in range(cols)] for _ in range(rows)]
        col = 0
        handle.write('\033[2J\033[H')
        handle.flush()
        while True:
            new_rows, new_cols = terminal_size(handle)
            if new_rows != rows or new_cols != cols:
                rows, cols = new_rows, new_cols
                if args.scale is None:
                    scale = float(max(rows, 1))
                graph = [[' ' for _ in range(cols)] for _ in range(rows)]
                col = 0
            if col >= cols:
                for row in range(rows):
                    graph[row] = graph[row][1:] + [' ']
                col = cols - 1
            for row in range(rows):
                graph[row][col] = ' '
            loads = read_loadavg()
            height = 0 if scale <= 0 else int(loads[0] * rows / scale)
            height = max(0, min(rows, height))
            for offset in range(height):
                graph[rows - 1 - offset][col] = '*'
            handle.write(render(graph, loads, scale))
            handle.flush()
            col += 1
            time.sleep(max(args.delay, 1))
    finally:
        if args.tty:
            handle.close()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
