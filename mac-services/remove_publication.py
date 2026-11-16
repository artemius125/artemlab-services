"""Remove one signed, known registration. Receives token only through a private pipe."""
import asyncio
from pathlib import Path
import os
import plistlib
import ssl
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import legacy_client as core

async def remove(request):
    if os.geteuid()==0 or request.get('parent')!=os.getppid():raise core.SecurityError('invalid caller')
    cfg=request['config'];guid=request['guid']
    core.validate_config(cfg,True)
    if not isinstance(guid,str)or not core.GUID.fullmatch(guid):raise core.SecurityError('invalid registration')
    context=ssl.create_default_context();context.minimum_version=ssl.TLSVersion.TLSv1_2
    async with core.NoRedirectConnect('wss://'+core.SERVER+'/endpoint/v3',ssl=context,proxy=None,compression=None,max_size=core.MAX_MESSAGE,max_queue=4,close_timeout=3,open_timeout=15,ping_interval=None)as ws:
        async def send(kind,data=b''):await asyncio.wait_for(ws.send(core.field(kind,data)),core.IO_TIMEOUT)
        async def receive():
            while True:
                raw=core.decode(await asyncio.wait_for(ws.recv(),15))
                if len(raw)!=1:raise core.SecurityError('ambiguous response')
                kind,payload=next(iter(raw.items()))
                msg=core.decode(payload,repeated=(1,)if kind==20 else())
                if kind==8:await send(8);continue
                return kind,msg
        await send(1,b''.join(core.field(k,v)for k,v in {1:cfg['agent_id'],2:cfg['token'],3:'snow-leopard-connector',4:'3.2.2',6:'darwin',7:cfg['agent_id'],8:core.SERVER,12:0}.items()))
        kind,_=await receive()
        if kind!=2:raise core.SecurityError('authentication rejected')
        # The complete account list has no pagination in endpoint/v3. A lost
        # remove ACK is recoverable without guessing from server error text.
        await send(19)
        kind,msg=await receive()
        if kind!=20 or set(msg)-{1}:raise core.SecurityError('registration list unconfirmed')
        registered=set()
        for raw_endpoint in msg.get(1,[]):
            endpoint=core.decode(raw_endpoint)
            identity=core.string(endpoint,2)
            if not core.GUID.fullmatch(identity)or identity in registered:raise core.SecurityError('invalid registration list')
            registered.add(identity)
        if guid not in registered:return dict(ok=True,already_absent=True,message='CloudPub подтвердил отсутствие адреса.')
        await send(14,core.field(1,guid))
        kind,msg=await receive()
        if kind!=25 or core.string(msg,1)!=guid:raise core.SecurityError('removal unconfirmed')
    return dict(ok=True,already_absent=False,message='CloudPub подтвердил удаление адреса.')

if __name__=='__main__':
    try:
        raw=sys.stdin.buffer.read(16385)
        if len(raw)>16384:raise ValueError('oversized request')
        result=asyncio.run(asyncio.wait_for(remove(plistlib.loads(raw)),30))
    except Exception:result=dict(ok=False,message='Удаление адреса в CloudPub не подтверждено. Настройки сохранены — повторите действие после проверки сети.')
    sys.stdout.buffer.write(plistlib.dumps(result,fmt=plistlib.FMT_BINARY))
