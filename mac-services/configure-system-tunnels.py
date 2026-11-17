#!/opt/local/bin/python3.12 -I
"""Activate prelogin services after credential migration; preserve a root-only rollback.
Run as administrator. Does not change application servers or enable GUI autologin.
"""
import argparse
import os
from pathlib import Path
import plistlib
import pwd
import shutil
import subprocess
import tempfile
import time

CONFIG=Path('/Library/Application Support/ArtemLab/Installation.plist')
AGENT=Path('/Applications/Сервисы ArtemLab.app/Contents/Helpers/ArtemLab Tunnel Agent.app/Contents/MacOS/TunnelAgent')
LABELS=('home.artemlab.tunnel-agent','home.artemlab.resource-sampler')

def run(*args,check=True):
    return subprocess.run(args,capture_output=True,timeout=20,check=check)

def atomic(path,data,mode=0o644):
    fd,name=tempfile.mkstemp(prefix='.artemlab-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb')as f:f.write(data)
        os.chmod(name,mode);os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def aqua_process(user):
    for line in run('/bin/ps','-axo','pid=,uid=,comm=').stdout.decode('utf-8','replace').splitlines():
        parts=line.split(None,2)
        if len(parts)==3 and parts[1]==str(user.pw_uid) and parts[2].endswith('/Finder'):return parts[0]
    return None

def aqua(user,namespace,*args):
    if namespace:return run('/bin/launchctl','bsexec',namespace,'/usr/bin/sudo','-u',user.pw_name,'/bin/launchctl',*args,check=False)

def activate(previous_install):
    previous_install=previous_install.resolve()
    if previous_install.stat().st_uid!=0 or not(previous_install/'Сервисы ArtemLab.app').is_dir():raise ValueError('Root-owned installation rollback required')
    settings=plistlib.loads(CONFIG.read_bytes());user=pwd.getpwnam(settings['UserName']);home=Path(user.pw_dir)
    if user.pw_uid<500:raise ValueError('Regular service user required')
    # Signed probe reads System.keychain without UI and does not start a worker.
    run('/usr/bin/sudo','-u',user.pw_name,'-H',str(AGENT),'--check-credentials')
    namespace=aqua_process(user)
    rollback=Path('/var/root/artemlab-security-backups')/('system-tunnels-'+str(time.time_ns()))
    rollback.mkdir(mode=0o700)
    shutil.copy2(CONFIG,rollback/'Installation.plist')
    support=home/'Library/Application Support/CloudPub Desk'
    shutil.copy2(support/'Profiles.plist',rollback/'Profiles.plist')
    old_agents=[]
    for label in (*LABELS,'home.artemlab.cloudpubdesk'):
        path=home/'Library/LaunchAgents'/(label+'.plist')
        if path.exists():shutil.copy2(path,rollback/(label+'.agent.plist'));old_agents.append(label)
    (rollback/'State.plist').write_bytes(plistlib.dumps({'user':user.pw_name,'agents':old_agents,'previous_install':str(previous_install)}))
    for label in LABELS:
        path=Path('/Library/LaunchDaemons')/(label+'.plist')
        if path.exists():shutil.copy2(path,rollback/(label+'.daemon.plist'))
    try:
        for label in old_agents:
            path=home/'Library/LaunchAgents'/(label+'.plist')
            aqua(user,namespace,'unload','-w','-S','Aqua',str(path))
            path.rename(path.with_suffix('.plist.disabled-system'))
        # Updates of an existing system installation must stop that controller too.
        for label in LABELS:
            path=Path('/Library/LaunchDaemons')/(label+'.plist')
            if path.exists():run('/bin/launchctl','unload',str(path),check=False)
        # Removing the old jobs must finish before a new controller can connect.
        for _ in range(60):
            processes=run('/bin/ps','-axo','comm=').stdout.decode('utf-8','replace').splitlines()
            if not any(p.endswith('/TunnelAgent') for p in processes):break
            time.sleep(.2)
        else:raise RuntimeError('Old controller still running')
        settings['TunnelMode']='System';atomic(CONFIG,plistlib.dumps(settings))
        common={'UserName':user.pw_name,'RunAtLoad':True,'Umask':63,'EnvironmentVariables':{'HOME':str(home),'PATH':'/opt/local/bin:/usr/bin:/bin','LANG':'en_US.UTF-8'},'StandardOutPath':'/dev/null'}
        jobs=[dict(common,Label=LABELS[0],ProgramArguments=[str(AGENT)],KeepAlive=True,ThrottleInterval=15,ExitTimeOut=5,SessionCreate=True,StandardErrorPath=str(home/'Servers/Logs/tunnel-controller.log')),
              dict(common,Label=LABELS[1],ProgramArguments=['/opt/local/bin/python3.12','-I','-B',str(home/'Servers/Tools/maintenance.py'),'serve',''],KeepAlive=True,ThrottleInterval=10,ExitTimeOut=15,StandardErrorPath=str(home/'Servers/Logs/resource-sampler.log'))]
        started=time.time()
        for job in jobs:
            path=Path('/Library/LaunchDaemons')/(job['Label']+'.plist')
            run('/bin/launchctl','unload',str(path),check=False)
            atomic(path,plistlib.dumps(job));run('/bin/launchctl','load','-w',str(path))
        for _ in range(60):
            try:state=plistlib.loads((support/'EngineState.plist').read_bytes())
            except (OSError,ValueError):state={}
            try:metrics=plistlib.loads((home/'Servers/Tools/Service-state.plist').read_bytes())
            except (OSError,ValueError):metrics={}
            if state.get('updated',0)>started and state.get('agent_pid',0)>1 and metrics.get('updated',0)>started and (support/'Metrics.sock').is_socket():break
            time.sleep(.25)
        else:raise RuntimeError('System controller did not publish a fresh heartbeat')
    except BaseException:
        restore(rollback);raise
    print('SYSTEM_TUNNELS_ACTIVE; ROLLBACK',rollback)

