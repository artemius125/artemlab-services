import asyncio,copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'native'))
import legacy_client as c
import migrated_apps as m
def migration_fixture():
 routes = {}
 for i, port in enumerate((8787, 8788), 1):
  guid = '12345678-1234-4234-8234-123456789ab' + str(i)
  address = 'test-origin-' + str(i) + '.invalid'
  client = c.field(1, 1) + c.field(2, address) + c.field(3, 8443)
  routes[guid] = {'local_port': port, 'host': 'route' + str(i) + '.example.invalid',
                  'old_address': address, 'client_hex': client.hex()}
 return {'agent_id': 'test-agent', 'hwid': 'test-device', 'routes': routes}

IDENTITY = migration_fixture()
CFG={'token':'SYNTHETIC_TEST_TOKEN_NOT_REAL_123456','agent_id':'12345678-1234-4234-8234-123456789abc','server':c.SERVER,'exposure':'public','_migration_identity':IDENTITY}
class MigrationPolicy(unittest.TestCase):
 def route(self):
  guid,route=next(iter(IDENTITY['routes'].items()))
  child=m.PinnedRoute(CFG,guid,route)
  ep={2:guid.encode(),3:1,4:route['host'].encode(),5:443,6:bytes.fromhex(route['client_hex'])}
  return child,ep
 def test_fixed_legacy_metadata_maps_only_to_loopback_application(self):
  child,ep=self.route();self.assertTrue(child.endpoint_matches(ep));self.assertIn(child.port,(8787,8788));self.assertTrue(child.persistent)
 def test_other_guid_host_port_or_target_is_denied(self):
  child,ep=self.route()
  for key,value in [(2,b'other-guid'),(4,b'evil.cloudpub.ru'),(5,80),(3,0),(6,c.field(2,'192.168.0.1')+c.field(3,80))]:
   changed=dict(ep);changed[key]=value;self.assertFalse(child.endpoint_matches(changed))
 def test_manifest_cannot_publish_arbitrary_local_ports(self):
  guid,route=next(iter(IDENTITY['routes'].items()));route=dict(route,local_port=22)
  with self.assertRaises(c.SecurityError):m.PinnedRoute(CFG,guid,route)
 def test_group_requires_fixed_authenticated_preset(self):
  for port,public in ((22,True),(8788,True),(8787,False)):
   with self.assertRaises(c.SecurityError):m.MigratedApps(CFG,port,public)
 def test_unknown_and_duplicate_channels_are_denied(self):
  # Exact endpoint identity matching guards the child's original core channel path.
  child,ep=self.route();child.guid=child.expected_guid
  other=dict(ep);other[2]=b'not-allowed'
  calls=[]
  async def send(*args):calls.append(args)
  child.send=send
  asyncio.run(child.handle(29,{1:b''.join(c.field(k,v)for k,v in other.items()),2:1}))
  self.assertEqual(calls[0][0],28);self.assertEqual(child.channels,{})

class RouteControls(unittest.IsolatedAsyncioTestCase):
 async def test_stop_one_route_preserves_other_and_survives_reconnect(self):
  cfg=dict(CFG);group=m.MigratedApps(cfg,8787,True);guids=list(group.routes);sent=[]
  class WS:
   async def send(self,raw):sent.append(c.message(raw))
  group.ws=WS();group.ready=True
  await group.set_route(guids[0],False)
  self.assertIn(guids[1],group.enabled);self.assertNotIn(guids[0],group.enabled)
  self.assertEqual(sent[-1][0],5);self.assertEqual(c.string(sent[-1][1],1),guids[0])
  rebuilt=m.MigratedApps(cfg,8787,True);self.assertNotIn(guids[0],rebuilt.enabled);self.assertIn(guids[1],rebuilt.enabled)
  await group.set_route(guids[0],True);self.assertEqual(sent[-1][0],33)
 async def test_unknown_route_cannot_control_another_service(self):
  group=m.MigratedApps(dict(CFG),8787,True)
  with self.assertRaises(c.SecurityError):await group.set_route('not-a-route',False)
