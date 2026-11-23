import contextlib,hashlib,importlib.util,io,json,plistlib,sqlite3,sys,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1]/'mac-services'
sys.path.insert(0,str(BASE))
import desk_data as d
import backup
class WorkspaceData(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.patches=[patch.object(d,'ROOT',self.root),patch.object(d,'SUPPORT',self.root/'CloudPub'),patch.object(backup,'ROOT',self.root)]
  for p in self.patches:p.start();self.addCleanup(p.stop)
  (self.root/'CloudPub/Statistics').mkdir(parents=True)
  for folder in['Voice Journal','Task Tracker']:
   for sub in['Data','Config','Source','Logs','Backups']:(self.root/folder/sub).mkdir(parents=True)
  self.ident=str(uuid.uuid4())
  with sqlite3.connect(self.root/'Voice Journal/Data/journal.sqlite3')as c:
   c.execute('CREATE TABLE entries(id TEXT,title TEXT,created_at TEXT,category TEXT,archived INTEGER,favorite INTEGER,text TEXT,deleted INTEGER)')
   c.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,?,?)',(self.ident,'Проверка поиска','2026-11-15T10:00:00Z','Работа',0,1,'Неизменный оригинал',0))
  with sqlite3.connect(self.root/'Voice Journal/Data/journal.agent.sqlite3')as c:c.execute('CREATE TABLE notes(id TEXT,memory TEXT)')
  with sqlite3.connect(self.root/'Task Tracker/Data/spisok.sqlite3')as c:
   c.execute('CREATE TABLE tasks(id TEXT,data TEXT)');c.execute('CREATE TABLE settings(key TEXT,value TEXT)')
   c.execute('INSERT INTO tasks VALUES(?,?)',(self.ident,json.dumps({'title':'Дело','body':'Полное описание','completed':False})))
  (self.root/'Voice Journal/Data/api-token').write_text('TOKEN_FIXTURE_SECRET_12345')
  (self.root/'Voice Journal/Source/main.py').write_text('print("source")')
  (self.root/'Voice Journal/Source/private').mkdir();(self.root/'Voice Journal/Source/private/hidden.py').write_text('SECRET')
  self.meta=d.metadata('home.artemlab.voice-journal')
 def test_log_reader_redacts_exact_and_structured_credentials(self):
  p=self.root/'log';p.write_text('normal message\nAuthorization: Bearer TOKEN_FIXTURE_SECRET_12345\npassword=hidden-pass\n{"api_key":"private-key"}\nAuthorization: Basic QXV0aEZpeHR1cmU=\nERROR test problem')
  meta=dict(self.meta,logs=[{'path':str(p),'name':'Тест'}]);text=d.redact(p.read_text())
  for secret in['TOKEN_FIXTURE_SECRET_12345','hidden-pass','private-key','QXV0aEZpeHR1cmU=']:self.assertNotIn(secret,text)
  self.assertIn('normal message',text)
 def make_backup(self):
  with contextlib.redirect_stdout(io.StringIO()):return backup.backup('journal')
 def test_restore_creates_verified_safety_copy_before_replacing(self):
  saved=self.make_backup()
  with sqlite3.connect(self.meta['db'])as c:c.execute('UPDATE entries SET text=?',('До восстановления',))
  result=d.restore_data(self.meta,{'snapshot':saved.name})
  with d.database(self.meta['db'])as db:self.assertEqual(db.execute('SELECT text FROM entries').fetchone()[0],'Неизменный оригинал')
  with d.database(d.backup_path(self.meta,result['safety_backup'])/'journal.sqlite3')as db:self.assertEqual(db.execute('SELECT text FROM entries').fetchone()[0],'До восстановления')
 def test_corrupt_backup_never_replaces_live_database(self):
  saved=self.make_backup();(saved/'journal.sqlite3').write_bytes(b'corrupt')
  before=self.meta['db'].read_bytes()
  with self.assertRaises(sqlite3.DatabaseError):d.restore_data(self.meta,{'snapshot':saved.name})
  self.assertEqual(self.meta['db'].read_bytes(),before)
 def test_staging_failure_keeps_live_wal_before_any_replacement(self):
  saved=self.make_backup();original=d.shutil.copyfile
  wal=Path(str(self.meta['db'])+'-wal')
  def corrupt_second(source,destination,*args,**kwargs):
   result=original(source,destination,*args,**kwargs)
   if Path(destination).parent.name.startswith('.restore-')and Path(destination).name=='journal.agent.sqlite3':
    Path(destination).write_bytes(b'corrupt');wal.write_bytes(b'untouched-live-wal')
   return result
  with patch.object(d.shutil,'copyfile',side_effect=corrupt_second),self.assertRaises(sqlite3.DatabaseError):d.restore_data(self.meta,{'snapshot':saved.name})
  self.assertEqual(wal.read_bytes(),b'untouched-live-wal')
 def test_backup_path_traversal_is_denied(self):
  for name in['../Data','../../private','20261115T120000-000000Z/../Data']:
   with self.assertRaises(ValueError):d.backup_path(self.meta,name)
 def test_restore_requeues_snapshot_markdown_and_preserves_prior_mirror(self):
  with sqlite3.connect(self.meta['db'])as db:
   db.execute('CREATE TABLE markdown_pending(id TEXT PRIMARY KEY)')
  saved=self.make_backup()
  mirror=self.meta['db'].parent/'entries';mirror.mkdir()
  markdown=mirror/(str(uuid.uuid4())+'.md');markdown.write_text('более новая запись')
  d.restore_data(self.meta,{'snapshot':saved.name})
  self.assertFalse(mirror.exists())
  archive=next(mirror.parent.glob('.entries-before-restore-*'))
  self.assertEqual((archive/markdown.name).read_text(),'более новая запись')
  with d.database(self.meta['db'])as db:
   self.assertEqual([r[0] for r in db.execute('SELECT id FROM markdown_pending')],[self.ident])
  with d.database(saved/'journal.sqlite3')as db:
   self.assertEqual(db.execute('SELECT count(*) FROM markdown_pending').fetchone()[0],0)
