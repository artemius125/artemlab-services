#!/opt/local/bin/python3.12
"""Isolated real launchd test. Never operates on production jobs."""
from pathlib import Path
import os,sys,subprocess,plistlib,uuid,time,shutil,socket
assert os.geteuid()==0
home=Path('/Users/artem');identity=str(uuid.uuid4());label='home.artemlab.user.'+identity
base=home/'Servers/Custom'/identity;pending=home/'Library/Application Support/ArtemLab ServiceDesk/Pending';pending.mkdir(parents=True,exist_ok=True);os.chown(pending,501,20);os.chmod(pending,0o700)
for p in(base,base/'Data',base/'Backups'):
 p.mkdir(parents=True,exist_ok=True);os.chown(p,501,20);os.chmod(p,0o700)
script=base/'test-server.py';script.write_text('import os,time\nfrom http.server import HTTPServer,BaseHTTPRequestHandler\nclass H(BaseHTTPRequestHandler):\n def do_GET(self):\n  self.send_response(200);self.end_headers();self.wfile.write(b"TEST")\n def log_message(self,*a):pass\nHTTPServer(("127.0.0.1",19091),H).serve_forever()\n');os.chown(script,501,20);os.chmod(script,0o600)
helper='/usr/local/libexec/artemlab-services';checks=[]
def call(action,target=label):
 r=subprocess.run([helper,action,target],capture_output=True,timeout=20)
 if r.returncode:raise RuntimeError('failed action '+action)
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
 value={'name':'Temporary launchd upgrade verification','program':str(script),'runtime':'python','working_dir':str(base),'port':19091,'autostart':False,'keepalive':True,'arguments':[]}
 path=pending/(identity+'.plist');path.write_bytes(plistlib.dumps(value));os.chown(path,501,20);os.chmod(path,0o600);call(action,identity);path.unlink(missing_ok=True)
try:
 request('create');s=wait_running();assert not s['enabled'];checks.append('create starts as artem without enabling boot')
 call('stop');assert not status()['loaded']and not status()['enabled'];checks.append('stop preserves boot policy')
 request('update');assert not status()['pid'];checks.append('saving a stopped service does not start it')
 call('autostart-on');assert status()['enabled']and not status()['pid'];checks.append('enabling next boot does not start current process')
 call('start');s=wait_running();pid=s['pid'];uid=subprocess.check_output(['/bin/ps','-p',str(pid),'-o','uid='],text=True).strip();assert uid=='501';checks.append('real service UID is 501')
 call('autostart-off');assert status()['pid']==pid and not status()['enabled'];checks.append('disabling next boot leaves current process running')
 call('stop');assert not status()['enabled'];call('start');s=wait_running();assert not s['enabled'];checks.append('manual start with boot disabled works')
 call('restart');wait_running();checks.append('restart works')
 call('remove');assert not Path('/Library/LaunchDaemons',label+'.plist').exists();assert script.exists();checks.append('remove stops and preserves source/data')
 print('\n'.join('PASS '+check for check in checks))
finally:
 if Path('/Library/LaunchDaemons',label+'.plist').exists():call('remove')
 (pending/(identity+'.plist')).unlink(missing_ok=True)
 shutil.rmtree(base)
