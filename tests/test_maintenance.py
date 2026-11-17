import contextlib,importlib.util,io,json,os,plistlib,sqlite3,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'mac-services'));sys.path.insert(0,str(BASE/'native'))
import maintenance as m
import backup
import traffic_stats
spec=importlib.util.spec_from_file_location('control_v31',BASE/'mac-services/service-control.py');control=importlib.util.module_from_spec(spec);spec.loader.exec_module(control)
class Maintenance(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  for module,name in ((m,'ROOT'),(m.data,'ROOT'),(backup,'ROOT')):
   p=patch.object(module,name,self.root);p.start();self.addCleanup(p.stop)
  support=self.root/'support';(support/'Statistics').mkdir(parents=True)
  p=patch.object(m.data,'SUPPORT',support);p.start();self.addCleanup(p.stop)
  self.meta={'kind':'journal','base':self.root/'Voice Journal','label':'home.artemlab.voice-journal','job':{},'logs':[]}
  for folder,files in backup.APPS.values():
   (self.root/folder/'Data').mkdir(parents=True);(self.root/folder/'Config').mkdir()
   for name in files:
    with sqlite3.connect(self.root/folder/'Data'/name)as db:db.execute('create table t(value)');db.execute('insert into t values(42)')
 def policy(self,**values):
  cfg=backup.policy('journal');cfg.update(values);backup.save_policy('journal',cfg)
 def run_backup(self,*args):
  with patch.object(sys,'argv',['backup.py',*args]),contextlib.redirect_stdout(io.StringIO()):backup.main()
 def test_disabled_automatic_copy_still_allows_manual_copy(self):
  self.policy(enabled=False);self.run_backup('--if-due');self.assertFalse((self.meta['base']/'Backups').exists())
  self.run_backup('journal');self.assertEqual(len(list((self.meta['base']/'Backups').iterdir())),1)
 def test_new_destination_and_old_archive_are_both_accessible(self):
  self.run_backup('journal');first=next((self.meta['base']/'Backups').iterdir())
  target=self.root/'External';target.mkdir();self.policy(destination=str(target));self.run_backup('journal')
  rows=m.backup_result(self.meta,{})['rows'];self.assertEqual(len(rows),2)
  self.assertTrue(m.selected_backup(self.meta,{'path':str(first)}).exists())
 def test_retention_never_deletes_old_unmarked_copies_or_last_good_copy(self):
  self.policy(retention_days=7);self.run_backup('journal');base=self.meta['base']/'Backups';current=next(base.iterdir());old=base/'20200101T000000-000001Z';old.mkdir();(old/'COMPLETE.plist').write_bytes(plistlib.dumps({'verified':True,'files':backup.APPS['journal'][1]}))
  backup.prune('journal',current);self.assertTrue(old.exists());self.assertTrue(current.exists())
 def test_working_data_cannot_become_backup_destination(self):
  with self.assertRaises(ValueError):self.policy(destination=str(self.meta['base']/'Data'))
 def test_period_filters_timestamps_and_excludes_unknown_dates(self):
  log=self.root/'service.log';log.write_text('old line without date\n2001-01-01 00:00:00 old event\n'+m.datetime.now(m.data.TZ).strftime('%Y-%m-%d %H:%M:%S')+' current event\n')
  meta=dict(self.meta,logs=[{'path':str(log),'name':'test'}])
  with patch.object(m.data,'publications',return_value={'rows':[]}):r=m.logs(meta,{'hours':1})
  self.assertIn('current event',r['text']);self.assertNotIn('old event',r['text']);self.assertNotIn('without date',r['text']);self.assertIn('без даты: 1',r['message'])
 def test_overview_reads_operational_metrics_without_application_database(self):
  ident='12345678-1234-4234-8234-123456789abc';support=m.data.SUPPORT;now=time.time()
  (support/'Profiles.plist').write_bytes(plistlib.dumps([{'id':ident,'adapter':'personal-apps','port':8787}]))
  samples=[]
  for t,session,n in[(now-100,1,100),(now-70,1,400),(now-40,2,10),(now-10,2,70)]:samples.append({'t':t,'since':session,'routes':{'j':{'local_port':8787,'bytes_in':n,'bytes_out':n*2,'connections':n,'active':0}}})
  (support/'Statistics'/(ident+'.history.jsonl')).write_text('\n'.join(json.dumps(x)for x in samples))
  (support/'Statistics'/(ident+'.plist')).write_bytes(plistlib.dumps({'updated':now,'routes':samples[-1]['routes']}))
  with patch.object(m,'health',return_value='ok'),patch.object(m.data,'database',side_effect=AssertionError('must not read application data')):r=m.overview(self.meta,{'hours':1})
  self.assertEqual(r['traffic']['bytes_in'],360);self.assertEqual(len(r['series']),2)
 def test_sqlite_history_survives_worker_restart_without_counting_counter_reset(self):
  with patch.dict(os.environ,{'HOME':str(self.root)}),patch.dict(traffic_stats._LAST_HISTORY,{},clear=True):
   row={'local_port':8787,'connections':2,'bytes_in':50,'bytes_out':70,'active':0}
   traffic_stats.save('12345678-1234-4234-8234-123456789abc',{'j':row},1)
   path=self.root/'Library/Application Support/CloudPub Desk/Statistics/History.sqlite3'
   self.assertEqual(path.stat().st_mode&0o777,0o600)
   with sqlite3.connect(path)as db:self.assertEqual(db.execute('select bytes_in from samples').fetchone()[0],50)
 def test_stop_does_not_change_boot_policy(self):
  path=self.root/'job.plist';job={'RunAtLoad':True,'KeepAlive':True};path.write_bytes(plistlib.dumps(job));calls=[]
  def launch(*args):
   calls.append(args)
   return type('R',(),{'returncode':0,'stdout':''})()
  with patch.object(control,'configure_installation'),patch.object(os,'geteuid',return_value=0),patch.object(control,'read_jobs',return_value={'home.artemlab.voice-journal':(path,job)}),patch.object(control,'launch',side_effect=launch),patch.object(sys,'argv',['control','stop','home.artemlab.voice-journal']),contextlib.redirect_stdout(io.StringIO()):control.main()
  self.assertEqual(calls,[('unload',str(path))]);self.assertEqual(plistlib.loads(path.read_bytes()),job)
 def test_launchctl_start_failure_is_reported(self):
  path=self.root/'job.plist';job={'RunAtLoad':False,'KeepAlive':False}
  def launch(*args):return type('R',(),{'returncode':1 if args[0]=='start'else 0,'stdout':''})()
  with patch.object(control,'configure_installation'),patch.object(os,'geteuid',return_value=0),patch.object(control,'read_jobs',return_value={'home.artemlab.voice-journal':(path,job)}),patch.object(control,'launch',side_effect=launch),patch.object(sys,'argv',['control','start','home.artemlab.voice-journal']),self.assertRaises(SystemExit)as error:control.main()
  self.assertEqual(error.exception.code,1)
 def test_saving_autostart_does_not_restart_running_service(self):
  path=self.root/'job.plist';job={'RunAtLoad':True,'KeepAlive':True};path.write_bytes(plistlib.dumps(job))
  with patch.object(control,'configure_installation'),patch.object(control,'BOOT_POLICY',self.root/'boot-policy.plist'),patch.object(os,'geteuid',return_value=0),patch.object(os,'chown'),patch.object(control,'read_jobs',return_value={'home.artemlab.voice-journal':(path,job)}),patch.object(control,'launch')as launch,patch.object(sys,'argv',['control','autostart-off','home.artemlab.voice-journal']),contextlib.redirect_stdout(io.StringIO()):control.main()
  launch.assert_not_called();self.assertFalse(plistlib.loads(path.read_bytes())['RunAtLoad']);self.assertFalse(plistlib.loads(path.read_bytes())['KeepAlive'])

 def test_resource_graphs_use_process_cpu_and_rss_without_reading_app_data(self):
  (self.root/'Tools').mkdir();now=time.time()
  with sqlite3.connect(self.root/'Tools/Service-resources.sqlite3')as db:
   db.execute('CREATE TABLE resources(label TEXT,t REAL,pid INTEGER,cpu REAL,rss INTEGER,PRIMARY KEY(label,t))')
   db.executemany('INSERT INTO resources VALUES(?,?,?,?,?)',[(self.meta['label'],now-50,101,15,51200),(self.meta['label'],now-20,101,25,61440)])
  with patch.object(m.data,'publications',return_value={'rows':[],'port':0}),patch.object(m,'health',return_value='not-network'),patch.object(m.data,'database',side_effect=AssertionError('application content must not be read')):r=m.overview(self.meta,{'hours':1})
  self.assertEqual([p['in']for p in r['cpu_series']],[15,25]);self.assertEqual([p['in']for p in r['ram_series']],[50,60])
 def test_standalone_resource_sampling_needs_no_gui(self):
  (self.root/'Tools').mkdir();rows=[dict(label=self.meta['label'],pid=101,loaded=True,enabled=True,cpu='12.5',rss_kib=51200,uptime='00:30')]
  result=type('Result',(),{'returncode':0,'stdout':plistlib.dumps({'services':rows})})()
  with patch.object(m.subprocess,'run',return_value=result):m.read_state(sample=True)
  with sqlite3.connect(self.root/'Tools/Service-resources.sqlite3')as db:self.assertEqual(db.execute('select cpu,rss from resources').fetchone(),(12.5,51200))

 def test_stale_traffic_does_not_hide_live_worker_resources(self):
  (self.root/'Tools').mkdir();support=m.data.SUPPORT
  (support/'EngineState.plist').write_bytes(plistlib.dumps({'agent_pid':77}))
  for name,pid in [('real',123),('unrelated',456)]:
   (support/'Statistics'/(name+'.plist')).write_bytes(plistlib.dumps({'worker_pid':pid,'updated':time.time()-100}))
  status=type('R',(),{'returncode':0,'stdout':plistlib.dumps({'services':[]})})()
  ps=type('R',(),{'returncode':0,'stdout':'77 1 111 0.1 00:20 /app/TunnelAgent\n123 77 2048 3.0 00:30 Python /app/gui_worker.py\n456 99 9999 90 00:30 Python /app/gui_worker.py\n'})()
  with patch.object(m.subprocess,'run',side_effect=lambda args,**kw:ps if args[0]=='/bin/ps'else status):m.read_state()
  resource=plistlib.loads((support/'TunnelResources.plist').read_bytes())
  self.assertEqual(resource['profiles']['real']['rss_kib'],2048)
  self.assertNotIn('unrelated',resource['profiles'])

 def test_names_override_status_without_changing_service_identity(self):
  (self.root/'Tools').mkdir();label=self.meta['label']
  (self.root/'Tools/Service-names.plist').write_bytes(plistlib.dumps({label:'Мой журнал'}))
  result=type('R',(),{'returncode':0,'stdout':plistlib.dumps({'services':[{'label':label,'pid':123,'loaded':True,'enabled':True,'last_exit':''}]})})()
  with patch.object(m.subprocess,'run',return_value=result):state=m.read_state()
  self.assertEqual(state['services'][0]['display_name'],'Мой журнал')
  self.assertEqual(state['services'][0]['label'],label);self.assertEqual(state['services'][0]['pid'],123)

 def test_restore_does_not_start_loaded_but_stopped_service(self):
  label='home.artemlab.voice-journal';path=self.root/'job.plist'
  job={'UserName':'testuser','RunAtLoad':True,'KeepAlive':True};calls=[]
  result=type('R',(),{'returncode':0,'stdout':plistlib.dumps({'ok':True})})()
  def launch(*args):
   calls.append(args);return type('R',(),{'returncode':0,'stdout':'"LastExitStatus" = 0;'})()
  with patch.object(control,'configure_installation'),patch.object(control,'USER','testuser'),patch.object(control,'HOME',self.root),patch.object(os,'geteuid',return_value=0),patch.object(control,'read_jobs',return_value={label:(path,job)}),patch.object(control,'launch',side_effect=launch),patch.object(control.subprocess,'run',return_value=result),patch.object(sys,'argv',['control','restore','journal','20261117T100000-000001Z']),contextlib.redirect_stdout(io.StringIO()):control.main()
  self.assertEqual(calls,[('list',label),('unload',str(path))])

 def test_sampler_publishes_complete_snapshot_and_failed_refresh_preserves_it(self):
  (self.root/'Tools').mkdir();rows=[dict(label=self.meta['label'],pid=101,loaded=True,enabled=True,cpu='1',rss_kib=20)]
  reply=type('R',(),{'returncode':0,'stdout':plistlib.dumps({'services':rows})})()
  with patch.object(m.subprocess,'run',return_value=reply):state=m.read_state(sample=True)
  path=self.root/'Tools/Service-state.plist';before=path.read_bytes()
  self.assertEqual(plistlib.loads(before),state);self.assertTrue(state['ok']);self.assertGreater(state['updated'],time.time()-5)
  self.assertEqual(path.stat().st_mode&0o777,0o600)
  with patch.object(m.subprocess,'run',return_value=type('R',(),{'returncode':1})()),self.assertRaises(ValueError):m.read_state()
  self.assertEqual(path.read_bytes(),before)

 def test_status_batches_process_queries_and_preserves_loaded_vs_stopped(self):
  from types import SimpleNamespace
  labels=['home.artemlab.a','home.artemlab.b','home.artemlab.c','home.artemlab.d']
  jobs={x:(self.root/(x+'.plist'),{'RunAtLoad':True})for x in labels}
  listing='PID Status Label\n101 0 '+labels[0]+'\n- 7 '+labels[1]+'\n102 0 '+labels[3]+'\n'
  output=io.BytesIO()
  with patch.object(control,'launch',return_value=SimpleNamespace(returncode=0,stdout=listing))as launch,patch.object(control,'call',return_value=SimpleNamespace(returncode=0,stdout='101 2048 1.2 00:40\n'))as ps,patch.object(control,'boot_policies',return_value={}),patch.object(control.sys,'stdout',SimpleNamespace(buffer=output)):
   control.status(jobs)
  launch.assert_called_once_with('list');ps.assert_called_once_with('/bin/ps','-p','101,102','-o','pid=,rss=,%cpu=,etime=')
  rows=plistlib.loads(output.getvalue())['services']
  self.assertEqual(rows[0]['rss_kib'],2048);self.assertEqual(rows[0]['pid'],101)
  self.assertTrue(rows[1]['loaded']);self.assertEqual(rows[1]['pid'],0);self.assertEqual(rows[1]['last_exit'],'7')
  self.assertFalse(rows[2]['loaded']);self.assertEqual(rows[2]['last_exit'],'')
  self.assertEqual(rows[3]['pid'],102);self.assertEqual(rows[3]['rss_kib'],0)
