#!/usr/bin/env python3
"""sysctl - configure kernel parameters at runtime"""

import argparse
import os
import re
import sys
from pathlib import Path

PROC_SYS = Path('/proc/sys')
DEFAULT_CONF = '/etc/sysctl.conf'
SYSTEM_DIRS = [
    '/run/sysctl.d',
    '/etc/sysctl.d',
    '/usr/local/lib/sysctl.d',
    '/usr/lib/sysctl.d',
    '/lib/sysctl.d',
]


def key_to_path(key: str) -> Path:
    return PROC_SYS / key.replace('.', '/')


def path_to_key(path: Path) -> str:
    return str(path.relative_to(PROC_SYS)).replace('/', '.')


def is_forbidden(path: Path) -> bool:
    return path.name == 'stat_refresh'


def read_key(key: str) -> str:
    path = key_to_path(key)
    if is_forbidden(path):
        raise OSError('reading stat_refresh is not supported')
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read().rstrip('\n')


def write_key(key: str, value: str) -> None:
    path = key_to_path(key)
    if is_forbidden(path):
        raise OSError('writing stat_refresh is not supported')
    with open(path, 'w', encoding='utf-8', errors='replace') as f:
        f.write(value)
        if not value.endswith('\n'):
            f.write('\n')


def emit_entry(key: str, value: str, args: argparse.Namespace) -> None:
    if args.names:
        print(key)
        return
    if args.values_only:
        if args.binary:
            sys.stdout.write(value)
        else:
            print(value)
        return
    lines = value.splitlines() or ['']
    if args.binary:
        sys.stdout.write(value)
        return
    for index, line in enumerate(lines):
        if index == 0:
            print(f'{key} = {line}')
        else:
            print(f'{key} = {line}')


def iter_keys(include_deprecated: bool) -> list[tuple[str, Path]]:
    entries = []
    for root, dirs, files in os.walk(PROC_SYS):
        dirs[:] = [d for d in dirs if not d.startswith('.')]
        for name in files:
            path = Path(root) / name
            if is_forbidden(path):
                continue
            if not include_deprecated and 'deprecated' in path.parts:
                continue
            key = path_to_key(path)
            entries.append((key, path))
    entries.sort(key=lambda item: item[0])
    return entries


def read_all(args: argparse.Namespace) -> int:
    pattern = re.compile(args.pattern) if args.pattern else None
    rc = 0
    for key, path in iter_keys(args.deprecated):
        if pattern and not pattern.search(key):
            continue
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                emit_entry(key, f.read().rstrip('\n'), args)
        except OSError as exc:
            rc = 1
            if not args.ignore:
                print(f'sysctl: cannot read {key}: {exc}', file=sys.stderr)
    return rc


def parse_assignment(text: str) -> tuple[str, str]:
    key, value = text.split('=', 1)
    return key.strip(), value.strip()


def apply_assignment(text: str, args: argparse.Namespace) -> int:
    key, value = parse_assignment(text)
    try:
        write_key(key, value)
        if not args.quiet:
            emit_entry(key, read_key(key), argparse.Namespace(names=False, values_only=False, binary=False))
        return 0
    except OSError as exc:
        if not args.ignore:
            print(f'sysctl: cannot write {key}: {exc}', file=sys.stderr)
        return 1


def parse_conf(path: str) -> list[tuple[str, str]]:
    items = []
    with open(path, encoding='utf-8', errors='replace') as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = parse_assignment(line.split('#', 1)[0])
            if key:
                items.append((key, value))
    return items


def load_file(path: str, args: argparse.Namespace) -> int:
    rc = 0
    try:
        items = parse_conf(path)
    except OSError as exc:
        print(f'sysctl: cannot read {path}: {exc}', file=sys.stderr)
        return 1
    for key, value in items:
        try:
            write_key(key, value)
            if not args.quiet:
                emit_entry(key, read_key(key), argparse.Namespace(names=False, values_only=False, binary=False))
        except OSError as exc:
            rc = 1
            if not args.ignore:
                print(f'sysctl: cannot write {key}: {exc}', file=sys.stderr)
    return rc


def load_system(args: argparse.Namespace) -> int:
    files = []
    for directory in SYSTEM_DIRS:
        path = Path(directory)
        if path.is_dir():
            files.extend(sorted(str(p) for p in path.glob('*.conf')))
    if Path(DEFAULT_CONF).exists():
        files.append(DEFAULT_CONF)
    rc = 0
    for path in files:
        rc |= load_file(path, args)
    return rc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='configure kernel parameters at runtime')
    parser.add_argument('items', nargs='*', help='keys or key=value assignments')
    parser.add_argument('-a', '--all', action='store_true', help='display all variables')
    parser.add_argument('-A', action='store_true', dest='all_alias', help='display all variables')
    parser.add_argument('--deprecated', action='store_true', help='include deprecated variables')
    parser.add_argument('-b', '--binary', action='store_true', help='print value without newline')
    parser.add_argument('-n', dest='values_only', action='store_true', help='print only values')
    parser.add_argument('-e', '--ignore', action='store_true', help='ignore unknown-key errors')
    parser.add_argument('-N', '--names', action='store_true', help='print only variable names')
    parser.add_argument('-q', '--quiet', action='store_true', help='suppress echoed new values')
    parser.add_argument('-r', '--pattern', help='regex filter for -a')
    parser.add_argument('-p', '--load', nargs='?', const=DEFAULT_CONF, metavar='FILE', help='load settings from file')
    parser.add_argument('-w', '--write', action='store_true', help='write key=value pair')
    parser.add_argument('--system', action='store_true', help='load all system configuration files')
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    args.all = args.all or args.all_alias

    if args.system:
        return load_system(args)
    if args.load:
        return load_file(args.load, args)
    if args.all:
        return read_all(args)
    if not args.items:
        parser.print_help(sys.stderr)
        return 1

    rc = 0
    for item in args.items:
        if '=' in item or args.write:
            if '=' not in item:
                print(f'sysctl: invalid assignment: {item}', file=sys.stderr)
                rc = 1
                continue
            rc |= apply_assignment(item, args)
            continue
        try:
            emit_entry(item, read_key(item), args)
        except OSError as exc:
            rc = 1
            if not args.ignore:
                print(f'sysctl: cannot stat {item}: {exc}', file=sys.stderr)
    return rc


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(file=sys.stderr)
        raise SystemExit(130)
