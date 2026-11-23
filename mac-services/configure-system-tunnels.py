#!/opt/local/bin/python3.12 -I
"""Activate prelogin services after credential migration; preserve a root-only rollback.
Run as administrator. Does not change application servers or enable GUI autologin.
"""
import argparse
import os
from pathlib import Path
import plistlib
import pwd
import runpy
import subprocess
import stat
import time

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_state import atomic_write as atomic, restore_application, sync_directory
from service_logs import wrapped_job

CONFIG=Path('/Library/Application Support/ArtemLab/Installation.plist')
AGENT=Path('/Applications/Сервисы ArtemLab.app/Contents/Helpers/ArtemLab Tunnel Agent.app/Contents/MacOS/TunnelAgent')
LABELS=('home.artemlab.tunnel-agent','home.artemlab.resource-sampler')
RESUME = CONFIG.with_name('Resume-Once.plist')

# 5.4 keeps new samples in Telemetry.sqlite3. A WAL-mode archive creates
# sidecars even for mode=ro graph queries. Let SQLite checkpoint and retire them.
ARCHIVE_HISTORY = """
from contextlib import closing
from pathlib import Path
import sqlite3, sys
path = Path(sys.argv[1])
if path.is_file():
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=10)) as db:
        if db.execute('PRAGMA journal_mode').fetchone()[0] == 'wal':
            if db.execute('PRAGMA journal_mode=DELETE').fetchone()[0] != 'delete':
                raise RuntimeError('Could not finalize the legacy traffic archive')
"""

def run(*args,check=True):
    return subprocess.run(args,capture_output=True,timeout=20,check=check)

def aqua_process(user):
    for line in run('/bin/ps','-axo','pid=,uid=,comm=').stdout.decode('utf-8','replace').splitlines():
        parts=line.split(None,2)
        if len(parts)==3 and parts[1]==str(user.pw_uid) and parts[2].endswith('/Finder'):return parts[0]
    return None

def aqua(user,namespace,*args):
    if namespace:return run('/bin/launchctl','bsexec',namespace,'/usr/bin/sudo','-u',user.pw_name,'/bin/launchctl',*args,check=False)

def active_publications(user):
    probe = """
from pathlib import Path
import plistlib, sys
home = Path(sys.argv[1])
sys.path.insert(0, str(home/'Servers/Tools'))
import desk_data
state = desk_data.live_snapshot('Engine.sock', home/'Library/Application Support/CloudPub Desk')
sys.stdout.buffer.write(plistlib.dumps({
    identity: sum(bool(item.get('connected')) for item in desk_data.worker_status(row.get('worker_pid')).get('routes', {}).values())
    for identity, row in state.get('profiles', {}).items() if row.get('running')
}))
"""
    try:
        result = subprocess.run(
            ['/opt/local/bin/python3.12', '-IB', '-c', probe, user.pw_dir],
            user=user.pw_uid, group=user.pw_gid, extra_groups=[],
            env={'HOME': user.pw_dir, 'PATH': '/opt/local/bin:/usr/bin:/bin'},
            capture_output=True, check=True, timeout=5,
        )
        return plistlib.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError):
        return None


def wait_for_services(user, started):
    # Read the user-owned sockets/modules with ordinary service-account privileges.
    # A fresh reply and matching launchd PID exclude stale files or an old controller.
    probe = """
from pathlib import Path
import sys
home = Path(sys.argv[1])
sys.path.insert(0, str(home / 'Servers/Tools'))
import desk_data
support = home / 'Library/Application Support/CloudPub Desk'
engine = desk_data.engine_status(support)
status = desk_data.live_snapshot('Metrics.sock', support, {'action':'status'})
agent = next((row for row in status.get('services', [])
              if row.get('label') == 'home.artemlab.tunnel-agent'), {})
pid = engine.get('agent_pid', 0)
ok = (pid > 1 and pid == agent.get('pid') and status.get('ok')
      and status.get('updated', 0) >= float(sys.argv[2]))
sys.exit(0 if ok else 1)
"""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            result = subprocess.run(
                ['/opt/local/bin/python3.12', '-IB', '-c', probe, user.pw_dir, str(started)],
                user=user.pw_uid, group=user.pw_gid, extra_groups=[],
                env={'HOME': user.pw_dir, 'PATH': '/opt/local/bin:/usr/bin:/bin'},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
            )
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0:
            return
        time.sleep(.25)
    raise RuntimeError('Controller or metrics service did not answer a live status request')


