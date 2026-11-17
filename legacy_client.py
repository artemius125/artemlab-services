#!/usr/bin/env python3
"""Experimental, bounded CloudPub v3 HTTP connector for OS X 10.6/Python 3.12.
Protocol: ermak-dev/cloudpub 8782c782763a9ee25b52a1c7dab0d4c257ad6067.
See SECURITY.md before publishing any application. This is not an OS sandbox.
"""
import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import ssl
import stat
import sys
import uuid

sys.path.insert(0, str(Path(__file__).with_name('vendor')))
from websockets.asyncio.client import connect

MAX_MESSAGE = 65536
MAX_DATA = 16384
MAX_CHANNELS = 8
QUEUE_DEPTH = 4
WINDOW = 65536
IO_TIMEOUT = 15
IDLE_TIMEOUT = 30
CHANNEL_LIFETIME = 180
SERVER = 'cloudpub.ru:443'
GUID = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')


class SecurityError(ValueError):
    pass


class NoRedirectConnect(connect):
    def process_redirect(self, exc):
        # A tenant's published *.cloudpub.ru URL isn't an authentication server.
        # Also disable the library's automatic HTTP Location redirects.
        return SecurityError('HTTP redirects are disabled')


def varint(n):
    if not isinstance(n, int) or not 0 <= n < 2**64:
        raise SecurityError('invalid unsigned integer')
    out = bytearray()
    while n > 127:
        out.append((n & 127) | 128)
        n >>= 7
    return bytes(out) + bytes([n])


def field(n, value):
    if not 1 <= n < 2**29:
        raise SecurityError('invalid field number')
    if isinstance(value, str):
        value = value.encode()
    if isinstance(value, bytes):
        return varint(n << 3 | 2) + varint(len(value)) + value
    return varint(n << 3) + varint(value)


def read_varint(data, pos):
    result = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise SecurityError('truncated integer')
        b = data[pos]
        pos += 1
        if shift == 63 and b > 1:
            raise SecurityError('integer overflow')
        result |= (b & 127) << shift
        if b < 128:
            return result, pos
    raise SecurityError('oversized integer')


def decode(data, repeated=()):
    if not isinstance(data, bytes) or len(data) > MAX_MESSAGE:
        raise SecurityError('invalid protobuf message')
    result, pos, count = {}, 0, 0
    while pos < len(data):
        count += 1
        if count > 64:
            raise SecurityError('too many protobuf fields')
        key, pos = read_varint(data, pos)
        n, wire = key >> 3, key & 7
        if not 1 <= n < 2**29:
            raise SecurityError('invalid field number')
        if wire == 0:
            value, pos = read_varint(data, pos)
        elif wire in (1, 2, 5):
            if wire == 2:
                length, pos = read_varint(data, pos)
            else:
                length = 8 if wire == 1 else 4
            if length > len(data) - pos:
                raise SecurityError('truncated field')
            value = data[pos:pos + length]
            pos += length
        else:
            raise SecurityError('unsupported wire type')
        if n in repeated:
            result.setdefault(n, []).append(value)
        else:
            if n in result:
                raise SecurityError('duplicate singular field')
            result[n] = value
    return result


def string(msg, n):
    value = msg.get(n, b'')
    if not isinstance(value, bytes):
        raise SecurityError('expected bytes')
    return value.decode('utf-8', 'strict')


def integer(msg, n, default=0, maximum=2**32-1):
    value = msg.get(n, default)
    if not isinstance(value, int) or not 0 <= value <= maximum:
        raise SecurityError('invalid integer field')
    return value


def message(raw):
    msg = decode(raw)
    if len(msg) != 1:
        raise SecurityError('expected one message variant')
    kind, payload = next(iter(msg.items()))
    if not isinstance(payload, bytes):
        raise SecurityError('expected nested message')
    return kind, decode(payload)


