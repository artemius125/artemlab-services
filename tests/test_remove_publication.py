import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location('remove_publication',Path(__file__).resolve().parents[1]/'mac-services/remove_publication.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class RemovalTests(unittest.IsolatedAsyncioTestCase):
 def request(self):
  return dict(parent=os.getppid(),guid='12345678-1234-4234-8234-123456789abc',config=dict(token='SYNTHETIC-ONLY-NOT-A-REAL-TOKEN',agent_id='22345678-1234-4234-8234-123456789abc',exposure='public'))
 async def test_only_requested_guid_is_removed_after_authentication(self):
  request=self.request();sent=[]
  class Socket:
   def __init__(self,*args,**kwargs):self.replies=[m.core.field(2,b''),m.core.field(20,m.core.field(1,m.core.field(2,request['guid']))),m.core.field(25,m.core.field(1,request['guid']))]
   async def __aenter__(self):return self
   async def __aexit__(self,*args):pass
   async def send(self,data):sent.append(m.core.message(data))
   async def recv(self):return self.replies.pop(0)
  with patch.object(m.core,'NoRedirectConnect',Socket):result=await m.remove(request)
  self.assertTrue(result['ok']);self.assertEqual([kind for kind,_ in sent],[1,19,14]);self.assertEqual(m.core.string(sent[-1][1],1),request['guid'])
 async def test_wrong_ack_is_not_treated_as_success(self):
  class Socket:
   def __init__(self,*args,**kwargs):self.replies=[m.core.field(2,b''),m.core.field(20,m.core.field(1,m.core.field(2,'12345678-1234-4234-8234-123456789abc'))),m.core.field(25,m.core.field(1,'another-publication'))]
   async def __aenter__(self):return self
   async def __aexit__(self,*args):pass
   async def send(self,data):pass
   async def recv(self):return self.replies.pop(0)
  with patch.object(m.core,'NoRedirectConnect',Socket),self.assertRaises(m.core.SecurityError):await m.remove(self.request())
 async def test_parent_mismatch_and_root_are_rejected_before_network(self):
  request=self.request();request['parent']+=1
  with self.assertRaises(m.core.SecurityError):await m.remove(request)
  with patch.object(m.os,'geteuid',return_value=0),self.assertRaises(m.core.SecurityError):await m.remove(self.request())

 async def test_already_absent_registration_is_success_without_any_delete(self):
  sent=[]
  class Socket:
   def __init__(self,*args,**kwargs):self.replies=[m.core.field(2,b''),m.core.field(20,m.core.field(1,m.core.field(2,'another-registration'))) ]
   async def __aenter__(self):return self
   async def __aexit__(self,*args):pass
   async def send(self,data):sent.append(m.core.message(data)[0])
   async def recv(self):return self.replies.pop(0)
  with patch.object(m.core,'NoRedirectConnect',Socket):result=await m.remove(self.request())
  self.assertTrue(result['ok']);self.assertEqual(sent,[1,19])
 async def test_server_error_does_not_prove_absence(self):
  class Socket:
   def __init__(self,*args,**kwargs):self.replies=[m.core.field(2,b''),m.core.field(11,m.core.field(2,'not found'))]
   async def __aenter__(self):return self
   async def __aexit__(self,*args):pass
   async def send(self,data):pass
   async def recv(self):return self.replies.pop(0)
  with patch.object(m.core,'NoRedirectConnect',Socket),self.assertRaises(m.core.SecurityError):await m.remove(self.request())