def restore(folder):
    state=plistlib.loads((folder/'State.plist').read_bytes());user=pwd.getpwnam(state['user']);home=Path(user.pw_dir);namespace=aqua_process(user)
    for label in LABELS:
        path=Path('/Library/LaunchDaemons')/(label+'.plist');run('/bin/launchctl','unload',str(path),check=False)
        saved=folder/(label+'.daemon.plist')
        if saved.exists():atomic(path,saved.read_bytes())
        else:path.unlink(missing_ok=True)
    previous=Path(state['previous_install'])/'Сервисы ArtemLab.app'
    app=Path('/Applications/Сервисы ArtemLab.app')
    failed=folder/'failed-system-build.app'
    if app.exists():app.rename(failed)
    shutil.copytree(previous,app,symlinks=True)
    atomic(CONFIG,(folder/'Installation.plist').read_bytes())
    content=(folder/'Profiles.plist').read_bytes()
    os.setegid(user.pw_gid);os.seteuid(user.pw_uid)
    try:atomic(home/'Library/Application Support/CloudPub Desk/Profiles.plist',content,0o600)
    finally:os.seteuid(0);os.setegid(0)
    # Reload only after restoring the matching application, config and profiles.
    for label in LABELS:
        if (folder/(label+'.daemon.plist')).exists():
            run('/bin/launchctl','load','-w',str(Path('/Library/LaunchDaemons')/(label+'.plist')))
    # No credentials are removed: legacy login.keychain entries remain available.
    for label in state['agents']:
        path=home/'Library/LaunchAgents'/(label+'.plist')
        content=(folder/(label+'.agent.plist')).read_bytes()
        os.setegid(user.pw_gid);os.seteuid(user.pw_uid)
        try:atomic(path,content,0o600)
        finally:os.seteuid(0);os.setegid(0)
        aqua(user,namespace,'load','-w','-S','Aqua',str(path))
    print('PREVIOUS_APP_AND_LAUNCH_CONFIGURATION_RESTORED')

if __name__=='__main__':
    if os.geteuid()!=0:raise SystemExit('Administrator required')
    parser=argparse.ArgumentParser();parser.add_argument('--rollback',type=Path);parser.add_argument('--previous-install',type=Path);args=parser.parse_args()
    if args.rollback:restore(args.rollback)
    elif args.previous_install:activate(args.previous_install)
    else:parser.error('--previous-install is required for activation')