def rollback_folder(folder):
    root = Path('/var/root/artemlab-security-backups').resolve(strict=True)
    directory = folder.resolve(strict=True)
    if directory.parent != root or directory.stat().st_uid != 0 or directory.stat().st_mode & 0o077:
        raise ValueError('Private root-owned installation rollback required')
    return directory


def activate(previous_install, *, record_recovery=None):
    previous_install=rollback_folder(previous_install)
    if previous_install.stat().st_uid!=0 or not(previous_install/'Сервисы ArtemLab.app').is_dir():raise ValueError('Root-owned installation rollback required')
    settings=plistlib.loads(CONFIG.read_bytes());user=pwd.getpwnam(settings['UserName']);home=Path(user.pw_dir)
    if user.pw_uid<500:raise ValueError('Regular service user required')
    # Signed probe reads System.keychain without UI and does not start a worker.
    run('/usr/bin/sudo','-u',user.pw_name,'-H',str(AGENT),'--check-credentials')
    namespace=aqua_process(user)
    previous_publications = active_publications(user)
    rollback=Path('/var/root/artemlab-security-backups')/('system-tunnels-'+str(time.time_ns()))
    rollback.mkdir(mode=0o700)
    atomic(rollback/'Installation.plist', CONFIG.read_bytes())
    support=home/'Library/Application Support/CloudPub Desk'
    installation_tools = runpy.run_path(str(Path(__file__).with_name('install-unified.py')))
    with installation_tools['file_owner'](user):
        profile_source = support/'Profiles.plist'
        profiles = profile_source.read_bytes() if profile_source.is_file() else plistlib.dumps([])
    atomic(rollback/'Profiles.plist', profiles, 0o600)
    old_agents=[]
    for label in (*LABELS,'home.artemlab.cloudpubdesk'):
        path=home/'Library/LaunchAgents'/(label+'.plist')
        with installation_tools['file_owner'](user):
            content = path.read_bytes() if path.is_file() else None
        if content is not None:
            atomic(rollback/(label+'.agent.plist'), content, 0o600)
            old_agents.append(label)
    atomic(rollback/'State.plist', plistlib.dumps({'user':user.pw_name,'agents':old_agents,'previous_install':str(previous_install),**({'publications': previous_publications} if previous_publications is not None else {})}))
    for label in LABELS:
        path=Path('/Library/LaunchDaemons')/(label+'.plist')
        if path.exists():atomic(rollback/(label+'.daemon.plist'), path.read_bytes())
    sync_directory(rollback.parent)
    if record_recovery is not None:
        record_recovery(rollback)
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
        subprocess.run(
            ['/opt/local/bin/python3.12', '-IB', '-c', ARCHIVE_HISTORY,
             str(support/'Statistics/History.sqlite3')],
            user=user.pw_uid, group=user.pw_gid, extra_groups=[], check=True, timeout=20,
        )
        migration = AGENT.parents[3]/'KeychainUpgrade'
        if migration.is_file():
            run(str(migration), 'profiles')
            run('/usr/bin/sudo','-u',user.pw_name,'-H',str(AGENT),'--check-credentials')
        settings['TunnelMode']='System';atomic(CONFIG,plistlib.dumps(settings),0o644)
        common={'UserName':user.pw_name,'RunAtLoad':True,'Umask':63,'EnvironmentVariables':{'HOME':str(home),'PATH':'/opt/local/bin:/usr/bin:/bin','LANG':'en_US.UTF-8'},'StandardOutPath':'/dev/null'}
        jobs=[dict(common,Label=LABELS[0],ProgramArguments=[str(AGENT)],KeepAlive=True,ThrottleInterval=15,ExitTimeOut=5,SessionCreate=True,StandardErrorPath=str(home/'Servers/Logs/tunnel-controller.log')),
              dict(common,Label=LABELS[1],ProgramArguments=['/opt/local/bin/python3.12','-I','-B',str(home/'Servers/Tools/maintenance.py'),'serve',''],KeepAlive=True,ThrottleInterval=10,ExitTimeOut=15,StandardErrorPath=str(home/'Servers/Logs/resource-sampler.log'))]
        log_root = home/'Servers/Logs'
        for job in jobs:
            directory = log_root/('Bounded-Tunnels' if job['Label'] == LABELS[0] else 'Bounded-Metrics')
            with installation_tools['file_owner'](user):
                directory.mkdir(mode=0o700, exist_ok=True)
                info = directory.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != user.pw_uid or info.st_mode & 0o077:
                    raise ValueError('Небезопасная папка журналов ArtemLab.')
        jobs = [wrapped_job(job, log_root/folder, home/'Servers/Tools')
                for job, folder in zip(jobs, ('Bounded-Tunnels', 'Bounded-Metrics'))]
        started=time.time()
        if previous_publications is not None:
            atomic(RESUME, plistlib.dumps({'created': started, 'profiles': sorted(previous_publications)}), 0o644)
        for job in jobs:
            path=Path('/Library/LaunchDaemons')/(job['Label']+'.plist')
            run('/bin/launchctl','unload',str(path),check=False)
            atomic(path,plistlib.dumps(job),0o644);run('/bin/launchctl','load','-w',str(path))
        wait_for_services(user, started)
        if previous_publications is not None:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                current = active_publications(user)
                if current is not None and current.keys() == previous_publications.keys() and all(
                    current[key] >= count for key, count in previous_publications.items()
                ):
                    break
                time.sleep(.5)
            else:
                raise RuntimeError('Previously active publications did not reconnect')
    except BaseException:
        RESUME.unlink(missing_ok=True)
        if record_recovery is None:
            restore(rollback)
        raise
    finally:
        RESUME.unlink(missing_ok=True)
    print('SYSTEM_TUNNELS_ACTIVE; ROLLBACK',rollback)

