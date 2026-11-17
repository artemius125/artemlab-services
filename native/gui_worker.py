"""Private pipe IPC for the Cocoa UI; never writes tokens/configuration to disk."""
import asyncio
import contextlib
import os
from pathlib import Path
import plistlib
import signal
import ssl
import sys
import time
import re
import errno
import sqlite3

sys.path.insert(0, str(Path(__file__).resolve().parent))
import legacy_client as core
import traffic_stats
from websockets.exceptions import ConnectionClosed


async def collect_statistics(report, interval=30, changed=None):
    failed = False
    while True:
        try:
            report()
        except (OSError, ValueError, KeyError, AttributeError, sqlite3.Error):
            if not failed:
                print('STATISTICS_RETRY', flush=True)
            failed = True
        else:
            if failed:
                print('STATISTICS_RESUMED', flush=True)
            failed = False
        if changed is None:
            await asyncio.sleep(interval)
        else:
            try:await asyncio.wait_for(changed.wait(),interval)
            except asyncio.TimeoutError:pass
            else:
                # Coalesce a burst of traffic into one snapshot, not one write per packet.
                await asyncio.sleep(min(1,interval))
                changed.clear()


async def run(payload, control=None):
    if os.geteuid() == 0:
        raise core.SecurityError('root forbidden')
    port, seconds, parent = payload['port'], payload['seconds'], payload['parent']
    if (type(port) is not int or not 1024 <= port <= 65535 or type(seconds) is not int
            or not 0 <= seconds <= 86400 or parent != os.getppid()):
        raise core.SecurityError('invalid GUI request')
    adapter = payload.get('adapter')
    if payload.get('application_auth', False) and not payload.get('public', False):
        raise core.SecurityError('inconsistent application login policy')
    bridge = None
    connector_type = core.Connector
    if adapter == 'personal-apps':
        if port != 8787 or not payload.get('application_auth') or not payload.get('public'):
            raise core.SecurityError('fixed personal apps preset required')
        from migrated_apps import MigratedApps
        connector_type = MigratedApps
    elif adapter is not None:
        if adapter != 'repovault' or port != 8443:
            raise core.SecurityError('RepoVault requires its private HTTPS preset')
        # Validate the authentication policy before creating any listener.
        app_auth = payload.get('application_auth', False)
        if payload.get('public', False) != app_auth:
            raise core.SecurityError('inconsistent RepoVault login policy')
        core.validate_config(payload['config'], app_auth)
        from repovault_bridge import RepoVaultBridge
        bridge = RepoVaultBridge(Path(__file__).with_name('repovault-cert.pem'),listen_port=18443)
        for attempt in range(12):
            if os.getppid()!=parent:raise core.SecurityError('parent disappeared before bridge startup')
            try:
                port=await bridge.start();break
            except OSError as error:
                if error.errno!=errno.EADDRINUSE or attempt==11:raise
                await asyncio.sleep(1)
        class RepoConnector(core.Connector):
            def __init__(self,*args):
                super().__init__(*args)
                self.persistent=True
            async def handle(self, kind, msg):
                await super().handle(kind, msg)
                if kind == 4:
                    bridge.public_host = core.string(msg, 4)
        connector_type = RepoConnector
    current=None
    changed=asyncio.Event()
    completed={}
    since=time.time()
    def report(final=False):
        rows={key:dict(value)for key,value in completed.items()}
        if current is not None:
            for key,value in traffic_stats.snapshot(current).items():
                previous=completed.get(key,{})
                rows[key]=dict(value)
                for name in traffic_stats.FIELDS:rows[key][name]=value[name]+previous.get(name,0)
        if final:
            for value in rows.values():value.update(active=0,connected=False)
        traffic_stats.save(payload['config']['agent_id'],rows,since)
    async def session_loop():
        nonlocal current
        delay=2
        while True:
            connector=connector_type(payload['config'],port,payload.get('public',False))
            current=connector
            for child in traffic_stats.routes(connector).values():child.metrics_event=changed
            changed.set()
            if payload.get('persistent',False)and isinstance(connector,core.Connector):connector.persistent=True
            try:
                await connector.session(payload.get('probe',False))
                return
            except (core.SecurityError,ssl.SSLError):
                raise
            except (ConnectionClosed,OSError,TimeoutError):
                if bridge is None and adapter != 'personal-apps'and not payload.get('persistent',False):raise
                try:finished=traffic_stats.snapshot(connector)
                except AttributeError:finished={}
                for key,value in finished.items():
                    previous=completed.setdefault(key,{})
                    for name in traffic_stats.FIELDS:previous[name]=previous.get(name,0)+value[name]
                    previous.update(active=0,connected=False,local_port=value['local_port'])
                current=None
                changed.set()
                print('RECONNECTING',flush=True)
                await asyncio.sleep(delay)
                delay=min(delay*2,30)
    task=asyncio.create_task(session_loop())
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    loop.add_signal_handler(signal.SIGINT, task.cancel)

    async def monitor():
        while not task.done():
            if os.getppid() != parent:
                task.cancel()
                return
            await asyncio.sleep(1)

    async def commands():
        while not task.done():
            line=await control.readline()
            if line in(b'STOP\n',b''):
                task.cancel();return
            match=re.fullmatch(rb'ROUTE_(START|STOP) ([a-z0-9-]{36})\n',line)
            if match and adapter=='personal-apps':
                guid=match[2].decode();enabled=match[1]==b'START'
                from migrated_apps import IDENTITY
                if guid not in IDENTITY['routes']:task.cancel();return
                if current is not None:await current.set_route(guid,enabled)
                else:
                    disabled=set(payload['config'].get('disabled_routes',[]))
                    if enabled:disabled.discard(guid)
                    else:disabled.add(guid)
                    payload['config']['disabled_routes']=list(disabled)
                with contextlib.suppress(OSError,ValueError,KeyError,AttributeError,sqlite3.Error):report()
                continue
            task.cancel();return

    stats_task=asyncio.create_task(collect_statistics(report,changed=changed))
    watcher = asyncio.create_task(monitor()) if control is None else None
    control_task = asyncio.create_task(commands()) if control is not None else None
    try:
        if seconds:
            await asyncio.wait_for(task, seconds)
        else:
            await task
    except asyncio.TimeoutError:
        print('SESSION_FINISHED', flush=True)
    except asyncio.CancelledError:
        print('STOPPED', flush=True)
    finally:
        stats_task.cancel()
        try:report(final=True)
        except (OSError,ValueError,KeyError,AttributeError,sqlite3.Error):pass
        await asyncio.gather(stats_task,return_exceptions=True)
        if watcher is not None:watcher.cancel()
        if control_task is not None:
            control_task.cancel()
        await asyncio.gather(*(([watcher] if watcher is not None else []) + ([control_task] if control_task else [])), return_exceptions=True)
        if bridge is not None:
            await bridge.close()
        loop.remove_signal_handler(signal.SIGTERM)
        loop.remove_signal_handler(signal.SIGINT)


async def main():
    reader = asyncio.StreamReader(limit=4096)
    protocol = asyncio.StreamReaderProtocol(reader)
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(lambda: protocol, sys.stdin.buffer)
    try:
        header = await asyncio.wait_for(reader.readline(), 10)
        if len(header) > 7 or not header.strip().isdigit():
            raise core.SecurityError('invalid IPC header')
        length = int(header)
        if not 1 <= length <= 32768:
            raise core.SecurityError('oversized GUI request')
        raw = await asyncio.wait_for(reader.readexactly(length), 10)
        payload = plistlib.loads(raw)
        if not isinstance(payload, dict):
            raise core.SecurityError('invalid GUI request')
        await run(payload, reader)
    finally:
        transport.close()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as exc:
        # Report local policy errors by a fixed code, never remote text or secrets.
        print('FAILED ' + (exc.code if isinstance(exc,core.PublicationError) else 'POLICY' if isinstance(exc, core.SecurityError) else type(exc).__name__), flush=True)
        sys.exit(1)
