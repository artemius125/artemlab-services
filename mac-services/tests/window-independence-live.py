#!/opt/local/bin/python3.12
"""Verify that closing the installed panel preserves its controller and workers."""
import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path.home() / 'Servers/Tools'))
import desk_data


def snapshot():
    engine = desk_data.engine_status()
    if not engine.get('agent_pid'):
        raise RuntimeError('Controller did not answer')
    workers = {}
    for identity, profile in engine['profiles'].items():
        if profile.get('running'):
            pid = profile['worker_pid']
            if not desk_data.worker_status(pid):
                raise RuntimeError('Running worker did not answer')
            workers[identity] = pid
    return engine['agent_pid'], workers


def running():
    commands = subprocess.check_output(['/bin/ps', '-axo', 'comm='], text=True, errors='replace')
    return any(c.startswith('/Applications/') and c.endswith('/Contents/MacOS/MacServers')
               for c in commands.splitlines())


def main():
    before = snapshot()
    opened = running()
    start = time.monotonic()
    try:
        if opened:
            subprocess.run(['/usr/bin/osascript', '-e',
                            'tell application id "home.artemlab.ServiceDesk" to quit'],
                           check=True, timeout=10)
        for _ in range(20):
            if not running():
                break
            time.sleep(.25)
        if running():
            raise RuntimeError('Panel remained open')
        for _ in range(6):
            time.sleep(5)
            if snapshot() != before:
                raise RuntimeError('Tunnel processes changed with panel closed')
        print(json.dumps({'observation_seconds': round(time.monotonic() - start),
                          'active_workers_verified': len(before[1]), 'panel_closed': True}))
    finally:
        if opened:
            subprocess.run(['/usr/bin/open', '-a', '/Applications/Сервисы ArtemLab.app'], check=True)


if __name__ == '__main__':
    main()
