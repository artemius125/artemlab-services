import io,plistlib,socket,struct,sys,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mac-services'))
import metrics_service as service
class MetricsProtocol(unittest.TestCase):
 def test_rejects_mutation_before_reading_metadata(self):
  m=Mock()
  for action in ('backup-now','restore','stop','sample','serve','../../file'):
   with self.assertRaises(ValueError):service.dispatch({'action':action},m)
  with self.assertRaises(ValueError):
   service.dispatch({'action':'backups','params':{'save_policy':True}},m)
  m.data.metadata.assert_not_called()
 def test_private_protocol_handles_fragmented_frames_and_returns_snapshot(self):
  left,right=socket.socketpair();m=SimpleNamespace(_LAST_STATUS={},read_state=lambda **kwargs:{'ok':True,'services':[]})
  thread=threading.Thread(target=service.handle,args=(left,m));thread.start()
  with right:
   raw=plistlib.dumps({'action':'status'});frame=struct.pack('!I',len(raw))+raw
   for offset in range(0,len(frame),7):right.sendall(frame[offset:offset+7])
   result=service.receive(right)
  thread.join(2);self.assertFalse(thread.is_alive());self.assertEqual(result,{'ok':True,'services':[]})
 def test_oversized_frame_does_not_read_body(self):
  connection=Mock();connection.recv.return_value=struct.pack('!I',service.REQUEST_LIMIT+1)
  with self.assertRaises(ValueError):service.receive(connection)
  connection.recv.assert_called_once_with(4)
 def test_truncated_frame_is_rejected(self):
  left,right=socket.socketpair()
  with left,right:
   right.sendall(b'\0\0');right.shutdown(socket.SHUT_WR)
   with self.assertRaises(ValueError):service.receive(left)