def restore(folder):
    folder=rollback_folder(folder)
    state=plistlib.loads((folder/'State.plist').read_bytes());user=pwd.getpwnam(state['user']);home=Path(user.pw_dir);namespace=aqua_process(user)
    for label in LABELS:
        path=Path('/Library/LaunchDaemons')/(label+'.plist');run('/bin/launchctl','unload',str(path),check=False)
        saved=folder/(label+'.daemon.plist')
        if saved.exists():atomic(path,saved.read_bytes(),0o644)
        else:path.unlink(missing_ok=True)
    install_snapshot = rollback_folder(Path(state['previous_install']))
    app = Path('/Applications/Сервисы ArtemLab.app')
    restore_application(app, install_snapshot, had_app=True)
    atomic(CONFIG,(folder/'Installation.plist').read_bytes(),0o644)
    content=(folder/'Profiles.plist').read_bytes()
    os.setegid(user.pw_gid);os.seteuid(user.pw_uid)
    try:atomic(home/'Library/Application Support/CloudPub Desk/Profiles.plist',content,0o600)
    finally:os.seteuid(0);os.setegid(0)
    manifest = install_snapshot / 'Installed-files.plist'
    if manifest.is_file():
        restore_files = runpy.run_path(str(Path(__file__).with_name('install-unified.py')))['restore_files']
        restore_files(install_snapshot, plistlib.loads(manifest.read_bytes()), user)
    # Reload only after restoring the matching application, config and profiles.
    previous_publications = state.get('publications')
    started = time.time()
    if previous_publications is not None:
        atomic(RESUME, plistlib.dumps({'created': started, 'profiles': sorted(previous_publications)}), 0o644)
    try:
        for label in LABELS:
            if (folder/(label+'.daemon.plist')).exists():
                run('/bin/launchctl','load','-w',str(Path('/Library/LaunchDaemons')/(label+'.plist')))
        if all((folder/(label+'.daemon.plist')).exists() for label in LABELS):
            wait_for_services(user, started)
    finally:
        RESUME.unlink(missing_ok=True)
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
