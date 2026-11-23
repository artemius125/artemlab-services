#!/opt/local/bin/python3.12
"""Isolated real launchd test. Never operates on production jobs."""
from pathlib import Path
import os,sys,subprocess,plistlib,uuid,time,shutil,socket,sqlite3,json
assert os.geteuid()==0
home=Path('/Users/artem');identity=str(uuid.uuid4());label='home.artemlab.user.'+identity
base=home/'Servers/Custom'/identity;pending=home/'Library/Application Support/ArtemLab ServiceDesk/Pending';pending.mkdir(parents=True,exist_ok=True);os.chown(pending,501,20);os.chmod(pending,0o700)
for p in(base,base/'Data',base/'Backups'):
 p.mkdir(parents=True,exist_ok=True);os.chown(p,501,20);os.chmod(p,0o700)
script=base/'test-server.py';script.write_text('import os,time\nfrom http.server import HTTPServer,BaseHTTPRequestHandler\nclass H(BaseHTTPRequestHandler):\n def do_GET(self):\n  self.send_response(200);self.end_headers();self.wfile.write(b"TEST")\n def log_message(self,*a):pass\nHTTPServer(("127.0.0.1",19091),H).serve_forever()\n');os.chown(script,501,20);os.chmod(script,0o600)
helper=sys.argv[1]if len(sys.argv)>1 else'/usr/local/libexec/artemlab-services';checks=[]
def call(action,target=label):
 r=subprocess.run([helper,action,target],capture_output=True,timeout=20)
 if r.returncode:raise RuntimeError('failed action '+action+': '+r.stderr.decode())
def status():
 r=subprocess.run([helper,'status'],capture_output=True,check=True);return next(x for x in plistlib.loads(r.stdout)['services']if x['label']==label)
def wait_running():
 for i in range(30):
  s=status()
  if s['pid']:
   try:
    with socket.create_connection(('127.0.0.1',19091),timeout=.5):return s
   except OSError:pass
  time.sleep(.2)
 raise RuntimeError('test process did not listen')
def request(action):
 value={'name':'Temporary launchd upgrade verification','program':str(script),'runtime':'python','working_dir':str(base),'port':19091,'autostart':False,'keepalive':True,'arguments':[],'environment':'FACTORY_CHECK=value with spaces','interpreter':'/opt/local/bin/python3.12'}
 path=pending/(identity+'.plist');path.write_bytes(plistlib.dumps(value));os.chown(path,501,20);os.chmod(path,0o600);call(action,identity);path.unlink(missing_ok=True)
try:
 request('create');s=wait_running();assert not s['enabled'];checks.append('create starts as artem without enabling boot')
 call('stop');assert not status()['loaded']and not status()['enabled'];checks.append('stop preserves boot policy')
 request('update');assert not status()['pid'];checks.append('saving a stopped service does not start it')
 call('autostart-on');assert status()['enabled']and not status()['pid'];checks.append('enabling next boot does not start current process')
 call('start');s=wait_running();pid=s['pid'];uid=subprocess.check_output(['/bin/ps','-p',str(pid),'-o','uid='],text=True).strip();assert uid=='501';checks.append('real service UID is 501');job=plistlib.loads(Path('/Library/LaunchDaemons',label+'.plist').read_bytes());assert 'FACTORY_CHECK'not in job['EnvironmentVariables'];assert(base/'Runtime.plist').stat().st_mode&0o777==0o600;checks.append('private runtime config; secrets absent from public launchd plist')
 call('autostart-off');assert status()['pid']==pid and not status()['enabled'];checks.append('disabling next boot leaves current process running')
 call('stop');assert not status()['enabled'];call('start');s=wait_running();assert not s['enabled'];checks.append('manual start with boot disabled works')
 call('restart');wait_running();checks.append('restart works')
 # Snapshot a new service through the same registry used by the application.
 fixture=base/'Data'/'Тест.sqlite3'
 with sqlite3.connect(fixture)as db:db.execute('CREATE TABLE sample(value TEXT)');db.execute('INSERT INTO sample VALUES(?)',('temporary',))
 os.chown(fixture,501,20);os.chmod(fixture,0o600)
 backup_script=Path(__file__).resolve().parents[1]/'backup.py'
 result=subprocess.run(['/usr/bin/sudo','-u','artem','-H','/opt/local/bin/python3.12','-I','-B',str(backup_script),'custom-'+identity],capture_output=True,timeout=30)
 assert result.returncode==0,'generic snapshot failed'
 snapshot=next((base/'Backups').glob('*/Состав.json'));assert json.loads(snapshot.read_text())['files'];checks.append('generic data backup discovers a new service and verifies SQLite')
 with sqlite3.connect(fixture)as db:db.execute("UPDATE sample SET value='changed'")
 result=subprocess.run([helper,'restore','custom-'+identity,snapshot.parent.name],capture_output=True,timeout=90)
 assert result.returncode==0,'generic restore failed'
 with sqlite3.connect(fixture)as db:assert db.execute('SELECT value FROM sample').fetchone()[0]=='temporary'
 wait_running();checks.append('generic restore preserves a safety backup and resumes the previously running service')
 call('remove');assert not Path('/Library/LaunchDaemons',label+'.plist').exists();assert not base.exists();checks.append('remove erases launchd registration, source, data and backups')
 base.mkdir(mode=0o700);os.chown(base,501,20)
 (base/'Data').mkdir(mode=0o700);os.chown(base/'Data',501,20)
 call('remove');call('remove');assert not base.exists();checks.append('remove erases retained data for an already unregistered service and is repeatable')
 print('\n'.join('PASS '+check for check in checks))
finally:
 if Path('/Library/LaunchDaemons',label+'.plist').exists():call('remove')
 (pending/(identity+'.plist')).unlink(missing_ok=True)
 state_file=home/'Servers/Tools/Backup-state.plist'
 if state_file.exists():
  try:
   os.seteuid(501);state=plistlib.loads(state_file.read_bytes());state.pop('custom-'+identity,None);temp=state_file.with_name('Backup-state-test-cleanup.plist');temp.write_bytes(plistlib.dumps(state));temp.chmod(0o600);os.replace(temp,state_file)
  finally:os.seteuid(0)
 if base.exists():shutil.rmtree(base)