def load_config(path):
    # Check the opened file, not a separate stat/read pair. No symlink/FIFO/device.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise SecurityError('config must be an owned regular file with mode 600 and one link')
        raw = stream.read(16385)
        if len(raw) > 16384:
            raise SecurityError('config is too large')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SecurityError('duplicate config key')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def validate_config(cfg, public=False):
    if not isinstance(cfg, dict) or cfg.get('server', SERVER) != SERVER:
        raise SecurityError('only the exact CloudPub authentication server is allowed')
    token = cfg.get('token')
    if not isinstance(token, str) or not 16 <= len(token) <= 4096 or any(ord(c) < 33 for c in token):
        raise SecurityError('invalid token')
    try:
        uuid.UUID(cfg['agent_id'])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SecurityError('a unique UUID agent_id is required') from None
    exposure = cfg.get('exposure', 'private')
    if public:
        if exposure != 'public' or cfg.get('auth'):
            raise SecurityError('public mode requires exposure=public and no private auth policy')
        return 0, []
    if exposure != 'private':
        raise SecurityError('public publication also requires the explicit --public flag')
    auth = cfg.get('auth', {})
    if not isinstance(auth, dict) or auth.get('mode') not in ('basic', 'form'):
        raise SecurityError('private publication requires basic/form auth and an explicit user list')
    users = auth.get('users')
    if not isinstance(users, list) or not 1 <= len(users) <= 16:
        raise SecurityError('a nonempty bounded ACL is required')
    acl = []
    for email in users:
        if not isinstance(email, str) or not re.fullmatch(r'[^\s@]{1,64}@[^\s@]{1,190}', email):
            raise SecurityError('invalid ACL identity')
        acl.append(field(1, email) + field(2, 2))
    return (1 if auth['mode'] == 'basic' else 2), acl


class PublicationError(SecurityError):
    def __init__(self,code):
        self.code=code
        super().__init__('CloudPub rejected the requested publication policy')


