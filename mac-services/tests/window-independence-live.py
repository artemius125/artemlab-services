#!/opt/local/bin/python3.12
"""Read-only service check: closes/reopens the panel and observes sampling.
Requires the unified application and its launchd jobs to be installed.
"""
from pathlib import Path
import subprocess,time,plistlib,sqlite3,json,os
home=Path.home();support=home/'Library/Application Support/CloudPub Desk';dbpath=home/'Servers/Tools/Service-resources.sqlite3'
def snapshot():
 engine=plistlib.loads((support/'EngineState.plist').read_bytes());workers={p.stem:plistlib.loads(p.read_bytes()).get('worker_pid')for p in(support/'Statistics').glob('*.plist')if plistlib.loads(p.read_bytes()).get('routes')}
 with sqlite3.connect('file:'+str(dbpath)+'?mode=ro',uri=True)as db:sample=db.execute('SELECT max(t) FROM resources').fetchone()[0]
 return engine['agent_pid'],workers,sample
before=snapshot();start=time.monotonic();subprocess.run(['/usr/bin/osascript','-e','tell application id "home.artemlab.ServiceDesk" to quit'],capture_output=True,timeout=6,check=True)
quit_seconds=round(time.monotonic()-start,3);print('PANEL_QUIT_SECONDS',quit_seconds,flush=True)
for i in range(120):
 after=snapshot()
 if after[2]>before[2]+25:
  print('RESOURCE_HISTORY_ADVANCED_WITH_PANEL_CLOSED',round(after[2]-before[2],1),flush=True);break
 time.sleep(.5)
else:raise RuntimeError('sampler did not advance independently')
assert before[:2]==after[:2]
print('AGENT_AND_WORKER_PIDS_UNCHANGED',after[:2],flush=True)
processes=subprocess.check_output(['/bin/ps','-axo','command='],text=True,errors='replace');assert not any(line.startswith('/Applications/')and'/Contents/MacOS/MacServers'in line for line in processes.splitlines())
engine=plistlib.loads((support/'EngineState.plist').read_bytes());assert time.time()-engine['updated']<8
report={'panel_quit_seconds':quit_seconds,'observation_seconds':round(time.monotonic()-start,3),'agent_pid_preserved':before[0]==after[0],'worker_pids_preserved':before[1]==after[1],'sampling_advanced_seconds':after[2]-before[2],'no_panel_process':True}
(home/'Developer/ArtemLab-unified-4/independence.json').write_text(json.dumps(report,indent=2))
subprocess.run(['/usr/bin/open','-a','/Applications/Сервисы ArtemLab.app'],check=True)
