"""GUI IPC and lifecycle tests; all connections replaced with a local fake."""
import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
spec=importlib.util.spec_from_file_location('gui_worker',BASE/'native/gui_worker.py')
w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)

class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def payload(self):
        return {'port':18096,'seconds':1,'parent':os.getppid(),'config':{},'public':True}

    async def test_rejects_different_parent_before_connecting(self):
        p=self.payload();p['parent']+=1
        with self.assertRaises(w.core.SecurityError):await w.run(p)

    async def test_rejects_privileged_ports_and_wrong_types(self):
        for port in [22,311,0,65536,'18096',True]:
            p=self.payload();p['port']=port
            with self.assertRaises(w.core.SecurityError):await w.run(p)

    async def test_finite_session_cancels_and_cleans_up(self):
        flags=[]
        class Fake:
            def __init__(self,*args):pass
            async def session(self,*args):
                try:await asyncio.Event().wait()
                finally:flags.append('cleaned')
        with patch.object(w.core,'Connector',Fake):await w.run(self.payload())
        self.assertEqual(flags,['cleaned'])

    async def test_parent_loss_stops_continuous_session(self):
        flags=[];p=self.payload();p['seconds']=0;parent=p['parent']
        class Fake:
            def __init__(self,*args):pass
            async def session(self,*args):
                try:await asyncio.Event().wait()
                finally:flags.append('cleaned')
        with patch.object(w.core,'Connector',Fake),patch.object(w.os,'getppid',side_effect=[parent,parent+1]):
            await asyncio.wait_for(w.run(p),2)
        self.assertEqual(flags,['cleaned'])

    async def test_stop_command_and_pipe_eof_clean_up(self):
        for data in (b'STOP\n',b''):
            flags=[];p=self.payload();p['seconds']=0
            reader=asyncio.StreamReader();reader.feed_data(data);reader.feed_eof()
            class Fake:
                def __init__(self,*args):pass
                async def session(self,*args):
                    try:await asyncio.Event().wait()
                    finally:flags.append('cleaned')
            with patch.object(w.core,'Connector',Fake):
                await asyncio.wait_for(w.run(p,reader),2)
            self.assertEqual(flags,['cleaned'])

    async def test_application_auth_requires_valid_configuration_and_adapter_ports(self):
        p=self.payload();p['application_auth']=True
        with self.assertRaises(w.core.SecurityError):await w.run(p)
        p['adapter']='repovault';p['port']=8091
        with self.assertRaises(w.core.SecurityError):await w.run(p)

    async def test_generic_application_login_does_not_require_a_named_adapter(self):
        p=self.payload();p['application_auth']=True
        calls=[]
        class Fake:
            def __init__(self,cfg,port,public):calls.append((port,public))
            async def session(self,*args):pass
        with patch.object(w.core,'Connector',Fake):await w.run(p)
        self.assertEqual(calls,[(18096,True)])

    async def test_repovault_network_reconnect_and_fatal_tls(self):
        import types,ssl
        for fatal in (False,True):
            calls=[];closed=[];p=self.payload();p.update(port=8443,seconds=0,adapter='repovault',application_auth=True,config={'token':'SYNTHETIC-TEST-TOKEN','agent_id':'12345678-1234-4234-8234-123456789abc','exposure':'public'})
            class Bridge:
                def __init__(self,*a,**kw):pass
                async def start(self):return 18443
                async def close(self):closed.append(True)
            class Fake:
                def __init__(self,*a):pass
                async def session(self,*a):
                    calls.append(True)
                    if fatal:raise ssl.SSLCertVerificationError(1,'synthetic')
                    if len(calls)==1:raise OSError('synthetic')
            with patch.dict(sys.modules,{'repovault_bridge':types.SimpleNamespace(RepoVaultBridge=Bridge)}),patch.object(w.core,'Connector',Fake):
                if fatal:
                    with self.assertRaises(ssl.SSLCertVerificationError):await asyncio.wait_for(w.run(p),5)
                else:await asyncio.wait_for(w.run(p),5)
            self.assertEqual(len(calls),1 if fatal else 2)
            self.assertEqual(closed,[True])

    async def test_statistics_survives_database_lock_and_retries(self):
        import sqlite3
        attempts=[];resumed=asyncio.Event()
        def report():
            attempts.append(True)
            if len(attempts)==1:raise sqlite3.OperationalError('database is locked')
            resumed.set()
        task=asyncio.create_task(w.collect_statistics(report,interval=.001))
        try:await asyncio.wait_for(resumed.wait(),1)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        self.assertGreaterEqual(len(attempts),2)

    async def test_control_pipe_replaces_periodic_parent_poll(self):
        p=self.payload();p['seconds']=0;reader=asyncio.StreamReader();reader.feed_eof()
        class Fake:
            def __init__(self,*args):pass
            async def session(self,*args):await asyncio.Event().wait()
        with patch.object(w.core,'Connector',Fake),patch.object(w.os,'getppid',return_value=p['parent'])as parent:
            await asyncio.wait_for(w.run(p,reader),2)
        parent.assert_called_once()

    async def test_statistics_sleep_until_change_or_heartbeat(self):
        changed=asyncio.Event();reported=asyncio.Event();calls=[]
        def report():calls.append(1);reported.set()
        task=asyncio.create_task(w.collect_statistics(report,interval=.1,changed=changed))
        try:
            await reported.wait();reported.clear()
            await asyncio.sleep(.03);self.assertEqual(len(calls),1)
            await asyncio.wait_for(reported.wait(),.2)
            self.assertEqual(len(calls),2)
        finally:task.cancel();await asyncio.gather(task,return_exceptions=True)

    async def test_root_is_rejected(self):
        with patch.object(w.os,'geteuid',return_value=0):
            with self.assertRaises(w.core.SecurityError):await w.run(self.payload())

if __name__=='__main__':unittest.main(verbosity=2)
