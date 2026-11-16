"""Bounded adversarial checks using synthetic messages and loopback servers only."""
import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import ssl
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import legacy_client as c
from websockets.exceptions import ProtocolError
from websockets.protocol import Protocol, CLIENT
from websockets.frames import Frame, Opcode
OP_BINARY, OP_CONT = Opcode.BINARY, Opcode.CONT

TOKEN = 'FAKE-TEST-TOKEN-NEVER-A-REAL-CREDENTIAL'


def config():
    return {'token': TOKEN, 'agent_id': str(uuid.uuid4()), 'exposure': 'public'}


def private_config():
    cfg = config()
    cfg.update(exposure='private', auth={'mode': 'form', 'users': ['owner@example.invalid']})
    return cfg


def endpoint(port=18096, host='127.0.0.1', guid='proof-guid', auth=0, acl=()):
    local = c.field(2, host) + c.field(3, port) + c.field(7, auth)
    local += b''.join(c.field(8, a) for a in acl)
    return c.field(2, guid) + c.field(3, 1) + c.field(4, 'test.cloudpub.ru') + c.field(5, 443) + c.field(6, local)


class Policy(unittest.TestCase):
    def test_public_requires_two_independent_opt_ins(self):
        with self.assertRaises(c.SecurityError): c.Connector(config(), 18096)
        cfg = config();cfg['exposure'] = 'private'
        with self.assertRaises(c.SecurityError): c.Connector(cfg, 18096, public=True)
        self.assertEqual(c.Connector(config(), 18096, public=True).auth_mode, 0)

    def test_private_requires_explicit_auth_and_nonempty_acl(self):
        cfg = config();cfg['exposure'] = 'private'
        for auth in [{}, {'mode': 'none'}, {'mode': 'form', 'users': []}]:
            cfg['auth'] = auth
            with self.assertRaises(c.SecurityError): c.Connector(cfg, 18096)
        self.assertEqual(c.Connector(private_config(), 18096).auth_mode, 2)

    def test_redirect_authorities_never_receive_token(self):
        for server in ['tenant.cloudpub.ru:443','evil.example:443','cloudpub.ru:444',
                       'cloudpub.ru:443@evil.example','cloudpub.ru:443/path','CLOUDPUB.RU:443']:
            cfg = config();cfg['server'] = server
            with self.assertRaises(c.SecurityError): c.Connector(cfg, 18096, True)

    def test_root_refused_before_network(self):
        import argparse
        args=argparse.Namespace(config='/nonexistent', port=18096, public=True, probe=True, seconds=1)
        with patch.object(c.os, 'geteuid', return_value=0):
            with self.assertRaises(c.SecurityError): asyncio.run(c.main(args))

    def test_config_permissions_symlink_hardlink_fifo(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config';p.write_text(json.dumps(config()));p.chmod(0o600)
            self.assertEqual(c.load_config(p)['token'], TOKEN)
            p.chmod(0o644)
            with self.assertRaises(c.SecurityError): c.load_config(p)
            p.chmod(0o600);link=Path(tmp)/'sym';link.symlink_to(p)
            with self.assertRaises(OSError): c.load_config(link)
            hard=Path(tmp)/'hard';os.link(p,hard)
            with self.assertRaises(c.SecurityError): c.load_config(p)
            fifo=Path(tmp)/'fifo';os.mkfifo(fifo,0o600)
            with self.assertRaises(c.SecurityError): c.load_config(fifo)

    def test_duplicate_keys_and_large_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config';p.write_text('{"exposure":"private","exposure":"public"}');p.chmod(0o600)
            with self.assertRaises(c.SecurityError): c.load_config(p)
            p.write_bytes(b'x'*16385)
            with self.assertRaises(c.SecurityError): c.load_config(p)

    def test_protobuf_ambiguities_and_overflows(self):
        cases=[b'\x00',b'\x08'+b'\xff'*9+b'\x02',b'\x0a\xff',b'\x0a\x04a',
               c.field(1,b'a')+c.field(1,b'b'), b'\x0b', c.field(2**29-1,b'')*65]
        for raw in cases:
            with self.assertRaises(c.SecurityError): c.decode(raw)
        with self.assertRaises(c.SecurityError): c.message(c.field(1,b'')+c.field(2,b''))
        with self.assertRaises(c.SecurityError): c.string({1:123},1)
        with self.assertRaises(c.SecurityError): c.integer({1:b'22'},1)

    def test_bounded_deterministic_fuzz(self):
        rng=random.Random(412563)
        for _ in range(5000):
            raw=rng.randbytes(rng.randrange(0,2048))
            try: c.decode(raw)
            except c.SecurityError: pass

    def test_fragment_amplification_fixed_by_dependency(self):
        # An unfinished fragmented message followed by empty continuations.
        # Exercise a bounded number; never attempt to exhaust machine memory.
        from websockets.asyncio.messages import Assembler, MAX_FRAGMENTS
        from websockets.exceptions import TooManyFragments
        async def exercise():
            assembler=Assembler()
            assembler.put(Frame(OP_BINARY,b'x',fin=False))
            for _ in range(MAX_FRAGMENTS):
                assembler.put(Frame(OP_CONT,b'',fin=False))
            with self.assertRaises(TooManyFragments):
                await assembler.get()
        asyncio.run(exercise())



class AttackMessages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client=c.Connector(config(),18096,True)
        self.sent=[]
        async def send(kind,payload=b''): self.sent.append((kind,payload))
        self.client.send=send
        self.client.guid='proof-guid'

    async def asyncTearDown(self):
        for cid in list(self.client.channels): await self.client.close_channel(cid)

    async def test_ssrf_and_cross_publication_denied_before_socket(self):
        for ep in [endpoint(host='192.168.0.17'),endpoint(host='169.254.169.254'),
                   endpoint(host='127.0.0.1',port=22), endpoint(guid='another-guid')]:
            with patch.object(c.asyncio,'open_connection') as connect:
                await self.client.handle(29,{1:ep,2:1})
                connect.assert_not_called()
                self.assertFalse(self.client.channels)
                self.assertEqual(self.sent[-1][0],28)

    async def test_private_ack_auth_downgrade_rejected(self):
        client=c.Connector(private_config(),18096);client.send=self.client.send
        with self.assertRaises(c.SecurityError): await client.handle(4,c.decode(endpoint()))
        self.assertIsNone(client.guid)
        self.assertEqual(client.cleanup_guid, "proof-guid")

    async def test_data_chunks_queues_and_channel_count_bounded(self):
        async def parked(*_): await asyncio.Event().wait()
        self.client.forward=parked
        for cid in range(1,c.MAX_CHANNELS+2):
            await self.client.handle(29,{1:endpoint(),2:cid})
        self.assertEqual(len(self.client.channels),c.MAX_CHANNELS)
        self.assertEqual(self.sent[-1][0],28)
        with self.assertRaises(c.SecurityError):
            await self.client.handle(26,{1:1,2:b'x'*(c.MAX_DATA+1)})
        for _ in range(c.QUEUE_DEPTH):await self.client.handle(26,{1:1,2:b'x'*c.MAX_DATA})
        await self.client.handle(26,{1:1,2:b'x'*c.MAX_DATA})
        self.assertNotIn(1,self.client.channels)
        self.assertEqual(self.sent[-1][0],28)

    async def test_duplicate_channel_id_and_ack_credit_forgery(self):
        async def parked(*_): await asyncio.Event().wait()
        self.client.forward=parked
        await self.client.handle(29,{1:endpoint(),2:1})
        with self.assertRaises(c.SecurityError):await self.client.handle(29,{1:endpoint(),2:1})
        with self.assertRaises(c.SecurityError):await self.client.handle(31,{1:1,2:1})
        with self.assertRaises(c.SecurityError):await self.client.handle(31,{1:1,2:2**32})

    async def test_unknown_messages_cannot_execute_commands(self):
        for kind in (9,13,16,30,255):
            with self.assertRaises(c.SecurityError):await self.client.handle(kind,{1:b'/bin/sh'})

    async def test_injected_server_secret_not_reflected(self):
        with self.assertRaises(c.SecurityError) as ctx:
            await self.client.handle(11,{2:TOKEN.encode()})
        self.assertNotIn(TOKEN,str(ctx.exception))

    async def test_slow_connection_cancelled_without_leaked_slot(self):
        async def stalled(*_,**__): await asyncio.Event().wait()
        with patch.object(c.asyncio,'open_connection',stalled),patch.object(c,'IO_TIMEOUT',0.02):
            await self.client.handle(29,{1:endpoint(),2:1})
            task=self.client.channels[1]['task']
            await asyncio.wait_for(task,0.5)
        self.assertFalse(self.client.channels)

    async def test_persistent_profile_stops_without_deleting_domain(self):
        self.client.persistent=True
        async def receive(*_):return (24,{1:b'proof-guid'})
        self.client.receive=receive
        await self.client.cleanup()
        self.assertTrue(self.client.removed)
        self.assertEqual(self.sent[-1][0],5)

    async def test_cleanup_requires_matching_ack(self):
        replies=iter([(25,{1:b'wrong-guid'}),(25,{1:b'proof-guid'})])
        async def receive(*_):return next(replies)
        self.client.receive=receive
        await self.client.cleanup()
        self.assertTrue(self.client.removed)
        self.assertEqual(self.sent[-1][0],14)


class WireTransport(unittest.IsolatedAsyncioTestCase):
    async def test_actual_http_redirect_does_not_contact_destination(self):
        visits=[]
        async def destination(reader,writer):
            visits.append(True);writer.close()
        target=await asyncio.start_server(destination,'127.0.0.1',0)
        port=target.sockets[0].getsockname()[1]
        async def redirect(reader,writer):
            await reader.readuntil(b'\r\n\r\n')
            writer.write(f'HTTP/1.1 302 Found\r\nLocation: ws://127.0.0.1:{port}/\r\nContent-Length: 0\r\n\r\n'.encode())
            await writer.drain();writer.close()
        source=await asyncio.start_server(redirect,'127.0.0.1',0)
        try:
            sourceport=source.sockets[0].getsockname()[1]
            with self.assertRaises(c.SecurityError):
                async with c.NoRedirectConnect(f'ws://127.0.0.1:{sourceport}/',proxy=None):pass
            self.assertEqual(visits,[])
        finally:
            source.close();target.close();await source.wait_closed();await target.wait_closed()

    async def test_untrusted_tls_certificate_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert,key=str(Path(tmp)/'cert.pem'),str(Path(tmp)/'key.pem')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-subj','/CN=localhost','-keyout',key,'-out',cert],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
            async def accept(reader,writer):writer.close()
            server=await asyncio.start_server(accept,'127.0.0.1',0,ssl=ctx)
            try:
                port=server.sockets[0].getsockname()[1]
                with self.assertRaises(ssl.SSLCertVerificationError):
                    async with c.NoRedirectConnect(f'wss://localhost:{port}/',ssl=ssl.create_default_context(),proxy=None):pass
            finally:
                server.close();await server.wait_closed()



class GenericLocalTLSTests(unittest.TestCase):
    def test_user_selected_ca_keeps_hostname_and_certificate_validation(self):
        import legacy_client as core
        cfg=dict(token='SYNTHETIC-TEST-TOKEN',agent_id='12345678-1234-4234-8234-123456789abc',exposure='public',origin_tls=True,origin_ca=str(Path(__file__).resolve().parents[1]/'native/repovault-cert.pem'))
        connector=core.Connector(cfg,9011,True)
        self.assertTrue(connector.origin_context.check_hostname)
        self.assertEqual(connector.origin_context.verify_mode,ssl.CERT_REQUIRED)
        self.assertGreaterEqual(connector.origin_context.minimum_version,ssl.TLSVersion.TLSv1_2)
    def test_local_tls_cannot_use_relative_ca_or_disable_validation(self):
        import legacy_client as core
        cfg=dict(token='SYNTHETIC-TEST-TOKEN',agent_id='12345678-1234-4234-8234-123456789abc',exposure='public',origin_tls=True,origin_ca='relative.pem')
        with self.assertRaises(core.SecurityError):core.Connector(cfg,9011,True)

class PublicationFailureClassification(unittest.IsolatedAsyncioTestCase):
    async def test_acl_failure_has_fixed_code_and_does_not_echo_remote_secret(self):
        client=c.Connector(config(),18096,True)
        secret='SYNTHETIC-DO-NOT-ECHO'
        with self.assertRaises(c.PublicationError)as failure:
            await client.handle(11,{1:4,2:('failed ACL user '+secret).encode()})
        self.assertEqual(failure.exception.code,'POLICY_ACL')
        self.assertNotIn(secret,str(failure.exception))

if __name__ == '__main__':unittest.main(verbosity=2)
