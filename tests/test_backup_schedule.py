import contextlib,importlib.util,io,plistlib,sqlite3,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('personal_backup',Path(__file__).resolve().parents[1]/'mac-services/backup.py')
backup=importlib.util.module_from_spec(spec);spec.loader.exec_module(backup)
class BackupSchedule(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.jobs=self.root/'Jobs';self.jobs.mkdir()
  for key in backup.APPS:
   (self.jobs/(backup.LABELS[key]+'.plist')).write_bytes(plistlib.dumps({'Label':backup.LABELS[key]}))
  for folder,files in backup.APPS.values():
   (self.root/folder/'Data').mkdir(parents=True)
   (self.root/folder/'Config').mkdir()
   for file in files:
    with sqlite3.connect(self.root/folder/'Data'/file)as db:db.execute('create table test(value)');db.execute('insert into test values (?)',('isolated-test',))
 def run_backup(self,*args):
  with patch.object(backup,'ROOT',self.root),patch.object(backup,'JOBS',self.jobs),patch.object(sys,'argv',['backup.py',*args]),contextlib.redirect_stdout(io.StringIO()):backup.main()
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
 def test_orphaned_data_requires_opt_in_and_old_policy_is_compatible(self):
  (self.jobs/(backup.LABELS['tasks']+'.plist')).unlink()
  self.run_backup('--if-due');self.assertEqual(self.count(),1)
  tools=self.root/'Tools'
  (tools/'Backup-policy.plist').write_bytes(plistlib.dumps({'tasks':{'archive_orphaned':True}}))
  self.run_backup('--if-due');self.assertEqual(self.count(),2)
 def test_unverified_snapshot_is_never_published(self):
  self.run_backup('journal')
  original=next((self.root/'Voice Journal/Backups').iterdir())
  (self.root/'Voice Journal/Data/journal.agent.sqlite3').write_text('broken')
  with self.assertRaises(sqlite3.DatabaseError):self.run_backup('journal')
  self.assertEqual(list(original.parent.iterdir()),[original])
 def test_capacity_limit_preserves_existing_snapshot(self):
  self.run_backup('journal')
  original=next((self.root/'Voice Journal/Backups').iterdir())
  (self.root/'Tools/Backup-policy.plist').write_bytes(plistlib.dumps({'journal':{'max_bytes':1}}))
  with self.assertRaisesRegex(ValueError,'лимит'):self.run_backup('journal')
  self.assertEqual(list(original.parent.iterdir()),[original])
 def test_only_owned_staging_directories_are_cleaned(self):
  self.run_backup('journal')
  target=self.root/'Voice Journal/Backups'
  stale=target/('.artemlab-backup-staging-journal-'+'f'*32);stale.mkdir(mode=0o700)
  foreign=target/('.artemlab-backup-staging-tasks-'+'f'*32);foreign.mkdir(mode=0o700)
  marker=target/('.artemlab-backup-staging-journal-'+'e'*32);marker.symlink_to(foreign)
  self.run_backup('journal')
  self.assertFalse(stale.exists());self.assertTrue(foreign.is_dir());self.assertTrue(marker.is_symlink())
 def test_upgrade_keeps_archiving_verified_legacy_orphan_but_new_uninstall_does_not(self):
  self.run_backup('--if-due')
  state_path=self.root/'Tools/Backup-state.plist'
  installed=plistlib.loads(state_path.read_bytes())
  (self.jobs/(backup.LABELS['tasks']+'.plist')).unlink()
  for saved in installed.values():saved['date']='2000-01-01'
  state_path.write_bytes(plistlib.dumps(installed))
  self.run_backup('--if-due');self.assertEqual(self.count(),3)
  installed['tasks'].pop('installed')
  state_path.write_bytes(plistlib.dumps(installed))
  self.run_backup('--if-due');self.assertEqual(self.count(),5)
  state=plistlib.loads(state_path.read_bytes())
  self.assertEqual(state['tasks']['legacy_archive_since'],installed['tasks']['success_utc'])
  state['tasks']['date']='2000-01-01'
  state_path.write_bytes(plistlib.dumps(state))
  self.run_backup('--if-due');self.assertEqual(self.count(),6)
 def test_missing_configured_volume_is_never_recreated_as_local_directory(self):
  target=self.root/'External';target.mkdir()
  with patch.object(backup,'ROOT',self.root):
   cfg=backup.policy('journal')
   backup.save_policy('journal',{**cfg,'destination':str(target)})
  target.rmdir()
  with self.assertRaises(FileNotFoundError):self.run_backup('journal')
  self.assertFalse(target.exists())
 def test_orphan_is_a_ui_row_outside_metrics_and_without_full_archive_verification(self):
  from collections import deque
  import maintenance
  tasks=backup.LABELS['tasks']
  journal=backup.LABELS['journal']
  (self.jobs/(tasks+'.plist')).unlink()
  tools=self.root/'Tools';tools.mkdir()
  (tools/'Backup-state.plist').write_bytes(plistlib.dumps({'tasks':{'success_utc':'2026-11-18T06:00:49+00:00'}}))
  running={'label':journal,'pid':77,'cpu':'0','rss_kib':1024}
  response=type('Result',(),{'returncode':0,'stdout':plistlib.dumps({'services':[running]})})()
  with contextlib.ExitStack() as stack:
   for module,attr,value in (
    (maintenance,'ROOT',self.root),(maintenance.data,'ROOT',self.root),
    (maintenance,'_LAST_STATUS',{}),(maintenance,'_RESOURCES',deque()),
    (maintenance,'_CPU_BASELINES',{}),(maintenance,'PERSIST_HISTORY',False),
    (maintenance.tunnel_readout,'RECENT',deque()),
    (backup,'ROOT',self.root),(backup,'JOBS',self.jobs),
   ):stack.enter_context(patch.object(module,attr,value))
   stack.enter_context(patch.object(maintenance.data,'engine_status',return_value={}))
   stack.enter_context(patch.object(maintenance.subprocess,'run',return_value=response))
   stack.enter_context(patch.object(backup,'complete',side_effect=AssertionError('status must not verify archives')))
   status=maintenance.read_state(sample=True)
   self.assertEqual([row[0] for row in maintenance._RESOURCES[-1][1]],[journal])
   self.assertEqual([row['label'] for row in status['services']],[journal,tasks])
   row=status['services'][1]
   self.assertEqual((row['role'],row['pid'],row['last_backup']),('application',0,'18.11.2026 09:00'))
   self.assertTrue(row['orphaned'])
   self.assertTrue(row['removable'])
   self.assertFalse(row['installed'])
