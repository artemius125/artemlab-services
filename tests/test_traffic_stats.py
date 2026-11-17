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
 def test_private_atomic_file_and_invalid_path_rejection(self):
  with tempfile.TemporaryDirectory()as tmp,patch.dict(os.environ,{'HOME':tmp}):
   stats.save(CFG['agent_id'],{},1.0)
   p=Path(tmp)/'Library/Application Support/CloudPub Desk/Statistics'/(CFG['agent_id']+'.plist')
   self.assertEqual(p.stat().st_mode&0o777,0o600);self.assertEqual(plistlib.loads(p.read_bytes())['routes'],{})
   self.assertNotIn(CFG['token'],p.read_text())
   with self.assertRaises(ValueError):stats.save('../../escape',{},1.0)

 def test_unchanged_snapshot_is_not_rewritten_but_heartbeat_and_changes_are(self):
  with tempfile.TemporaryDirectory()as tmp,patch.dict(os.environ,{'HOME':tmp}):
   rows={'default':{'local_port':8787,'connections':0,'bytes_in':0,'bytes_out':0,'active':0}}
   with patch.object(stats.time,'time',return_value=100.):stats.save(CFG['agent_id'],rows,1.)
   p=Path(tmp)/'Library/Application Support/CloudPub Desk/Statistics'/(CFG['agent_id']+'.plist');first=p.read_bytes()
   with patch.object(stats.time,'time',return_value=102.),patch.object(stats.tempfile,'mkstemp',side_effect=AssertionError('idle rewrite')):stats.save(CFG['agent_id'],rows,1.)
   self.assertEqual(p.read_bytes(),first)
   with patch.object(stats.time,'time',return_value=131.):stats.save(CFG['agent_id'],rows,1.)
   self.assertEqual(plistlib.loads(p.read_bytes())['updated'],131.)
   rows['default']['bytes_in']=12
   with patch.object(stats.time,'time',return_value=132.):stats.save(CFG['agent_id'],rows,1.)
   self.assertEqual(plistlib.loads(p.read_bytes())['routes']['default']['bytes_in'],12)
