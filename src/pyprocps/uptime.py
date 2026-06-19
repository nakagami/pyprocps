#!/usr/bin/env python3
"""uptime - tell how long the system has been running"""

import argparse
import os
import struct
import sys
import time

UTMP_STRUCT = struct.Struct('hi32s4s32s256shhhhiili4i20s')
USER_PROCESS = 7


def read_uptime(container: bool) -> float:
    path = '/proc/1/uptime' if container else '/proc/uptime'
    try:
        with open(path) as handle:
            return float(handle.read().split()[0])
    except OSError:
        with open('/proc/uptime') as handle:
            return float(handle.read().split()[0])


def read_loadavg() -> tuple[float, float, float]:
    with open('/proc/loadavg') as handle:
        fields = handle.read().split()
    return float(fields[0]), float(fields[1]), float(fields[2])


def count_utmp_users() -> int:
    try:
        count = 0
        with open('/var/run/utmp', 'rb') as handle:
            while True:
                chunk = handle.read(UTMP_STRUCT.size)
                if len(chunk) < UTMP_STRUCT.size:
                    break
                record = UTMP_STRUCT.unpack(chunk)
                if record[0] == USER_PROCESS and record[4].split(b'\0', 1)[0]:
                    count += 1
        return count
    except OSError:
        return -1


def count_loginuid_users() -> int:
    users = set()
    try:
        with open('/proc/self/loginuid') as handle:
            current = int(handle.read().strip())
        if current >= 0 and current != 4294967295:
            users.add(current)
    except (OSError, ValueError):
        pass
    try:
        for entry in os.listdir('/proc'):
            if not entry.isdigit():
                continue
            try:
                with open(f'/proc/{entry}/loginuid') as handle:
                    loginuid = int(handle.read().strip())
                if loginuid >= 0 and loginuid != 4294967295:
                    users.add(loginuid)
            except (OSError, ValueError):
                continue
    except OSError:
        return 0
    return len(users)


def user_count() -> int:
    count = count_utmp_users()
    if count >= 0:
        return count
    return count_loginuid_users()


def format_pretty(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f'{days} day' + ('s' if days != 1 else ''))
    if hours:
        parts.append(f'{hours} hour' + ('s' if hours != 1 else ''))
    if minutes or not parts:
        parts.append(f'{minutes} minute' + ('s' if minutes != 1 else ''))
    return 'up ' + ', '.join(parts)


def format_default_uptime(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        day_text = f'{days} day' + ('s' if days != 1 else '')
        return f'up {day_text}, {hours:02d}:{minutes:02d}'
    if hours:
        return f'up {hours:02d}:{minutes:02d}'
    return f'up {minutes} min'


def main() -> int:
    parser = argparse.ArgumentParser(description='tell how long the system has been running')
    parser.add_argument('-p', '--pretty', action='store_true')
    parser.add_argument('-s', '--since', action='store_true')
    parser.add_argument('-r', '--raw', action='store_true')
    parser.add_argument('-c', '--container', action='store_true')
    args = parser.parse_args()
    uptime_seconds = read_uptime(args.container)
    uptime_int = int(uptime_seconds)
    loads = read_loadavg()
    users = user_count()
    now = time.time()
    boot_time = now - uptime_seconds
    if args.pretty:
        print(format_pretty(uptime_int))
        return 0
    if args.since:
        print(time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(boot_time)))
        return 0
    if args.raw:
        print(f'{int(now)} {uptime_int} {users} {loads[0]:.2f} {loads[1]:.2f} {loads[2]:.2f}')
        return 0
    clock = time.strftime('%H:%M:%S')
    user_text = f'{users} user' + ('s' if users != 1 else '')
    print(f' {clock} {format_default_uptime(uptime_int)},  {user_text},  load average: {loads[0]:.2f}, {loads[1]:.2f}, {loads[2]:.2f}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
