import importlib.util,sys,types,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mac-services'))
import local_journal as j
class Problem(Exception):pass
class LocalJournal(unittest.TestCase):
 def test_only_exact_journal_origin_is_localized(self):
  self.assertTrue(j.is_journal_url(j.PUBLIC+'/v1/entries?after=1'))
  for url in['https://evil.example/v1','http://serenely-prospering-planthopper.cloudpub.ru/','https://serenely-prospering-planthopper.cloudpub.ru.evil/','https://user@serenely-prospering-planthopper.cloudpub.ru/','https://serenely-prospering-planthopper.cloudpub.ru:444/']:
   self.assertFalse(j.is_journal_url(url))
 def test_other_providers_keep_original_transport(self):
  calls=[];module=types.SimpleNamespace(Problem=Problem,request_json=lambda *args:calls.append(args)or{'ok':True})
  j.install(module,'unused-cert')
  self.assertEqual(module.request_json('https://provider.example/models','test-token'),{'ok':True});self.assertEqual(calls[0][0],'https://provider.example/models')
 def test_local_tls_failure_has_no_public_or_insecure_fallback(self):
  calls=[];module=types.SimpleNamespace(Problem=Problem,request_json=lambda *args:calls.append(args))
  j.install(module,'missing-cert')
  with self.assertRaises(Problem):module.request_json(j.PUBLIC+'/health','test-token')
  self.assertEqual(calls,[])
