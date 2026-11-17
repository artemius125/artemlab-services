import contextlib,importlib.util,io,plistlib,sqlite3,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('personal_backup',Path(__file__).resolve().parents[1]/'mac-services/backup.py')
backup=importlib.util.module_from_spec(spec);spec.loader.exec_module(backup)
class BackupSchedule(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  for folder,files in backup.APPS.values():
   (self.root/folder/'Data').mkdir(parents=True)
   (self.root/folder/'Config').mkdir()
   for file in files:
    with sqlite3.connect(self.root/folder/'Data'/file)as db:db.execute('create table test(value)');db.execute('insert into test values (?)',('isolated-test',))
 def run_backup(self,*args):
  with patch.object(backup,'ROOT',self.root),patch.object(sys,'argv',['backup.py',*args]),contextlib.redirect_stdout(io.StringIO()):backup.main()
 def count(self):return sum(len(list((self.root/folder/'Backups').glob('*')))for folder,_ in backup.APPS.values())
 def test_first_activity_creates_verified_copy_and_hourly_check_skips(self):
  self.run_backup('--if-due');self.assertEqual(self.count(),2)
  self.run_backup('--if-due');self.assertEqual(self.count(),2)
  for folder,files in backup.APPS.values():
   target=next((self.root/folder/'Backups').iterdir());self.assertTrue((target/'COMPLETE.plist').exists())
   with sqlite3.connect(target/files[0])as db:self.assertEqual(db.execute('pragma integrity_check').fetchone()[0],'ok')
 def test_missing_daily_backup_is_recreated(self):
  self.run_backup('--if-due')
  state=plistlib.loads((self.root/'Tools/Backup-state.plist').read_bytes());Path(state['journal']['directory'],'journal.sqlite3').unlink()
  self.run_backup('--if-due');self.assertEqual(self.count(),3)
 def test_manual_copy_remains_available(self):
  self.run_backup('--if-due');self.run_backup('tasks');self.assertEqual(self.count(),3)
 def test_error_never_marks_today_successful(self):
  (self.root/'Voice Journal/Data/journal.sqlite3').write_bytes(b'not a sqlite database')
  with self.assertRaises(RuntimeError):self.run_backup('--if-due')
  state=plistlib.loads((self.root/'Tools/Backup-state.plist').read_bytes())
  self.assertNotIn('success_utc',state['journal']);self.assertIn('error',state['journal'])
  self.assertIn('success_utc',state['tasks'])
 def test_invalid_policy_does_not_skip_other_services(self):
  tools=self.root/'Tools';tools.mkdir()
  (tools/'Backup-policy.plist').write_bytes(plistlib.dumps({'journal':{'destination':'relative'}}))
  with self.assertRaises(RuntimeError):self.run_backup('--if-due')
  state=plistlib.loads((tools/'Backup-state.plist').read_bytes())
  self.assertIn('error',state['journal']);self.assertIn('success_utc',state['tasks'])
 def test_wrong_application_and_symlink_are_not_complete(self):
  self.run_backup('journal');folder=next((self.root/'Voice Journal/Backups').iterdir())
  marker=folder/'COMPLETE.plist';original=marker.read_bytes()
  value=plistlib.loads(original);value['application']='another-service';marker.write_bytes(plistlib.dumps(value))
  self.assertFalse(backup.complete('journal',folder));marker.write_bytes(original)
  db=folder/'journal.sqlite3';db.unlink();db.symlink_to(self.root/'Voice Journal/Data/journal.sqlite3')
  self.assertFalse(backup.complete('journal',folder))
 def test_sqlite_backup_handles_uri_characters_in_server_path(self):
  import shutil
  target=self.root/'Сервер #?';target.mkdir()
  for folder,_ in backup.APPS.values():shutil.move(str(self.root/folder),str(target/folder))
  self.root=target;self.run_backup('journal')
  copy=next((target/'Voice Journal/Backups').iterdir())
  with sqlite3.connect(copy/'journal.sqlite3')as db:
   self.assertEqual(db.execute('select value from test').fetchone()[0],'isolated-test')
