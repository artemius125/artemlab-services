import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest
spec=importlib.util.spec_from_file_location('generic_backup',Path(__file__).parents[1]/'mac-services/generic_backup.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class GenericBackupTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.source=self.root/'Данные';self.source.mkdir();self.dest=self.root/'Копия';self.dest.mkdir()
 def test_online_sqlite_with_wal_and_literal_unicode_names(self):
  with sqlite3.connect(self.source/'База.sqlite3')as db:
   db.execute('PRAGMA journal_mode=WAL');db.execute('CREATE TABLE records(value TEXT)');db.execute('INSERT INTO records VALUES(?)',('Данные',));db.commit()
   (self.source/'Настройки.txt').write_text('hello')
   m.snapshot(self.source,self.dest)
   self.assertTrue(m.verify(self.dest));self.assertFalse((self.dest/'Данные/База.sqlite3-wal').exists())
   with sqlite3.connect(self.dest/'Данные/База.sqlite3')as copied:self.assertEqual(copied.execute('SELECT value FROM records').fetchone()[0],'Данные')
 def test_corruption_is_detected(self):
  (self.source/'file').write_text('original');m.snapshot(self.source,self.dest);(self.dest/'Данные/file').write_text('changed');self.assertFalse(m.verify(self.dest))
 def test_external_symlink_is_rejected(self):
  (self.source/'link').symlink_to('/etc/hosts')
  with self.assertRaises(ValueError):m.snapshot(self.source,self.dest)
 def test_backup_cannot_recurse_into_data(self):
  with self.assertRaises(ValueError):m.snapshot(self.source,self.source/'Копии')
 def test_non_sqlite_auxiliary_file_is_not_silently_dropped(self):
  (self.source/'notes-journal').write_text('plain text');m.snapshot(self.source,self.dest);self.assertTrue((self.dest/'Данные/notes-journal').is_file())

 def test_restore_replaces_data_only_after_verification(self):
  (self.source/'file').write_text('old');m.snapshot(self.source,self.dest);(self.source/'file').write_text('new')
  m.restore(self.dest,self.source);self.assertEqual((self.source/'file').read_text(),'old')
 def test_corrupt_snapshot_does_not_change_current_data(self):
  (self.source/'file').write_text('old');m.snapshot(self.source,self.dest);(self.dest/'Данные/file').write_text('bad');(self.source/'file').write_text('current')
  with self.assertRaises(ValueError):m.restore(self.dest,self.source)
  self.assertEqual((self.source/'file').read_text(),'current')

 def test_empty_data_and_empty_directories_round_trip(self):
  (self.source/'empty/nested').mkdir(parents=True)
  m.snapshot(self.source,self.dest)
  self.assertTrue(m.verify(self.dest))
  (self.source/'later').write_text('new')
  m.restore(self.dest,self.source)
  self.assertTrue((self.source/'empty/nested').is_dir())
  self.assertFalse((self.source/'later').exists())
 def test_unlisted_files_and_links_in_snapshot_are_rejected(self):
  (self.source/'file').write_text('old');m.snapshot(self.source,self.dest)
  extra=self.dest/'Данные/extra';extra.write_text('not covered by checksum')
  self.assertFalse(m.verify(self.dest));extra.unlink();extra.symlink_to('/etc/hosts')
  self.assertFalse(m.verify(self.dest))
  with self.assertRaises(ValueError):m.restore(self.dest,self.source)
  self.assertEqual((self.source/'file').read_text(),'old')
 def test_malformed_manifest_is_incomplete(self):
  import json
  for manifest in [[],{'version':1,'files':[None]},{'version':1,'files':None}]:
   (self.dest/'Состав.json').write_text(json.dumps(manifest))
   self.assertFalse(m.verify(self.dest))
