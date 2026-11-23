"""Read-only, streaming presentation of tunnel traffic and events."""
from pathlib import Path
from collections import deque
import contextlib
import heapq
import json
import plistlib
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime

import desk_data as data

SUPPORT = data.SUPPORT
COUNTERS = ('connections', 'bytes_in', 'bytes_out')
RECENT = deque(maxlen=120)


def legacy_rows(path, port_filter, start, end):
    if not path.is_file():
        return
    # Legacy lines were appended in timestamp order, before the SQLite migration.
    with path.open() as stream:
        for line in stream:
            try:
                sample = json.loads(line)
                stamp = float(sample['t'])
                if start <= stamp <= end:
                    for row in sample['routes'].values():
                        port = row['local_port']
                        if port_filter is None or port == port_filter:
                            yield stamp, float(sample['since']), port, *(int(row[key]) for key in COUNTERS)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue


def sqlite_rows(path, identity, port, start, end):
    if not path.is_file():
        return
    with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
        sql = ('SELECT t,session,port,connections,bytes_in,bytes_out FROM samples '
               'WHERE profile=? AND t>=? AND t<=?')
        params = [identity, start, end]
        if port is not None:
            sql += ' AND port=?'
            params.append(port)
        yield from db.execute(sql + ' ORDER BY t', params)


def traffic(identity, start, end, support, port=None, live=()):
    totals = dict.fromkeys(COUNTERS, 0)
    previous = {}
    buckets = {}
    generations = {}
    step = max(30, (end - start) / 240)
    history = support / 'Statistics'
    samples = heapq.merge(
        legacy_rows(history / (identity + '.history.jsonl'), port, start - 90, end),
        sqlite_rows(history / 'History.sqlite3', identity, port, start - 90, end),
        live,
        key=lambda row: row[0],
    )
    def add(stamp, segment, current_port, elapsed, delta, max_gap=90):
        for key, value in zip(COUNTERS, delta):
            totals[key] += value
        index = int((stamp - start) // step)
        group = buckets.setdefault(index, {})
        # A display bucket retains only the latest contiguous group for a port.
        # Totals still include all valid intervals.
        entry = group.get(current_port)
        if entry and entry[0] != segment and entry[1] > stamp:
            return
        if not entry or entry[0] != segment:
            entry = group[current_port] = [segment, stamp, 0, 0, 0, max_gap]
        entry[1] = max(entry[1], stamp)
        entry[5] = max(entry[5], max_gap)
        entry[2] += elapsed
        entry[3] += delta[1]
        entry[4] += delta[2]

    for stamp, session, current_port, *values in samples:
        old = previous.get(current_port)
        if old and stamp == old[0]:
            continue
        elapsed = stamp - old[0] if old else 0
        valid = old and old[1] == session and 0 < elapsed <= 90 and all(a >= b for a,b in zip(values,old[2]))
        if not valid:
            generations[current_port] = stamp
        elif stamp >= start:
            segment = (session, generations[current_port])
            duration = min(elapsed, stamp-start)
            if duration > 0:
                delta = [round((a-b)*duration/elapsed) for a,b in zip(values,old[2])]
                add(stamp,segment,current_port,duration,delta)
        previous[current_port] = (stamp, session, values)

    rollups = support / 'Telemetry.sqlite3'
    if rollups.is_file():
        with contextlib.closing(sqlite3.connect(rollups.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            sql = 'SELECT t,session,port,elapsed,connections,bytes_in,bytes_out FROM traffic WHERE profile=? AND t>=? AND t<=?'
            params = [identity, start, end+390]
            if port is not None:
                sql += ' AND port=?'
                params.append(port)
            first_live = live[0][0] if live else end + 1
            for stamp, session, current_port, elapsed, count, received, sent in db.execute(sql + ' ORDER BY t', params):
                stop = min(stamp, first_live, end)
                duration = stop - max(stamp - elapsed, start)
                if duration > 0:
                    delta = [round(value * duration / elapsed) for value in (count, received, sent)]
                    add(stop, ('history', session), current_port, duration, delta, 540)
    points = []
    for group in buckets.values():
        ordered = sorted(group.items())
        points.append(dict(t=max(row[1] for _,row in ordered),
            session=str([(port, row[0]) for port,row in ordered]), gap_seconds=max(step*1.8, *(row[5] for _,row in ordered)),
            **{'in':sum(row[3]/row[2] for _,row in ordered),
               'out':sum(row[4]/row[2] for _,row in ordered)}))
    return totals, sorted(points,key=lambda point:point['t'])


def readout(identity, hours, support=SUPPORT, now=None, port_filter=None):
    uuid.UUID(identity)
    if hours not in (1, 24, 168, 720):
        raise ValueError('Invalid period')
    if port_filter is not None and (type(port_filter) is not int or not 1024 <= port_filter <= 65535):
        raise ValueError('Invalid port')
    end = time.time() if now is None else now
    start = end - hours * 3600
    live = sorted(row for _,profiles in RECENT.copy() for row in profiles.get(identity, ())
                  if start - 90 <= row[0] <= end and (port_filter is None or port_filter == row[2]))
    totals, series = traffic(identity,start,end,support,port_filter,live)
    events = []
    log = data.engine_status(support).get('profiles', {}).get(identity, {}).get('log', '')
    if not log:
        try:
            with (support / 'Events' / (identity + '.log')).open('rb') as stream:
                stream.seek(max(0, stream.seek(0, 2) - 131072))
                log = stream.read().decode('utf8', errors='replace')
        except OSError:
            pass
    for line in log.splitlines():
        try:
            stamp = datetime.strptime(line[:19], '%Y-%m-%d %H:%M:%S').timestamp()
        except ValueError:
            continue
        if start <= stamp <= end:
            events.append(line)
    log = '\n'.join(events[-200:])
    log = re.sub(r'(?i)(token|authorization|password|секрет)\s*[:=]\s*\S+', r'\1=[скрыто]', log)
    log = re.sub(r'(?i)bearer\s+\S+', 'Bearer [скрыто]', log)
    return dict(ok=True, series=series, totals=totals, range_start=start, range_end=end,
                log=log or 'Событий за выбранный период нет.')


if __name__ == '__main__':
    try:
        result = readout(sys.argv[1], int(sys.argv[2]), port_filter=int(sys.argv[3]) if len(sys.argv)>3 else None)
    except (OSError, ValueError, sqlite3.Error, KeyError):
        result = dict(ok=False, message='Не удалось прочитать историю туннеля.')
    sys.stdout.buffer.write(plistlib.dumps(result, fmt=plistlib.FMT_BINARY))
