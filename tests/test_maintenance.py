import contextlib,importlib.util,io,json,os,plistlib,sqlite3,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'mac-services'));sys.path.insert(0,str(BASE/'native'))
import maintenance as m
import backup
from collections import deque
spec=importlib.util.spec_from_file_location('control_v31',BASE/'mac-services/service-control.py');control=importlib.util.module_from_spec(spec);spec.loader.exec_module(control)
class Maintenance(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  for module,name in ((m,'ROOT'),(m.data,'ROOT'),(backup,'ROOT')):
   p=patch.object(module,name,self.root);p.start();self.addCleanup(p.stop)
  support=self.root/'support';(support/'Statistics').mkdir(parents=True)
  p=patch.object(m.data,'SUPPORT',support);p.start();self.addCleanup(p.stop)
  for name,value in (('_LAST_STATUS',{}),('_RESOURCE_SEGMENTS',{}),('_RESOURCES',deque(maxlen=120)),('_CPU_BASELINES',{}),
                     ('_ROLLUP_START',None),('_ROLLUP_RESOURCES',{}),('_ROLLUP_TRAFFIC',{}),
                     ('_TRAFFIC_BASELINES',{}),('_TRAFFIC_SEGMENTS',{}),('_LAST_RESOURCE_PRUNE',0)):
   p=patch.object(m,name,value);p.start();self.addCleanup(p.stop)
  p=patch.object(m.tunnel_readout,'RECENT',deque(maxlen=120));p.start();self.addCleanup(p.stop)
  self.meta={'kind':'journal','base':self.root/'Voice Journal','label':'home.artemlab.voice-journal','source':self.root/'Voice Journal/Source','job':{},'logs':[]}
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
 def test_period_filters_timestamps_and_labels_unknown_dates(self):
  log=self.root/'service.log';log.write_text('old line without date\n2001-01-01 00:00:00 old event\n'+m.datetime.now(m.data.TZ).strftime('%Y-%m-%d %H:%M:%S')+' current event\n')
  meta=dict(self.meta,logs=[{'path':str(log),'name':'test'}])
  with patch.object(m.data,'publications',return_value={'rows':[]}):r=m.logs(meta,{'hours':1})
  self.assertIn('current event',r['text']);self.assertNotIn('old event',r['text']);self.assertIn('[без даты] old line without date',r['text']);self.assertIn('без даты: 1',r['message'])
 def test_overview_reads_operational_metrics_without_application_database(self):
  ident='12345678-1234-4234-8234-123456789abc';support=m.data.SUPPORT;now=time.time()
  (support/'Profiles.plist').write_bytes(plistlib.dumps([{'id':ident,'adapter':'personal-apps','port':8787}]))
  samples=[]
  for t,session,n in[(now-100,1,100),(now-70,1,400),(now-40,2,10),(now-10,2,70)]:samples.append({'t':t,'since':session,'routes':{'j':{'local_port':8787,'bytes_in':n,'bytes_out':n*2,'connections':n,'active':0}}})
  (support/'Statistics'/(ident+'.history.jsonl')).write_text('\n'.join(json.dumps(x)for x in samples))
  (support/'Statistics'/(ident+'.plist')).write_bytes(plistlib.dumps({'updated':now,'routes':samples[-1]['routes']}))
  with patch.object(m,'health',return_value='ok'),patch.object(m.data,'database',side_effect=AssertionError('must not read application data')):r=m.overview(self.meta,{'hours':1})
  self.assertEqual(r['traffic']['bytes_in'],360);self.assertEqual(len(r['series']),2)
 def test_tunnel_rollups_skip_restarts_and_capture_aggregates_in_single_database(self):
  ident='12345678-1234-4234-8234-123456789abc'
  label=self.meta['label']
  for stamp,session,count in ((300,1,10),(330,1,12),(360,2,5),(390,2,6),(600,2,7)):
   m.collect_history(stamp,[(label,7,'x',count,2*count)],
                     {ident:[(stamp,session,8787,count,count*100,count*200)]})
  path=m.data.SUPPORT/'Telemetry.sqlite3'
  self.assertEqual(path.stat().st_mode&0o777,0o600)
  with sqlite3.connect(path)as db:
   self.assertEqual(db.execute('select sum(connections),sum(bytes_in) from traffic').fetchone(),(3,300))
   self.assertEqual(db.execute('select cpu_min,cpu_max,cpu_avg from resources').fetchone(),(5,12,8.25))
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
 def test_default_resource_sampling_is_read_only_without_gui(self):
  (self.root/'Tools').mkdir();rows=[dict(label=self.meta['label'],pid=101,loaded=True,enabled=True,cpu='12.5',rss_kib=51200,uptime='00:30')]
  result=type('Result',(),{'returncode':0,'stdout':plistlib.dumps({'services':rows})})()
  with patch.object(m.subprocess,'run',return_value=result),patch.object(m,'PERSIST_HISTORY',False):
   self.assertEqual(m.read_state(sample=True)['services'][0]['cpu'],'12.5')
  self.assertEqual(list((self.root/'Tools').iterdir()),[])
  self.assertEqual(list(m.data.SUPPORT.iterdir()),[m.data.SUPPORT/'Statistics'])

 def test_stale_traffic_does_not_hide_live_worker_resources(self):
  (self.root/'Tools').mkdir();support=m.data.SUPPORT
  (support/'EngineState.plist').write_bytes(plistlib.dumps({'agent_pid':999}))
  engine={'agent_pid':77,'profiles':{'real':{'worker_pid':123},'unrelated':{'worker_pid':456}}}
  status=type('R',(),{'returncode':0,'stdout':plistlib.dumps({'services':[],'tunnel_processes':{'77':{'pid':77,'ppid':1,'rss_kib':111},'123':{'pid':123,'ppid':77,'rss_kib':2048},'456':{'pid':456,'ppid':99,'rss_kib':9999}}})})()
  with patch.object(m.subprocess,'run',return_value=status),patch.object(m.data,'engine_status',return_value=engine):
   resource=m.read_state()['tunnel_resources']
  self.assertEqual(resource['profiles']['real']['rss_kib'],2048)
  self.assertNotIn('unrelated',resource['profiles'])
  self.assertFalse((support/'TunnelResources.plist').exists())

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
  with patch('service_accounts.registrations',return_value={}),patch.object(control,'configure_installation'),patch.object(control,'USER','testuser'),patch.object(control,'HOME',self.root),patch.object(os,'geteuid',return_value=0),patch.object(control,'read_jobs',return_value={label:(path,job)}),patch.object(control,'launch',side_effect=launch),patch.object(control.subprocess,'run',return_value=result),patch.object(sys,'argv',['control','restore','journal','20261117T100000-000001Z']),contextlib.redirect_stdout(io.StringIO()):control.main()
  self.assertEqual(calls,[('list',label),('unload',str(path))])

 def test_sampler_publishes_complete_snapshot_and_failed_refresh_preserves_it(self):
  (self.root/'Tools').mkdir();rows=[dict(label=self.meta['label'],pid=101,loaded=True,enabled=True,cpu='1',rss_kib=20)]
  reply=type('R',(),{'returncode':0,'stdout':plistlib.dumps({'services':rows})})()
  with patch.object(m.subprocess,'run',return_value=reply):state=m.read_state(sample=True)
  path=self.root/'Tools/Service-state.plist'
  self.assertFalse(path.exists())
  self.assertIs(m._LAST_STATUS,state);self.assertTrue(state['ok']);self.assertGreater(state['updated'],time.time()-5)
  with patch.object(m.subprocess,'run',return_value=type('R',(),{'returncode':1})()),self.assertRaises(ValueError):
   m.read_state(force=True)
  self.assertIs(m._LAST_STATUS,state)
  self.assertFalse(path.exists())

 def test_cpu_delta_uses_elapsed_cpu_time_and_rejects_reused_pid(self):
  previous={'pid':12,'started':100.,'cpu_ns':1_000_000_000}
  row={'pid':12,'started':100.,'cpu_ns':1_600_000_000,'cpu':'0'}
  m.apply_cpu_delta(row,previous,30);self.assertEqual(row['cpu'],'2.0')
  row.update(started=200.,cpu='0');m.apply_cpu_delta(row,previous,30);self.assertEqual(row['cpu'],'0')

 def test_manual_refresh_does_not_shorten_cpu_measurement_window(self):
  with patch.dict(m._CPU_BASELINES,{},clear=True):
   first={'job':{'pid':1,'started':1,'cpu_ns':1_000_000_000,'cpu':'0'}}
   m.measured_cpu(first,{},100,True,'test')
   manual={'job':dict(first['job'],cpu_ns=1_100_000_000)}
   m.measured_cpu(manual,first,100.1,False,'test')
   self.assertEqual(manual['job']['cpu'],'0')
   last={'job':dict(first['job'],cpu_ns=1_600_000_000)}
   m.measured_cpu(last,manual,130,True,'test');self.assertEqual(last['job']['cpu'],'2.0')
