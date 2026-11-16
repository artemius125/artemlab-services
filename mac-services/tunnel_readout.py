"""Read-only presentation data for one tunnel; no tokens or profile settings."""
from pathlib import Path
import contextlib
import plistlib
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime

SUPPORT = Path.home() / 'Library/Application Support/CloudPub Desk'


def readout(identity, hours, support=SUPPORT, now=None, port_filter=None):
    uuid.UUID(identity)
    if hours not in (1, 24, 168, 720):
        raise ValueError('Invalid period')
    if port_filter is not None and (type(port_filter) is not int or not 1024 <= port_filter <= 65535):
        raise ValueError('Invalid port')
    end = time.time() if now is None else now
    start = end - hours * 3600
    totals = dict(bytes_in=0, bytes_out=0, connections=0)
    previous = {}
    buckets = {}
    step = max(30, (end - start) / 240)
    history = support / 'Statistics/History.sqlite3'
    if history.exists():
        with contextlib.closing(sqlite3.connect(history.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            for t, session, port, count, received, sent in db.execute(
                'SELECT t,session,port,connections,bytes_in,bytes_out FROM samples '
                'WHERE profile=? AND t>=? AND t<=? ORDER BY t', (identity, start - 90, end)
            ):
                if port_filter is not None and port != port_filter:
                    continue
                old = previous.get(port)
                values = (count, received, sent)
                if old and old[1] == session and 0 < t - old[0] <= 90 and t >= start:
                    dt = t - old[0]
                    delta = [max(0, value - old_value) for value, old_value in zip(values, old[2])]
                    for key, value in zip(('connections', 'bytes_in', 'bytes_out'), delta):
                        totals[key] += value
                    key = (int((t - start) // step), session, port)
                    entry = buckets.setdefault(key, dict(t=t, incoming=0, outgoing=0, n=0))
                    entry['incoming'] += delta[1] / dt
                    entry['outgoing'] += delta[2] / dt
                    entry['n'] += 1
                    entry['t'] = t
                previous[port] = (t, session, values)
    combined = {}
    for (bucket, session, port), row in buckets.items():
        point = combined.setdefault((bucket, session), dict(t=row['t'], session=str(session), gap_seconds=step*1.8, **{'in': 0., 'out': 0.}))
        point['t'] = max(point['t'], row['t'])
        point['in'] += row['incoming'] / row['n']
        point['out'] += row['outgoing'] / row['n']
    events = []
    engine_file = support / 'EngineState.plist'
    if engine_file.exists():
        engine = plistlib.loads(engine_file.read_bytes())
        log = engine.get('profiles', {}).get(identity, {}).get('log', '')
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
    return dict(ok=True, series=sorted(combined.values(), key=lambda p: p['t']), totals=totals,
                range_start=start, range_end=end, log=log or 'Событий за выбранный период нет.')


if __name__ == '__main__':
    try:
        result = readout(sys.argv[1], int(sys.argv[2]), port_filter=int(sys.argv[3]) if len(sys.argv)>3 else None)
    except (OSError, ValueError, sqlite3.Error, KeyError):
        result = dict(ok=False, message='Не удалось прочитать историю туннеля.')
    sys.stdout.buffer.write(plistlib.dumps(result, fmt=plistlib.FMT_BINARY))
