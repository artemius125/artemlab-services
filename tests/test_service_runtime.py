import importlib.util
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
import plistlib
import sys

spec=importlib.util.spec_from_file_location('service_runtime',Path(__file__).resolve().parents[1]/'mac-services/service_runtime.py')
runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
class ServiceRuntimeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.program=Path(self.tmp.name)/'server.py';self.program.write_text('pass')
  self.data=dict(program=str(self.program),working_dir=self.tmp.name,runtime='python',interpreter=sys.executable,arguments=['two words'])
 def test_environment_literals_and_database_urls(self):
  self.assertEqual(runtime.environment('DATABASE_URL=postgres://user:pass@localhost/db\nTITLE=$(touch forbidden)\n'),{'DATABASE_URL':'postgres://user:pass@localhost/db','TITLE':'$(touch forbidden)'})
 def test_environment_rejects_duplicates_privilege_and_import_injection(self):
  for text in ['A=x\nA=y','PATH=/tmp','DYLD_INSERT_LIBRARIES=x','PYTHONPATH=/tmp','A\0=x','not an assignment']:
   with self.subTest(text=text),self.assertRaises(ValueError):runtime.environment(text)
 def test_command_has_selected_interpreter_and_literal_arguments(self):
  cmd,env=runtime.inspect(self.data,['unused']);self.assertEqual(cmd,[sys.executable,'-B','-u',str(self.program),'two words'])
 def test_missing_dependency_blocks_start(self):
  self.data['dependencies']=['home.artemlab.user.test']
  with patch.object(runtime.subprocess,'run')as run:
   run.return_value.returncode=1
   with self.assertRaises(ValueError):runtime.inspect(self.data,[])
 def test_unreachable_database_blocks_start(self):
  self.data['connections']=['127.0.0.1:5432']
  with patch.object(runtime.socket,'create_connection',side_effect=OSError):
   with self.assertRaises(ValueError):runtime.inspect(self.data,[])
 def test_private_config_and_symlink_rejection(self):
  path=Path(self.tmp.name)/'private.plist';path.write_bytes(plistlib.dumps(self.data));path.chmod(0o600)
  self.assertEqual(runtime.private_plist(path),self.data)
  path.chmod(0o644)
  with self.assertRaises(ValueError):runtime.private_plist(path)
  path.chmod(0o600);link=path.with_name('link');link.symlink_to(path)
  with self.assertRaises(OSError):runtime.private_plist(link)
 def test_dependency_list_and_endpoints_are_bounded(self):
  for key,value in [('dependencies',['/bin/sh']),('connections',['localhost:99999']),('connections',['user:pass@db:5432']),('connections',['host:1']*33)]:
   with self.subTest(key=key),self.assertRaises(ValueError):runtime.configuration(dict(self.data,**{key:value}))
 def test_check_rejects_nonexecutable_program(self):
  self.data['runtime']='executable';self.program.chmod(0o600)
  with self.assertRaisesRegex(ValueError,'разрешения'):runtime.inspect(self.data,[str(self.program)])
 def test_check_validates_data_and_tls_paths(self):
  for key in ('data_directory','origin_ca'):
   with self.subTest(key=key),self.assertRaises(ValueError):
    runtime.inspect(dict(self.data,**{key:str(Path(self.tmp.name)/'missing')}),[])
