import importlib.util,json,sqlite3,tempfile,unittest,os
from pathlib import Path
spec=importlib.util.spec_from_file_location('portable',Path(__file__).resolve().parents[1]/'mac-services/portable/export_portable.py');portable=importlib.util.module_from_spec(spec);spec.loader.exec_module(portable)
class PortableTests(unittest.TestCase):
 def test_online_sqlite_backup_includes_wal(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);src=root/'live.sqlite3';dst=root/'copy.sqlite3'
   with sqlite3.connect(src)as db:
    db.execute('pragma journal_mode=wal');db.execute('create table notes(text)');db.execute('insert into notes values (?)',('new data',));db.commit()
    portable.sql_backup(src,dst)
    with sqlite3.connect(dst)as restored:self.assertEqual(restored.execute('select text from notes').fetchone()[0],'new data')
 def test_materializes_internal_link_and_rejects_external(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);src=root/'source';src.mkdir();(src/'file').write_text('ok');(src/'alias').symlink_to('file');dst=root/'copy'
   portable.copy_tree(src,dst);self.assertFalse((dst/'alias').is_symlink());self.assertEqual((dst/'alias').read_text(),'ok')
   (src/'outside').symlink_to('/etc/passwd')
   with self.assertRaises(RuntimeError):portable.copy_tree(src,root/'bad')
 def test_manifest_detects_edits_and_extra_files(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);(root/'data').write_text('ok');(root/'Состав копии.json').write_text(json.dumps({'format':1,'files':portable.manifest(root)}))
   self.assertTrue(portable.verify(root)['verified']);(root/'.DS_Store').write_bytes(b'finder metadata');self.assertTrue(portable.verify(root)['verified']);(root/'extra').write_text('bad')
   with self.assertRaises(RuntimeError):portable.verify(root)
 def test_cycle_is_rejected(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);src=root/'source';src.mkdir();(src/'cycle').symlink_to('.')
   with self.assertRaises(RuntimeError):portable.copy_tree(src,root/'copy')

 def test_shared_files_never_link_back_to_live_tree(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);src=root/'live';src.mkdir();(src/'a').write_text('stable');os.link(src/'a',src/'b');dst=root/'copy'
   portable.copy_tree(src,dst)
   self.assertEqual((dst/'a').stat().st_ino,(dst/'b').stat().st_ino)
   self.assertNotEqual((src/'a').stat().st_ino,(dst/'a').stat().st_ino)
   (src/'a').write_text('changed');self.assertEqual((dst/'a').read_text(),'stable')
 def test_composed_manifest_verifies_independent_app_and_root(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);app=root/'Приложение';app.mkdir();(app/'data').write_text('ok')
   (app/'Состав копии.json').write_text(json.dumps({'format':1,'files':portable.manifest(app)}))
   (root/'Состав копии.json').write_text(json.dumps({'format':1,'files':portable.composed_manifest(root)}))
   self.assertTrue(portable.verify(app)['verified']);self.assertTrue(portable.verify(root)['verified'])
   (app/'data').write_text('corrupt')
   with self.assertRaises(RuntimeError):portable.verify(root)
 def test_verification_never_creates_wal_or_mutates_snapshot(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);path=root/'data.sqlite3';db=sqlite3.connect(path);db.execute('pragma journal_mode=wal');db.execute('create table notes(text)');db.execute('insert into notes values (?)',('data',));db.commit();db.close()
   (root/'Состав копии.json').write_text(json.dumps({'format':1,'files':portable.manifest(root)}))
   before=portable.manifest(root)
   for _ in range(2):self.assertTrue(portable.verify(root)['verified'])
   self.assertEqual(before,portable.manifest(root));self.assertFalse((root/'data.sqlite3-wal').exists());self.assertFalse((root/'data.sqlite3-shm').exists())
 def test_manifest_handles_unicode_normalization_on_other_filesystems(self):
  import unicodedata
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);name=unicodedata.normalize('NFD','Настройки.sqlite3');path=root/name
   with sqlite3.connect(path)as db:db.execute('create table example(value)')
   files=portable.manifest(root);self.assertIn('Настройки.sqlite3',files)
   (root/'Состав копии.json').write_text(json.dumps({'format':1,'files':files}));self.assertTrue(portable.verify(root)['verified'])
 def test_ordinary_files_and_directories_with_sqlite_suffix_are_preserved(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);src=root/'source';src.mkdir();dst=root/'copy'
   (src/'work-journal').mkdir();(src/'work-journal'/'entry').write_text('keep directory')
   (src/'notes').write_text('plain text');(src/'notes-wal').write_text('keep file')
   (src/'orphan-shm').write_text('keep orphan')
   portable.copy_tree(src,dst)
   self.assertEqual((dst/'work-journal'/'entry').read_text(),'keep directory')
   self.assertEqual((dst/'notes-wal').read_text(),'keep file')
   self.assertEqual((dst/'orphan-shm').read_text(),'keep orphan')
