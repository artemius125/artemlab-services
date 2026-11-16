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
 def test_readers_preserve_database_bytes_and_show_original(self):
  p=self.meta['db'];before=hashlib.sha256(p.read_bytes()).hexdigest()
  rows=d.list_records(self.meta,{'search':'поиска'})['rows'];self.assertEqual(len(rows),1)
  self.assertEqual(d.record(self.meta,{'id':self.ident})['text'],'Неизменный оригинал')
  self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),before)
  with contextlib.closing(d.database(p))as c:
   with self.assertRaises(sqlite3.OperationalError):c.execute('DELETE FROM entries')
 def test_search_filters_and_tasks_are_real_records(self):
  self.assertEqual(len(d.list_records(self.meta,{'filter':'favorite'})['rows']),1)
  self.assertEqual(d.list_records(self.meta,{'filter':'archived'})['rows'],[])
  meta=d.metadata('home.artemlab.task-tracker');self.assertEqual(d.record(meta,{'id':self.ident})['text'],'Полное описание')
 def test_source_escape_and_private_files_are_denied(self):
  names=[r['id']for r in d.source_files(self.meta,{})['rows']];self.assertEqual(names,['main.py'])
  outside=self.root/'outside.py';outside.write_text('secret');(self.meta['source']/'escape.py').symlink_to(outside)
  for name in['../Data/api-token','private/hidden.py','escape.py']:
   with self.subTest(name=name),self.assertRaises(ValueError):d.source_file(self.meta,{'id':name})
 def test_log_reader_redacts_exact_and_structured_credentials(self):
  p=self.root/'log';p.write_text('normal message\nAuthorization: Bearer TOKEN_FIXTURE_SECRET_12345\npassword=hidden-pass\n{"api_key":"private-key"}\nERROR test problem')
  meta=dict(self.meta,logs=[{'path':str(p),'name':'Тест'}]);text=d.logs(meta,{})['text']
  for secret in['TOKEN_FIXTURE_SECRET_12345','hidden-pass','private-key']:self.assertNotIn(secret,text)
  self.assertIn('normal message',text);self.assertEqual(d.logs(meta,{'errors':True})['text'],'ERROR test problem')
 def make_backup(self):
  with contextlib.redirect_stdout(io.StringIO()):return backup.backup('journal')
 def test_backup_preview_does_not_restore_and_has_original_text(self):
  saved=self.make_backup();self.assertTrue(d.verify_backup(self.meta,{'snapshot':saved.name})['complete'])
  with sqlite3.connect(self.meta['db'])as c:c.execute('UPDATE entries SET text=?',('Новый текст',))
  self.assertEqual(d.record(self.meta,{'id':self.ident,'snapshot':saved.name})['text'],'Неизменный оригинал')
  self.assertEqual(d.record(self.meta,{'id':self.ident})['text'],'Новый текст')
 def test_restore_creates_verified_safety_copy_before_replacing(self):
  saved=self.make_backup()
  with sqlite3.connect(self.meta['db'])as c:c.execute('UPDATE entries SET text=?',('До восстановления',))
  result=d.restore_data(self.meta,{'snapshot':saved.name})
  self.assertEqual(d.record(self.meta,{'id':self.ident})['text'],'Неизменный оригинал')
  safety=d.record(self.meta,{'id':self.ident,'snapshot':result['safety_backup']});self.assertEqual(safety['text'],'До восстановления')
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
 def test_graph_uses_measured_counter_deltas(self):
  identity=str(uuid.uuid4());(d.SUPPORT/'Profiles.plist').write_bytes(plistlib.dumps([{'id':identity,'adapter':'personal-apps','port':8787,'name':'Журнал'}]))
  samples=[{'t':100,'since':1,'routes':{'j':{'local_port':8787,'bytes_in':100,'bytes_out':200}}},{'t':106,'since':1,'routes':{'j':{'local_port':8787,'bytes_in':700,'bytes_out':1400}}}]
  (d.SUPPORT/'Statistics'/(identity+'.history.jsonl')).write_text('\n'.join(json.dumps(x)for x in samples))
  (d.SUPPORT/'Statistics'/(identity+'.plist')).write_bytes(plistlib.dumps({'since':1,'updated':106,'routes':samples[-1]['routes']}))
  result=d.overview(self.meta,{});self.assertEqual(result['series'][0]['in'],100);self.assertEqual(result['series'][0]['out'],200)
 def test_generic_service_data_files_and_sqlite_are_readable_without_mutation(self):
  identity=str(uuid.uuid4());meta=d.metadata('home.artemlab.user.'+identity)
  folder=meta['base']/'Data';folder.mkdir(parents=True);(folder/'report.json').write_text('{"answer":42}')
  rows=d.list_records(meta,{})['rows'];self.assertEqual(rows[0]['title'],'report.json')
  self.assertIn('42',d.record(meta,{'id':'report.json'})['text'])
  outside=self.root/'outside.txt';outside.write_text('not data');(folder/'escape.txt').symlink_to(outside)
  with self.assertRaises(ValueError):d.record(meta,{'id':'escape.txt'})
