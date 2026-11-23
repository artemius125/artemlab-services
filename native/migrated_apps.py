"""Resume exactly two existing CloudPub registrations; all origins stay on loopback.
The old HTTPS target in the registration is metadata, never a network destination.
No application source, credentials, or API contract is modified here.
"""
import asyncio
import json
import os
import stat
import ssl
from pathlib import Path
import legacy_client as core

def load_identity():
    path = Path.home()/'Library/Application Support/CloudPub Desk/LegacyRoutes.json'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('unsafe permissions')
            raw = stream.read(16385)
        if len(raw) > 16384:
            raise ValueError('identity too large')
        identity = json.loads(raw)
        if not isinstance(identity, dict) or not isinstance(identity.get('routes'), dict):
            raise ValueError('invalid identity')
        return identity
    except (OSError, ValueError):
        raise core.SecurityError('legacy registration is not configured') from None

class PinnedRoute(core.Connector):
    def __init__(self, cfg, guid, route):
        super().__init__(cfg, route['local_port'], True)
        self.route = route
        self.expected_guid = guid
        self.expected_client = core.decode(bytes.fromhex(route['client_hex']), repeated=(8,11,12))
        if (core.integer(self.expected_client,1) != 1
                or core.string(self.expected_client,2) != route['old_address']
                or core.integer(self.expected_client,3) != 8443
                or core.integer(self.expected_client,7) != 0
                or self.expected_client.get(8) or core.string(self.expected_client,9)
                or core.string(self.expected_client,10)
                or route['local_port'] not in (8787,8788)):
            raise core.SecurityError('unsafe migration manifest')
        self.persistent = True

    def endpoint_matches(self, ep):
        return (core.string(ep,2) == self.expected_guid
                and core.string(ep,4) == self.route['host']
                and core.integer(ep,3) == 1 and core.integer(ep,5) == 443
                and core.decode(ep.get(6,b''),repeated=(8,11,12)) == self.expected_client)

class MigratedApps:
    def __init__(self,cfg,port,public=False):
        core.validate_config(cfg,public)
        if not public or port != 8787:
            raise core.SecurityError('fixed authenticated applications preset required')
        self.cfg=cfg
        self.identity = cfg.get('_migration_identity') or load_identity()
        self.routes={guid:PinnedRoute(cfg,guid,route) for guid,route in self.identity['routes'].items()}
        disabled=cfg.get('disabled_routes',[])
        if not isinstance(disabled,list)or any(g not in self.routes for g in disabled):raise core.SecurityError('invalid disabled route')
        self.enabled=set(self.routes)-set(disabled)
        self.ready=False
        self.ws=None

    async def set_route(self,guid,enabled):
        if guid not in self.routes:raise core.SecurityError('unknown route')
        was=guid in self.enabled
        if enabled:self.enabled.add(guid)
        else:self.enabled.discard(guid)
        self.cfg['disabled_routes']=[key for key in self.routes if key not in self.enabled]
        if self.ready and self.ws is not None and was!=enabled:
            await asyncio.wait_for(self.ws.send(core.field(33 if enabled else 5,core.field(1,guid))),core.IO_TIMEOUT)
    async def session(self,probe=False):
        context=ssl.create_default_context();context.minimum_version=ssl.TLSVersion.TLSv1_2
        async with core.NoRedirectConnect('wss://'+core.SERVER+'/endpoint/v3',ssl=context,
                proxy=None,compression=None,max_size=core.MAX_MESSAGE,max_queue=4,
                write_limit=core.MAX_DATA,close_timeout=3,open_timeout=20,ping_interval=None) as ws:
            self.ws=ws
            for child in self.routes.values():child.ws=ws
            async def send(k,b=b''):await asyncio.wait_for(ws.send(core.field(k,b)),core.IO_TIMEOUT)
            async def receive():return core.message(await asyncio.wait_for(ws.recv(),65))
            try:
                await send(1,b''.join(core.field(k,v)for k,v in {
                    1:self.identity['agent_id'],2:self.cfg['token'],3:'mac-mini-personal-apps',
                    4:'3.2.2',6:'darwin',7:self.identity['hwid'],8:core.SERVER,12:0}.items()))
                kind,_=await receive()
                if kind!=2:raise core.SecurityError('migration authentication failed')
                print('AUTHENTICATED',core.SERVER,flush=True)
                if probe:return
                self.ready=True
                for guid in list(self.enabled):await send(33,core.field(1,guid))
                while True:
                    kind,msg=await receive()
                    if kind==8:await send(8);continue
                    if kind==4:
                        child=self.routes.get(core.string(msg,2))
                        if child is None or not child.endpoint_matches(msg) or core.string(msg,9):
                            raise core.SecurityError('unexpected migrated endpoint')
                        if child.expected_guid not in self.enabled:
                            await send(5,core.field(1,child.expected_guid));continue
                        child.guid=child.cleanup_guid=child.expected_guid
                        child.metrics_changed()
                        await send(34,core.field(1,'online')+core.field(2,child.guid))
                        print('PUBLISHED','https://'+child.route['host'],flush=True)
                    elif kind==29:
                        ep=core.decode(msg.get(1,b''));child=self.routes.get(core.string(ep,2))
                        if child is None or not child.endpoint_matches(ep):
                            raise core.SecurityError('unexpected migrated target')
                        cid=core.integer(msg,2)
                        if not child.guid or child.expected_guid not in self.enabled:
                            await send(28,core.field(1,cid));continue
                        if any(cid in x.channels for x in self.routes.values()):
                            raise core.SecurityError('duplicate channel')
                        if sum(len(x.channels)for x in self.routes.values())>=core.MAX_CHANNELS:
                            await send(28,core.field(1,cid));continue
                        await child.handle(kind,msg)
                    elif kind==24:
                        child=self.routes.get(core.string(msg,1))
                        if child is None:raise core.SecurityError('unexpected stop acknowledgement')
                        for cid in list(child.channels):await child.close_channel(cid)
                        child.guid=child.cleanup_guid=None
                        child.metrics_changed()
                    elif kind in (26,28,31):
                        cid=core.integer(msg,1)
                        child=next((x for x in self.routes.values()if cid in x.channels),None)
                        if child:await child.handle(kind,msg)
                    elif kind not in (12,18,34,35):
                        raise core.SecurityError('unsupported migrated protocol message')
            finally:
                self.ready=False
                for child in self.routes.values():await child.cleanup()
