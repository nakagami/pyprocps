#!/usr/bin/env python3
"""pwdx - print the working directory of a process"""

import argparse
import os
import sys


def pid_from_arg(text: str) -> int:
    value = text.rstrip('/')
    if value.startswith('/proc/'):
        value = value[6:]
    return int(value)


def main() -> int:
    parser = argparse.ArgumentParser(description='print the working directory of a process')
    parser.add_argument('pids', nargs='+')
    args = parser.parse_args()
    failed = False
    for item in args.pids:
        try:
            pid = pid_from_arg(item)
            print(f'{pid}: {os.readlink(f"/proc/{pid}/cwd")}')
        except (ValueError, OSError) as exc:
            try:
                pid_text = str(pid_from_arg(item))
            except ValueError:
                pid_text = item
            print(f'pwdx: {pid_text}: {exc}', file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