class Connector:
    def __init__(self, cfg, port, public=False):
        self.auth_mode, self.acl = validate_config(cfg, public)
        self.cfg, self.port = cfg, port
        origin_tls=cfg.get('origin_tls',False)
        origin_ca=cfg.get('origin_ca','')
        if type(origin_tls)is not bool or not isinstance(origin_ca,str)or len(origin_ca)>4096:
            raise SecurityError('invalid local TLS configuration')
        self.origin_context=None
        if origin_tls:
            if origin_ca and not Path(origin_ca).is_absolute():raise SecurityError('absolute certificate path required')
            self.origin_context=ssl.create_default_context(cafile=origin_ca or None)
            self.origin_context.minimum_version=ssl.TLSVersion.TLSv1_2
        self.channels, self.tasks = {}, set()
        self.guid = None
        self.cleanup_guid = None
        self.removed = False
        self.persistent = False
        self.metrics = {"connections":0,"bytes_in":0,"bytes_out":0}

    def metrics_changed(self):
        event=getattr(self,'metrics_event',None)
        if event is not None:event.set()

    async def send(self, kind, payload=b''):
        await asyncio.wait_for(self.ws.send(field(kind, payload)), IO_TIMEOUT)

    async def receive(self, timeout=65):
        return message(await asyncio.wait_for(self.ws.recv(), timeout))

    async def close_channel(self, cid):
        ch = self.channels.get(cid)
        if ch:
            ch['event'].set()
            ch['task'].cancel()
            if ch.get('writer'):
                ch['writer'].close()
            # Do not release its slot until all its tasks have stopped.
            await asyncio.gather(ch['task'], return_exceptions=True)
            if self.channels.get(cid) is ch:
                self.channels.pop(cid)
                self.metrics_changed()

    async def forward(self, cid, ch):
        try:
            async with asyncio.timeout(CHANNEL_LIFETIME):
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection('127.0.0.1', self.port, limit=MAX_DATA,
                        **({'ssl':self.origin_context,'server_hostname':'localhost'}if self.origin_context is not None else {})), IO_TIMEOUT)
                ch['writer'] = writer
                writer.transport.set_write_buffer_limits(high=MAX_DATA, low=MAX_DATA//2)

                async def upload():
                    while True:
                        chunk = await asyncio.wait_for(reader.read(MAX_DATA), IDLE_TIMEOUT)
                        if not chunk:
                            return
                        while ch['credit'] < len(chunk):
                            ch['event'].clear()
                            await asyncio.wait_for(ch['event'].wait(), IO_TIMEOUT)
                        ch['credit'] -= len(chunk)
                        await self.send(26, field(1, cid) + field(2, chunk))
                        self.metrics["bytes_out"] += len(chunk)
                        self.metrics_changed()

                async def download():
                    while True:
                        chunk = await asyncio.wait_for(ch['queue'].get(), IDLE_TIMEOUT)
                        writer.write(chunk)
                        await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                        self.metrics["bytes_in"] += len(chunk)
                        self.metrics_changed()
                        await self.send(31, field(1, cid) + field(2, len(chunk)))

                tasks = [asyncio.create_task(upload()), asyncio.create_task(download())]
                try:
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print('CHANNEL_CLOSED', cid, type(exc).__name__, flush=True)
        finally:
            if ch.get('writer'):
                ch['writer'].close()
            with contextlib.suppress(Exception):
                await self.send(28, field(1, cid))
            if self.channels.get(cid) is ch:
                self.channels.pop(cid)
                self.metrics_changed()

    def endpoint_matches(self, ep):
        local = decode(ep.get(6, b''), repeated=(8, 11, 12))
        return (string(local, 2) == '127.0.0.1'
                and integer(local, 3) == self.port and integer(local, 1) == 0
                and integer(local, 7) == self.auth_mode
                and local.get(8, []) == self.acl)

    async def handle(self, kind, msg):
        if kind == 8:
            await self.send(8)
        elif kind == 4:
            guid = string(msg, 2)
            if GUID.fullmatch(guid):
                self.cleanup_guid = guid
            # Never accept a server-selected target or silently disabled auth.
            if (not GUID.fullmatch(guid) or string(msg, 9)
                    or not self.endpoint_matches(msg) or self.guid not in (None, guid)):
                raise SecurityError('publication does not match requested security policy')
            self.guid = guid
            self.metrics_changed()
            await self.send(34, field(1, 'online') + field(2, guid))
            host = string(msg, 4)
            if not re.fullmatch(r'[a-z0-9-]+\.cloudpub\.ru', host) or integer(msg, 5) != 443 or integer(msg, 3) != 1:
                raise SecurityError('publication must have a CloudPub HTTPS address')
            print('REGISTERED',guid,flush=True)
            print('PUBLISHED', 'https://' + host, flush=True)
        elif kind == 29:
            cid = integer(msg, 2)
            ep = decode(msg.get(1, b''))
            if cid == 0 or cid in self.channels:
                raise SecurityError('invalid or reused active channel id')
            if (self.guid is None or string(ep, 2) != self.guid or not self.endpoint_matches(ep)
                    or len(self.channels) >= MAX_CHANNELS):
                await self.send(28, field(1, cid) + field(2, 'endpoint or capacity denied'))
                return
            ch = {'credit': WINDOW, 'event': asyncio.Event(), 'queue': asyncio.Queue(QUEUE_DEPTH)}
            task = asyncio.create_task(self.forward(cid, ch))
            ch['task'] = task
            self.channels[cid] = ch
            self.metrics["connections"] += 1
            self.metrics_changed()
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        elif kind == 26:
            cid = integer(msg, 1)
            payload = msg.get(2, b'')
            if not isinstance(payload, bytes) or not 1 <= len(payload) <= MAX_DATA:
                raise SecurityError('invalid data chunk size')
            ch = self.channels.get(cid)
            if ch:
                try:
                    ch['queue'].put_nowait(payload)
                except asyncio.QueueFull:
                    await self.close_channel(cid)
                    await self.send(28, field(1, cid) + field(2, 'receive budget exceeded'))
        elif kind == 31:
            ch = self.channels.get(integer(msg, 1))
            consumed = integer(msg, 2, maximum=WINDOW)
            if ch:
                if consumed == 0 or ch['credit'] + consumed > WINDOW:
                    raise SecurityError('invalid flow acknowledgement')
                ch['credit'] += consumed
                ch['event'].set()
        elif kind == 28:
            await self.close_channel(integer(msg, 1))
        elif kind == 11:
            # Classify, but never expose, remote text that can reflect secrets.
            reason=string(msg,2).lower()
            if integer(msg,1)==4:
                if 'acl' in reason and ('user' in reason or 'пользовател' in reason):raise PublicationError('POLICY_ACL')
                if re.search(r'\b(limit|quota|plan|subscription)\b|лимит|тариф',reason):raise PublicationError('POLICY_LIMIT')
                raise PublicationError('POLICY_PUBLISH')
            raise SecurityError('server refused the requested operation')
        elif kind in (13, 16, 30):
            raise SecurityError('redirect, stop or execution request')
        elif kind not in (12, 18, 34, 35):
            raise SecurityError('unsupported protocol message')

    async def cleanup(self):
        for cid in list(self.channels):
            await self.close_channel(cid)
        await asyncio.gather(*list(self.tasks), return_exceptions=True)
        target = self.cleanup_guid or self.guid
        if target:
            try:
                await self.send(5 if self.persistent else 14, field(1, target))
                async with asyncio.timeout(10):
                    while True:
                        kind, reply = await self.receive(10)
                        if kind == (24 if self.persistent else 25) and string(reply, 1) == target:
                            self.removed = True
                            print('PUBLICATION_STOPPED' if self.persistent else 'REMOVAL_ACKNOWLEDGED', flush=True)
                            break
                        if kind == 8:
                            await self.send(8)
            except Exception:
                print('STOP_UNCONFIRMED' if self.persistent else 'REMOVAL_UNCONFIRMED: verify publication in CloudPub', flush=True)

    async def session(self, probe=False):
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        async with NoRedirectConnect('wss://' + SERVER + '/endpoint/v3',
                                     ssl=context, proxy=None, compression=None,
                                     max_size=MAX_MESSAGE, max_queue=4,
                                     write_limit=MAX_DATA, close_timeout=3,
                                     open_timeout=20, ping_interval=None) as self.ws:
            try:
                hello = b''.join(field(n, v) for n, v in {
                    1: self.cfg['agent_id'], 2: self.cfg['token'],
                    3: 'snow-leopard-connector', 4: '3.2.2', 6: 'darwin',
                    7: self.cfg['agent_id'], 8: SERVER, 12: 0 if self.persistent else 1,
                }.items())
                await self.send(1, hello)
                kind, ack = await self.receive(25)
                if kind != 2:
                    raise SecurityError('authentication failed or redirect refused')
                print('AUTHENTICATED', SERVER, flush=True)
                if probe:
                    return
                endpoint = (field(2, '127.0.0.1') + field(3, self.port)
                            + field(6, 'Isolated legacy HTTP connector')
                            + field(7, self.auth_mode)
                            + b''.join(field(8, acl) for acl in self.acl))
                await self.send(3, endpoint)
                while True:
                    await self.handle(*(await self.receive()))
            finally:
                await self.cleanup()


async def main(args):
    if os.geteuid() == 0:
        raise SecurityError('running as root is forbidden')
    cfg = load_config(args.config)
    connector = Connector(cfg, args.port, args.public)
    task = asyncio.create_task(connector.session(args.probe))
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await asyncio.wait_for(task, args.seconds)
    except asyncio.TimeoutError:
        print('TEST_DURATION_FINISHED', flush=True)
    except asyncio.CancelledError:
        print('STOPPED', flush=True)
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--port', type=int, default=18096)
    parser.add_argument('--seconds', type=int, default=300)
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--public', action='store_true', help='explicitly enable a public-data-only publication')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535 or not 1 <= args.seconds <= 3600:
        parser.error('port must be 1024..65535; seconds 1..3600')
    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        # No raw messages, URLs, config, token or remote reason in logs.
        print('FAILED', type(exc).__name__, file=sys.stderr)
        sys.exit(1)
