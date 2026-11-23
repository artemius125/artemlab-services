"""Count observed changes to ArtemLab telemetry files without requesting status."""
import argparse
import collections
import json
from pathlib import Path
import time


def observe(paths):
    state = {}
    for path in paths:
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        state[path] = (info.st_ino, info.st_mtime_ns, info.st_size)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=Path.home())
    parser.add_argument('--cooling', type=Path, default=Path('/var/run/artemlab-cooling.json'))
    parser.add_argument('--seconds', type=int, default=600)
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error('--seconds must be positive')
    support = args.home / 'Library/Application Support/CloudPub Desk'
    tools = args.home / 'Servers/Tools'
    statistics = support / 'Statistics'
    tracked = [support / 'EngineState.plist', support / 'TunnelResources.plist',
               tools / 'Service-state.plist', args.cooling]
    for db in [tools / 'Service-resources.sqlite3', statistics / 'History.sqlite3', support / 'Telemetry.sqlite3']:
        tracked.extend(Path(str(db) + suffix) for suffix in ('', '-wal', '-shm', '-journal'))

    def snapshot():
        return observe([*tracked, *statistics.glob('*.plist')])

    previous = snapshot()
    changes = collections.Counter()
    started = time.monotonic()
    while time.monotonic() - started < args.seconds:
        time.sleep(min(1, max(0, args.seconds - (time.monotonic() - started))))
        current = snapshot()
        for path in previous.keys() | current.keys():
            if current.get(path) != previous.get(path):
                key = 'worker-plist' if path.parent == statistics and path.suffix == '.plist' else path.name
                changes[key] += 1
        previous = current
    print(json.dumps({'seconds': round(time.monotonic() - started, 2),
                      'observed_metadata_changes': changes}, sort_keys=True))


if __name__ == '__main__':
    main()
