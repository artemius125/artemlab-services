import asyncio,os,plistlib,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'native'))
import legacy_client as c
import traffic_stats as stats
CFG={'token':'SYNTHETIC_TEST_TOKEN_NOT_REAL_123456','agent_id':'12345678-1234-4234-8234-123456789abc','server':c.SERVER,'exposure':'public'}
class TrafficTests(unittest.IsolatedAsyncioTestCase):
 async def test_counters_measure_real_bidirectional_forwarded_bytes(self):
  request=b'GET / HTTP/1.0\r\n\r\n';response=b'HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\nOK'
  async def server(reader,writer):
   await reader.readexactly(len(request));writer.write(response);await writer.drain();writer.close();await writer.wait_closed()
  listener=await asyncio.start_server(server,'127.0.0.1',0)
  connector=c.Connector(CFG,listener.sockets[0].getsockname()[1],True)
  received=[]
  async def send(kind,data=b''):
   if kind==26:received.append(c.decode(data)[2])
  connector.send=send
  ch={'event':asyncio.Event(),'credit':c.WINDOW,'queue':asyncio.Queue(c.QUEUE_DEPTH)}
  await ch['queue'].put(request);connector.channels[1]=ch
  await asyncio.wait_for(connector.forward(1,ch),3)
  self.assertEqual(connector.metrics['bytes_in'],len(request));self.assertEqual(connector.metrics['bytes_out'],len(response));self.assertEqual(b''.join(received),response)
  listener.close();await listener.wait_closed()
 def test_snapshot_contains_only_operational_fields(self):
  connector=c.Connector(CFG,8787,True);result=stats.snapshot(connector)
  self.assertNotIn('token',repr(result));self.assertEqual(result['default']['bytes_in'],0)
 async def test_live_socket_reports_changes_without_creating_telemetry_files(self):
  import struct
  with tempfile.TemporaryDirectory()as tmp,patch.dict(os.environ,{'HOME':tmp}):
   base=Path(tmp)/'Library/Application Support/CloudPub Desk'
   base.mkdir(parents=True,mode=0o700)
   calls=[]
   def report():
    calls.append(True)
    return {'requests':len(calls)}
   async with stats.serve(report):
    path=base/f'W{os.getpid()}.sock'
    self.assertEqual(path.stat().st_mode&0o777,0o600)
    await asyncio.sleep(.05)
    self.assertEqual(calls,[])
    for count in (1,2):
     reader,writer=await asyncio.open_unix_connection(path)
     size,=struct.unpack('!I',await reader.readexactly(4))
     self.assertEqual(plistlib.loads(await reader.readexactly(size)),{'requests':count})
     writer.close()
     await writer.wait_closed()
    self.assertEqual(list(base.iterdir()),[path])
   self.assertEqual(list(base.iterdir()),[])
