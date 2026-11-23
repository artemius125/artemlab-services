"""Private live counters for the tunnel worker."""
import asyncio
import contextlib
import os
from pathlib import Path
import plistlib
import stat
import struct

FIELDS = ('connections', 'bytes_in', 'bytes_out')


def routes(connector):
    return dict(connector.routes) if hasattr(connector, 'routes') else {'default': connector}


def snapshot(connector):
    return {
        key: dict(child.metrics, active=len(child.channels), local_port=child.port,
                  connected=child.guid is not None)
        for key, child in routes(connector).items()
    }


@contextlib.asynccontextmanager
async def serve(report):
    base = Path.home() / 'Library/Application Support/CloudPub Desk'
    path = base / f'W{os.getpid()}.sock'
    server = None

    async def status(reader, writer):
        try:
            data = plistlib.dumps(report(), fmt=plistlib.FMT_BINARY)
            writer.write(struct.pack('!I', len(data)) + data)
            await asyncio.wait_for(writer.drain(), .3)
        except (OSError, TimeoutError, ValueError, AttributeError):
            pass
        finally:
            writer.close()

    try:
        info = base.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Unsafe statistics directory')
        if path.exists():
            info = path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError('Unsafe statistics socket')
            path.unlink()
        server = await asyncio.start_unix_server(status, path, backlog=4)
        path.chmod(0o600)
    except (OSError, ValueError):
        print('STATISTICS_UNAVAILABLE', flush=True)
    try:
        yield
    finally:
        if server is not None:
            server.close()
            await server.wait_closed()
            path.unlink(missing_ok=True)
