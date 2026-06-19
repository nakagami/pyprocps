#!/usr/bin/env python3
"""w - show who is logged in and what they are doing"""

import argparse
import os
import re
import struct
import time
from pathlib import Path

HZ = os.sysconf('SC_CLK_TCK')
UTMP_STRUCT = struct.Struct('=h2xi32s4s32s256shhiii4i20s')
USER_PROCESS = 7
UTMP_PATHS = ['/var/run/utmp', '/run/utmp', '/var/run/utmpx']


def read_uptime() -> float:
    try:
        with open('/proc/uptime') as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def read_loadavg() -> tuple[float, float, float]:
    try:
        with open('/proc/loadavg') as f:
            fields = f.read().split()
            return float(fields[0]), float(fields[1]), float(fields[2])
    except (OSError, ValueError, IndexError):
        return 0.0, 0.0, 0.0


def fmt_uptime(seconds: float) -> str:
    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    mins = int((seconds % 3600) // 60)
    if days:
        return f'{days} day{"s" if days != 1 else ""}, {hours:02d}:{mins:02d}'
    return f'{hours:02d}:{mins:02d}'


def header_line(user_count: int) -> str:
    now = time.strftime('%H:%M:%S')
    load1, load5, load15 = read_loadavg()
    return (f' {now} up {fmt_uptime(read_uptime())},  {user_count} user'
            f"{'s' if user_count != 1 else ''},  load average: {load1:.2f}, {load5:.2f}, {load15:.2f}")


def _build_cgroup_tty_map() -> dict[str, str]:
    """Return a mapping of systemd session ID to TTY name, from /proc cgroup entries."""
    result: dict[str, str] = {}
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            with open(f'/proc/{name}/stat') as f:
                data = f.read()
            left = data.index('(')
            right = data.rindex(')')
            tty = tty_name(int(data[right + 2:].split()[4]))
            if tty == '?':
                continue
            with open(f'/proc/{name}/cgroup') as f:
                cg = f.read()
            m = re.search(r'session-(\w+)\.scope', cg)
            if m:
                sess_id = m.group(1)
                result.setdefault(sess_id, tty)
        except (OSError, ValueError, IndexError):
            continue
    return result


def _read_systemd_sessions() -> list[dict[str, object]]:
    """Read user login sessions from /run/systemd/sessions/ as a utmp fallback."""
    sess_dir = Path('/run/systemd/sessions')
    if not sess_dir.is_dir():
        return []
    cgroup_tty = _build_cgroup_tty_map()
    records = []
    for entry in sess_dir.iterdir():
        try:
            fields: dict[str, str] = {}
            with entry.open() as f:
                for line in f:
                    if '=' in line and not line.startswith('#'):
                        k, v = line.strip().split('=', 1)
                        fields[k] = v
            if fields.get('TYPE') != 'tty' or fields.get('CLASS') != 'user':
                continue
            tty = cgroup_tty.get(entry.name, '?')
            login_time = int(fields.get('REALTIME', 0)) // 1_000_000
            records.append({
                'pid': int(fields.get('LEADER', 0)),
                'tty': tty,
                'user': fields.get('USER', ''),
                'host': fields.get('REMOTE_HOST', ''),
                'login_time': login_time,
            })
        except (OSError, ValueError, KeyError):
            continue
    return records


def read_utmp_records() -> list[dict[str, object]]:
    records = []
    for path in UTMP_PATHS:
        if not Path(path).exists():
            continue
        try:
            with open(path, 'rb') as f:
                while True:
                    chunk = f.read(UTMP_STRUCT.size)
                    if len(chunk) < UTMP_STRUCT.size:
                        break
                    values = UTMP_STRUCT.unpack(chunk)
                    if values[0] != USER_PROCESS:
                        continue
                    line = values[2].split(b'\x00', 1)[0].decode('utf-8', errors='replace')
                    user = values[4].split(b'\x00', 1)[0].decode('utf-8', errors='replace')
                    host = values[5].split(b'\x00', 1)[0].decode('utf-8', errors='replace')
                    records.append({
                        'pid': values[1],
                        'tty': line,
                        'user': user,
                        'host': host,
                        'login_time': values[9],
                    })
            break
        except OSError:
            continue
    if not records:
        records = _read_systemd_sessions()
    return records


def tty_name(tty_nr: int) -> str:
    if tty_nr == 0:
        return '?'
    major = (tty_nr >> 8) & 0xfff
    minor = (tty_nr & 0xff) | ((tty_nr >> 20) << 8)
    if major == 136:
        return f'pts/{minor}'
    if major == 4:
        return f'tty{minor}' if minor < 64 else f'ttyS{minor - 64}'
    return '?'


def read_process_stat(pid: int) -> dict[str, object] | None:
    try:
        with open(f'/proc/{pid}/stat') as f:
            data = f.read()
        left = data.index('(')
        right = data.rindex(')')
        rest = data[right + 2:].split()
        return {
            'pid': pid,
            'comm': data[left + 1:right],
            'tty': tty_name(int(rest[4])),
            'pgrp': int(rest[2]),
            'tpgid': int(rest[5]),
            'utime': int(rest[11]),
            'stime': int(rest[12]),
        }
    except (OSError, ValueError, IndexError):
        return None


def read_process_cmdline(pid: int) -> str:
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
        return ''


def collect_tty_processes() -> dict[str, list[dict[str, object]]]:
    result: dict[str, list[dict[str, object]]] = {}
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        stat = read_process_stat(int(name))
        if stat is None or stat['tty'] == '?':
            continue
        result.setdefault(str(stat['tty']), []).append(stat)
    return result


def fmt_duration(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    if seconds >= 86400 * 100:
        return f'{seconds // 86400}days'
    if seconds >= 3600:
        return f'{seconds // 3600}:{(seconds % 3600) // 60:02d}'
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


def fmt_login(ts: int) -> str:
    if ts <= 0:
        return '??:??'
    when = time.localtime(ts)
    now = time.localtime()
    if when.tm_year == now.tm_year and when.tm_yday == now.tm_yday:
        return time.strftime('%H:%M', when)
    if when.tm_year == now.tm_year:
        return f"{time.strftime('%b', when)}{when.tm_mday:>2}"
    return time.strftime('%Y', when)


def tty_idle(tty: str) -> float:
    path = Path('/dev') / tty
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return 0.0


def process_cpu_seconds(proc: dict[str, object]) -> float:
    return (int(proc['utime']) + int(proc['stime'])) / HZ


def summarize_tty(tty: str, procs: list[dict[str, object]], login_pid: int) -> tuple[str, str, str]:
    jcpu = sum(process_cpu_seconds(proc) for proc in procs)
    foreground = next((proc for proc in procs if int(proc['pgrp']) == int(proc['tpgid']) and int(proc['tpgid']) != -1), None)
    current = foreground or next((proc for proc in procs if int(proc['pid']) == login_pid), None)
    if current is None and procs:
        current = max(procs, key=lambda proc: int(proc['pid']))
    pcpu = process_cpu_seconds(current) if current else 0.0
    what = read_process_cmdline(int(current['pid'])) if current else ''
    return fmt_duration(jcpu), fmt_duration(pcpu), what or '-'


def main() -> int:
    parser = argparse.ArgumentParser(description='show who is logged in and what they are doing')
    parser.parse_args()

    records = read_utmp_records()
    tty_processes = collect_tty_processes()

    try:
        term_width = os.get_terminal_size().columns
    except OSError:
        term_width = 80
    # columns before WHAT: user(8) sp tty(8) sp host(16) sp login(7) sp idle(6) sp jcpu(6) sp pcpu(6) sp = 64
    what_width = max(term_width - 64, 8)

    print(header_line(len(records)))
    print('USER     TTY      FROM             LOGIN@   IDLE   JCPU   PCPU WHAT')
    for rec in records:
        tty = str(rec['tty'])
        procs = tty_processes.get(tty, [])
        jcpu, pcpu, what = summarize_tty(tty, procs, int(rec['pid']))
        print(f"{str(rec['user'])[:8]:<8} {tty[:8]:<8} {str(rec['host'])[:16]:<16} {fmt_login(int(rec['login_time'])):>7}"
              f" {fmt_duration(tty_idle(tty)):>6} {jcpu:>6} {pcpu:>6} {what[:what_width]}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
