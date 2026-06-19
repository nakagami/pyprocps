#!/usr/bin/env python3
"""watch - execute a program periodically, showing output fullscreen"""

import argparse
import curses
import re
import shlex
import socket
import subprocess
import time

ANSI_RE = re.compile(r'(\x1b\[[0-9;]*m)')
ANSI_ATTRS = {
    '1': curses.A_BOLD,
    '7': curses.A_REVERSE,
}


def run_command(command: list[str], use_exec: bool) -> tuple[str, int]:
    try:
        if use_exec:
            proc = subprocess.run(command, capture_output=True, text=True)
        else:
            proc = subprocess.run(' '.join(command), shell=True, capture_output=True, text=True)
        return proc.stdout + proc.stderr, proc.returncode
    except Exception as exc:
        return f'watch: {exc}\n', 127


def attr_from_sgr(code: str) -> int:
    if code == '\x1b[m':
        return curses.A_NORMAL
    attrs = curses.A_NORMAL
    codes = code[2:-1].split(';') if code.endswith('m') else []
    for item in codes:
        attrs |= ANSI_ATTRS.get(item, 0)
    return attrs


def parse_ansi(line: str, enable_color: bool) -> list[tuple[str, int]]:
    if not enable_color:
        return [(ANSI_RE.sub('', line), curses.A_NORMAL)]
    parts = ANSI_RE.split(line)
    attrs = curses.A_NORMAL
    out = []
    for part in parts:
        if not part:
            continue
        if ANSI_RE.fullmatch(part):
            attrs = attr_from_sgr(part)
        else:
            out.append((part, attrs))
    return out or [('', curses.A_NORMAL)]


def draw_screen(stdscr, args, command_text: str) -> int:
    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.keypad(True)
    previous = None
    same_count = 0
    next_tick = time.monotonic()

    while True:
        output, rc = run_command(args.command, args.exec_mode)
        changed = previous is not None and output != previous
        same_count = same_count + 1 if output == previous else 0
        if args.chgexit and changed:
            return 0
        if args.equexit is not None and same_count >= args.equexit:
            return 0
        if rc != 0 and args.beep:
            curses.beep()
        if rc != 0 and args.errexit:
            return rc

        stdscr.erase()
        height, width = stdscr.getmaxyx()
        row = 0
        if not args.no_title:
            now = time.strftime('%a %b %d %H:%M:%S %Y')
            interval = f'{args.interval:g}'
            title = f'Every {interval}s: {command_text}   {socket.gethostname()}   {now}'
            stdscr.addnstr(0, 0, title, max(width - 1, 0), curses.A_REVERSE)
            row = 2

        prev_lines = previous.splitlines() if previous is not None else []
        lines = output.splitlines() or ['']
        for index, line in enumerate(lines[:max(height - row, 0)]):
            attr = curses.A_NORMAL
            if args.differences and index < len(prev_lines) and line != prev_lines[index]:
                attr = curses.A_REVERSE
            elif args.differences == 'cumulative' and changed:
                attr = curses.A_REVERSE
            col = 0
            text = line if args.no_linewrap else line[:max(width - 1, 0)]
            for segment, seg_attr in parse_ansi(text, args.color):
                if col >= width - 1:
                    break
                stdscr.addnstr(row + index, col, segment, max(width - 1 - col, 0), attr | seg_attr)
                col += len(segment)
        stdscr.refresh()
        previous = output

        deadline = next_tick + args.interval if args.precise else None
        while True:
            stdscr.getch()
            now = time.monotonic()
            if args.precise:
                if now >= deadline:
                    next_tick = deadline
                    break
                time.sleep(min(0.1, max(deadline - now, 0)))
            else:
                if now - next_tick >= args.interval:
                    next_tick = now
                    break
                time.sleep(0.1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='execute a program periodically, showing output fullscreen')
    parser.add_argument('-n', '--interval', type=float, default=2.0, help='update interval in seconds')
    parser.add_argument('-d', '--differences', nargs='?', const='line', choices=('line', 'cumulative'), help='highlight changes')
    parser.add_argument('-t', '--no-title', action='store_true', help='turn off header')
    parser.add_argument('-b', '--beep', action='store_true', help='beep on non-zero exit')
    parser.add_argument('-e', '--errexit', action='store_true', help='exit on command error')
    parser.add_argument('-g', '--chgexit', action='store_true', help='exit when output changes')
    parser.add_argument('-q', '--equexit', type=int, help='exit when output is unchanged N times')
    parser.add_argument('-c', '--color', action='store_true', help='interpret ANSI color sequences')
    parser.add_argument('-x', '--exec', dest='exec_mode', action='store_true', help='pass command directly to exec')
    parser.add_argument('-w', '--no-linewrap', action='store_true', help='turn off line wrapping')
    parser.add_argument('-p', '--precise', action='store_true', help='attempt precise timing')
    parser.add_argument('command', nargs=argparse.REMAINDER, help='command to run')
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command and args.command[0] == '--':
        args.command = args.command[1:]
    if not args.command:
        parser.error('missing command')
    command_text = ' '.join(shlex.quote(part) for part in args.command)
    return curses.wrapper(draw_screen, args, command_text)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
