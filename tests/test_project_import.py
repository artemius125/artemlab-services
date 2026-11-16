import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('import_project',Path(__file__).resolve().parents[1]/'mac-services/import_project.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class ProjectImportTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  (self.root/'server.py').write_text('pass');self.data=dict(version=1,name='Новая служба',program='server.py',interpreter=sys.executable)
 def load(self):
  (self.root/'ArtemLab.json').write_text(json.dumps(self.data));return module.load(self.root)
 def test_relative_paths_and_values_are_portable(self):
  self.data.update(environment='DATABASE_URL=sqlite:///Данные/db.sqlite3',port=9001,arguments=['a b'])
  data=self.load();self.assertEqual(data['program'],str((self.root/'server.py').resolve()));self.assertEqual(data['arguments'],['a b']);self.assertEqual(data['port'],9001)
 def test_missing_entry_point_is_reported_before_launch(self):
  self.data['program']='missing.py'
  with self.assertRaises(ValueError):self.load()
 def test_unknown_privilege_or_install_hooks_not_executed(self):
  self.data['post_install']='touch /tmp/do-not-execute'
  with self.assertRaises(ValueError):self.load()
 def test_no_inference_of_port_or_exposure(self):
  data=self.load();self.assertEqual(data['port'],0);self.assertNotIn('public',data)
 def test_command_args_cannot_be_silently_split_on_import(self):
  self.data['arguments']=['first\nsecond']
  with self.assertRaises(ValueError):self.load()
