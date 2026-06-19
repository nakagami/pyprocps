#!/usr/bin/env python3
"""kill - send a signal to a process"""

import argparse
import os
import sys

SIGNALS = {
    'HUP': 1, 'INT': 2, 'QUIT': 3, 'ILL': 4, 'TRAP': 5, 'ABRT': 6, 'BUS': 7,
    'FPE': 8, 'KILL': 9, 'USR1': 10, 'SEGV': 11, 'USR2': 12, 'PIPE': 13,
    'ALRM': 14, 'TERM': 15, 'STKFLT': 16, 'CHLD': 17, 'CONT': 18, 'STOP': 19,
    'TSTP': 20, 'TTIN': 21, 'TTOU': 22, 'URG': 23, 'XCPU': 24, 'XFSZ': 25,
    'VTALRM': 26, 'PROF': 27, 'WINCH': 28, 'IO': 29, 'PWR': 30, 'SYS': 31,
}
NUM_TO_NAME = {value: key for key, value in SIGNALS.items()}


def parse_signal(text: str) -> int:
    value = text.strip()
    if value.startswith('-'):
        value = value[1:]
    if value.upper().startswith('SIG'):
        value = value[3:]
    if value.isdigit():
        signum = int(value)
        if signum in NUM_TO_NAME:
            return signum
    else:
        signum = SIGNALS.get(value.upper())
        if signum is not None:
            return signum
    raise ValueError(f'invalid signal: {text}')


def maybe_signal_token(text: str) -> bool:
    try:
        parse_signal(text)
        return True
    except ValueError:
        return False


def print_signal_list() -> None:
    for signum in sorted(NUM_TO_NAME):
        print(NUM_TO_NAME[signum])


def print_signal_table() -> None:
    items = [f'{signum:>2}) {NUM_TO_NAME[signum]:<8}' for signum in sorted(NUM_TO_NAME)]
    for index in range(0, len(items), 5):
        print(' '.join(items[index:index + 5]).rstrip())


def main() -> int:
    argv = sys.argv[1:]
    implicit_signal = None
    if argv and argv[0].startswith('-') and argv[0] not in {
        '-l', '--list', '-L', '--table', '-s', '--signal', '--help', '-h', '--',
    }:
        if maybe_signal_token(argv[0]):
            implicit_signal = argv[0][1:]
            argv = argv[1:]
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('-l', '--list', nargs='?', const='')
    parser.add_argument('-L', '--table', action='store_true')
    parser.add_argument('-s', '--signal')
    parser.add_argument('-h', '--help', action='help')
    parser.add_argument('pids', nargs='*')
    args = parser.parse_args(argv)
    if args.list is not None:
        if args.list == '':
            print_signal_list()
            return 0
        try:
            print(NUM_TO_NAME[parse_signal(args.list)])
            return 0
        except (KeyError, ValueError):
            print(f'kill: unknown signal {args.list}', file=sys.stderr)
            return 1
    if args.table:
        print_signal_table()
        return 0
    signal_text = args.signal if args.signal is not None else implicit_signal or 'TERM'
    try:
        signum = parse_signal(signal_text)
    except ValueError as exc:
        print(f'kill: {exc}', file=sys.stderr)
        return 1
    if not args.pids:
        print('kill: pid required', file=sys.stderr)
        return 1
    failed = False
    for pid_text in args.pids:
        try:
            os.kill(int(pid_text), signum)
        except (ValueError, OSError) as exc:
            print(f'kill: {pid_text}: {exc}', file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
