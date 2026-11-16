#!/opt/local/bin/python3.12
"""After preauthorization, migrate user LaunchAgents without duplicate tunnels.
Run as artem: activate-unified.py SOURCE_ROOT. Does not alter server daemons.
"""
from pathlib import Path
import os,subprocess,time,plistlib,signal,tempfile,json,sys
home=Path.home();base=Path(sys.argv[1]).resolve();support=home/'Library/Application Support/CloudPub Desk'
if subprocess.run(['/bin/launchctl','list','home.artemlab.tunnel-agent'],capture_output=True).returncode==0:
 print('Unified agent is already active; no migration performed.');raise SystemExit(0)
for name in('ControlAuthorization.plist','AgentAuthorization.plist'):assert plistlib.loads((support/name).read_bytes())['ready'] is True
profiles=plistlib.loads((support/'Profiles.plist').read_bytes());before=[{k:p.get(k)for k in('id','credentialID','adapter','port','autoResume','disabledRoutes')}for p in profiles]
processes=[]
for line in subprocess.check_output(['/bin/ps','-axo','pid=,ppid=,command='],text=True,errors='replace').splitlines():
 p=line.strip().split(None,2)
 if len(p)==3:processes.append((int(p[0]),int(p[1]),p[2]))
parents=[pid for pid,ppid,cmd in processes if cmd.startswith('/Applications/CloudPub Desk.app/Contents/MacOS/CloudPubDesk')]
workers=[pid for pid,ppid,cmd in processes if ppid in parents and'gui_worker.py'in cmd]
if parents:subprocess.run(['/usr/bin/osascript','-e','tell application "CloudPub Desk" to quit'],capture_output=True,timeout=8,check=True)
for i in range(50):
 live=[]
 for pid in workers:
  try:os.kill(pid,0);live.append(pid)
  except ProcessLookupError:pass
 if not live:break
 time.sleep(.2)
else:raise RuntimeError('legacy workers still running; stopped before creating duplicate agents')
launch=home/'Library/LaunchAgents';old=launch/'home.artemlab.cloudpubdesk.plist'
if old.exists():
 subprocess.run(['/bin/launchctl','remove','home.artemlab.cloudpubdesk'],capture_output=True);old.rename(old.with_suffix('.plist.disabled-by-unification'))
for source,name in[(base/'native/home.artemlab.tunnel-agent.plist','home.artemlab.tunnel-agent.plist'),(base/'mac-services/home.artemlab.resource-sampler.plist','home.artemlab.resource-sampler.plist')]:
 target=launch/name;pending=launch/(name+'.pending');pending.write_bytes(source.read_bytes());pending.chmod(0o600);os.replace(pending,target);subprocess.run(['/bin/launchctl','load','-S','Aqua',str(target)],check=True)
for pid,ppid,cmd in processes:
 if cmd.startswith('/Applications/')and'/Contents/MacOS/MacServers'in cmd:
  try:os.kill(pid,signal.SIGTERM)
  except ProcessLookupError:pass
subprocess.run(['/usr/bin/open','-a','/Applications/Сервисы ArtemLab.app'],check=True)
(base/'profiles-before-cutover.json').write_text(json.dumps(before,indent=2));os.chmod(base/'profiles-before-cutover.json',0o600)
print('CUTOVER_COMPLETE_ONE_AGENT_AND_INDEPENDENT_RESOURCE_SAMPLER')
