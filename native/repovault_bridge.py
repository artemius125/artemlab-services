"""Bounded single-request HTTPS adapter for this Mac's existing RepoVault.
No application imports, DB reads, password storage or service restarts.
"""
import asyncio
import hashlib
import re
import ssl
from pathlib import Path
from urllib.parse import urlsplit
import h11

CERT_PIN='d95bfa6e1f03e3f70e90282a0e65297b808422ed127da91dc31585977385f02c'
MAX_BODY=16384
MAX_RESPONSE=8*1024*1024
HOP={b'connection',b'keep-alive',b'proxy-authenticate',b'proxy-authorization',b'te',b'trailer',b'transfer-encoding',b'upgrade'}

class Rejected(ValueError):
    def __init__(self,status):self.status=status


def request_headers(event,public_host):
    if not public_host or not re.fullmatch(r'[a-z0-9-]+\.cloudpub\.ru',public_host):raise Rejected(503)
    pairs=list(event.headers)
    if len(pairs)>64:raise Rejected(431)
    headers={k.lower():v for k,v in pairs}
    if headers.get(b'host')!=public_host.encode():raise Rejected(403)
    if event.method not in (b'GET',b'HEAD',b'POST'):raise Rejected(405)
    target=event.target
    if not target.startswith(b'/') or target.startswith(b'//') or b'\\' in target or len(target)>4096:raise Rejected(400)
    if b'transfer-encoding' in headers or b'expect' in headers:raise Rejected(400)
    if event.method==b'POST' and headers.get(b'origin')!=('https://'+public_host).encode():raise Rejected(403)
    if b'origin' in headers and headers[b'origin']!=('https://'+public_host).encode():raise Rejected(403)
    declared=int(headers.get(b'content-length',b'0'))
    if declared>MAX_BODY or (event.method!=b'POST' and declared):raise Rejected(413)
    connection={x.strip().lower()for x in headers.get(b'connection',b'').split(b',')}
    stripped=HOP|connection|{b'host',b'content-length',b'origin',b'authorization',b'accept-encoding'}
    result=[(k,v)for k,v in pairs if k not in stripped and k!=b'forwarded' and not k.startswith(b'x-forwarded-')]
    result.append((b'host',b'localhost:8443'))
    if b'origin'in headers:result.append((b'origin',b'https://localhost:8443'))
    return result


def response_headers(headers,public_host):
    pairs=list(headers);d={k.lower():v for k,v in pairs};connection={x.strip().lower()for x in d.get(b'connection',b'').split(b',')}
    result=[]
    for k,v in pairs:
        if k in HOP|connection|{b'strict-transport-security',b'cache-control',b'server'}:continue
        if k==b'location':
            value=v.decode('ascii');u=urlsplit(value)
            if u.scheme or u.netloc:
                if u.scheme!='https' or u.netloc!='localhost:8443':raise Rejected(502)
                v=('https://'+public_host+value[len('https://localhost:8443'):]).encode()
            elif not value.startswith('/') or value.startswith('//'):raise Rejected(502)
        result.append((k,v))
    result.extend([(b'connection',b'close'),(b'cache-control',b'no-store'),(b'strict-transport-security',b'max-age=86400')])
    return result


class RepoVaultBridge:
    def __init__(self,cert_path,listen_port=0):
        pem=Path(cert_path).read_text()
        if hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()!=CERT_PIN:
            raise ValueError('RepoVault certificate pin mismatch')
        self.context=ssl.create_default_context(cadata=pem)
        self.context.minimum_version=ssl.TLSVersion.TLSv1_2
        self.listen_port=listen_port
        self.public_host=None
        self.server=None
        self.active=set()

    async def start(self):
        self.server=await asyncio.start_server(self.accept,'127.0.0.1',self.listen_port,limit=16384)
        return self.server.sockets[0].getsockname()[1]

    async def close(self):
        if self.server:
            self.server.close();await self.server.wait_closed()
        for task in list(self.active):task.cancel()
        await asyncio.gather(*list(self.active),return_exceptions=True)

    async def event(self,conn,reader):
        while True:
            event=conn.next_event()
            if event is not h11.NEED_DATA:return event
            raw=await asyncio.wait_for(reader.read(16384),15)
            conn.receive_data(raw)
            if not raw:
                event=conn.next_event()
                if event is h11.NEED_DATA:raise Rejected(400)
                return event

    async def accept(self,reader,writer):
        if len(self.active)>=8:
            writer.close();return
        task=asyncio.current_task();self.active.add(task)
        downstream=h11.Connection(h11.SERVER,max_incomplete_event_size=16384)
        upstream_writer=None;response_started=False
        try:
            async with asyncio.timeout(45):
                request=await self.event(downstream,reader)
                if not isinstance(request,h11.Request):raise Rejected(400)
                headers=request_headers(request,self.public_host)
                body=bytearray()
                while True:
                    event=await self.event(downstream,reader)
                    if isinstance(event,h11.EndOfMessage):break
                    if not isinstance(event,h11.Data):raise Rejected(400)
                    body.extend(event.data)
                    if len(body)>MAX_BODY:raise Rejected(413)
                if downstream.trailing_data[0]:raise Rejected(400)
                upstream_reader,upstream_writer=await asyncio.wait_for(asyncio.open_connection('127.0.0.1',8443,ssl=self.context,server_hostname='localhost',limit=16384),15)
                upstream=h11.Connection(h11.CLIENT,max_incomplete_event_size=16384)
                headers.extend([(b'content-length',str(len(body)).encode()),(b'connection',b'close')])
                upstream_writer.write(upstream.send(h11.Request(method=request.method,target=request.target,headers=headers)))
                if body:upstream_writer.write(upstream.send(h11.Data(data=bytes(body))))
                upstream_writer.write(upstream.send(h11.EndOfMessage()));await asyncio.wait_for(upstream_writer.drain(),15)
                total=0
                while True:
                    event=await self.event(upstream,upstream_reader)
                    if isinstance(event,h11.InformationalResponse):continue
                    if isinstance(event,h11.Response):
                        writer.write(downstream.send(h11.Response(status_code=event.status_code,headers=response_headers(event.headers,self.public_host))))
                        response_started=True
                    elif isinstance(event,h11.Data):
                        total+=len(event.data)
                        if total>MAX_RESPONSE:raise Rejected(502)
                        writer.write(downstream.send(h11.Data(data=event.data)))
                    elif isinstance(event,h11.EndOfMessage):
                        writer.write(downstream.send(h11.EndOfMessage()));await writer.drain();break
                    else:raise Rejected(502)
                    await asyncio.wait_for(writer.drain(),15)
        except asyncio.CancelledError:raise
        except Exception as exc:
            if not response_started:
                status=exc.status if isinstance(exc,Rejected)else 502
                body=b'Request denied or upstream unavailable.\n'
                try:
                    writer.write(f'HTTP/1.1 {status} Error\r\nConnection: close\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n\r\n'.encode()+body)
                    await asyncio.wait_for(writer.drain(),3)
                except Exception:pass
        finally:
            if upstream_writer:upstream_writer.close()
            writer.close();self.active.discard(task)
