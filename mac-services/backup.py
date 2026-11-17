#!/opt/local/bin/python3.12
"""Online snapshots, one shared policy for automatic and manual copies."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
import os,sqlite3,shutil,sys,plistlib,fcntl,re,tempfile
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generic_backup
ROOT=Path.home()/'Servers'
APPS={'journal':('Voice Journal',['journal.sqlite3','journal.agent.sqlite3']),'tasks':('Task Tracker',['spisok.sqlite3'])}
def refresh_apps():
    # Only installed user services, not leftover folders after removal.
    for job in Path('/Library/LaunchDaemons').glob('home.artemlab.user.*.plist'):
        identity=job.stem.removeprefix('home.artemlab.user.')
        if not re.fullmatch(r'[0-9a-f-]{36}',identity):continue
        config=ROOT/'Custom'/identity/'Runtime.plist'
        if not config.exists():config=ROOT/'Custom'/identity/'Service.plist'
        if config.is_file()and not config.is_symlink():APPS['custom-'+identity]=('Custom/'+identity,[])
def data_directory(key):
    folder=ROOT/APPS[key][0]
    if key.startswith('custom-'):
        config_path=folder/'Runtime.plist'
        if not config_path.exists():config_path=folder/'Service.plist'
        config=plistlib.loads(config_path.read_bytes())
        return Path(config.get('data_directory')or folder/'Data')
    return folder/'Data'
def policy(key):
    default={'enabled':True,'interval_hours':24,'retention_days':0,'destination':str(ROOT/APPS[key][0]/'Backups')}
    try:default.update(plistlib.loads((ROOT/'Tools/Backup-policy.plist').read_bytes()).get(key,{}))
    except FileNotFoundError:pass
    return validate_policy(default)
def validate_policy(value):
    if type(value.get('enabled'))is not bool:raise ValueError('Неверный режим копирования.')
    if type(value.get('interval_hours'))is not int or value.get('interval_hours')not in(1,6,12,24,48,168):raise ValueError('Выберите частоту копирования.')
    if type(value.get('retention_days'))is not int or value.get('retention_days')not in(0,7,30,90,365):raise ValueError('Выберите срок хранения.')
    p=Path(value.get('destination',''))
    if not p.is_absolute()or p.is_symlink()or not p.parent.is_dir():raise ValueError('Выберите существующую родительскую папку для копий.')
    # Never permit retention to remove a working data/config/source tree.
    for folder,_ in APPS.values():
        for child in('Data','Config','Source'):
            protected=(data_directory(next(k for k,v in APPS.items()if v[0]==folder))if child=='Data'else ROOT/folder/child).resolve()
            if p.resolve()==protected or p.resolve().is_relative_to(protected):raise ValueError('Копии нельзя хранить внутри рабочих данных, настроек или исходников.')
    return {k:value[k]for k in('enabled','interval_hours','retention_days','destination')}
def save_policy(key,value):
    value=validate_policy(value);tools=ROOT/'Tools';tools.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (tools/'Backup.lock').open('a+b')as lock:
        os.chmod(tools/'Backup.lock',0o600);fcntl.flock(lock,fcntl.LOCK_EX)
        path=tools/'Backup-policy.plist'
        try:all_policies=plistlib.loads(path.read_bytes())
        except FileNotFoundError:all_policies={}
        all_policies[key]=value;atomic_plist(path,all_policies)
def atomic_plist(path,value):
    fd,pending=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb')as out:plistlib.dump(value,out)
        os.replace(pending,path)
    finally:
        if os.path.exists(pending):os.unlink(pending)

def backup(key):
    folder,names=APPS[key];base=ROOT/folder
    if names and not(base/'Data'/names[0]).is_file():raise FileNotFoundError('primary database is missing')
    dest=Path(policy(key)['destination']);dest.mkdir(parents=True,exist_ok=True,mode=0o700)
    destination=dest/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-%fZ');destination.mkdir(mode=0o700)
    if key.startswith('custom-'):
        generic_backup.snapshot(data_directory(key),destination)
    for name in names:
        source=base/'Data'/name
        if not source.exists():raise FileNotFoundError('required database is missing')
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True))as a,closing(sqlite3.connect(destination/name))as b:
            a.backup(b)
            if b.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('SQLite integrity check failed')
        os.chmod(destination/name,0o600)
    if(base/'Config').exists():shutil.copytree(base/'Config',destination/'Config')
    if(base/'Data/api-token').exists():shutil.copy2(base/'Data/api-token',destination/'api-token')
    atomic_plist(destination/'COMPLETE.plist',{'verified':True,'files':names,'application':key})
    print('BACKUP_OK',key,destination);return destination

def complete(key,path):
    try:
        if path.is_symlink()or(path/'COMPLETE.plist').is_symlink():return False
        m=plistlib.loads((path/'COMPLETE.plist').read_bytes());names=APPS[key][1]
        if not isinstance(m,dict)or m.get('application',key)!=key:return False
        if key.startswith('custom-')and not generic_backup.verify(path):return False
        return m.get('verified')is True and m.get('files')==names and all((path/n).is_file()and not(path/n).is_symlink()for n in names)
    except (OSError,ValueError):return False

def prune(key,current):
    days=policy(key)['retention_days']
    if not days:return
    # Only complete, explicitly tagged copies made by this version, after a new success.
    for p in current.parent.iterdir():
        if p==current or p.is_symlink()or not p.is_dir()or not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',p.name):continue
        try:
            m=plistlib.loads((p/'COMPLETE.plist').read_bytes())
            if m.get('application')==key and complete(key,p)and datetime.strptime(p.name,'%Y%m%dT%H%M%S-%fZ').replace(tzinfo=timezone.utc)<datetime.now(timezone.utc)-timedelta(days=days):shutil.rmtree(p)
        except (OSError,ValueError):continue

def main():
    refresh_apps();os.umask(0o077);tools=ROOT/'Tools';tools.mkdir(parents=True,exist_ok=True,mode=0o700);state_path=tools/'Backup-state.plist'
    with(tools/'Backup.lock').open('a+b')as lock:
        os.chmod(tools/'Backup.lock',0o600);fcntl.flock(lock,fcntl.LOCK_EX)
        try:state=plistlib.loads(state_path.read_bytes())
        except FileNotFoundError:state={}
        today=datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat();due=sys.argv[1:]==['--if-due'];keys=list(APPS)if due or len(sys.argv)==1 else[sys.argv[1]]
        failed=False
        for key in keys:
            try:
                cfg=policy(key);saved=state.get(key,{});previous=Path(saved.get('directory','/nonexistent'))
                try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(saved.get('success_utc',''))).total_seconds()
                except ValueError:age=float('inf')
                # Daily policies keep the existing calendar-day catch-up behavior.
                fresh=saved.get('date')==today if cfg['interval_hours']==24 else age<cfg['interval_hours']*3600
                if due and(not cfg['enabled']or(fresh and complete(key,previous)and previous.parent==Path(cfg['destination']))):continue
                destination=backup(key)
                state[key]={'date':today,'success_utc':datetime.now(timezone.utc).isoformat(),'directory':str(destination)}
                atomic_plist(state_path,state);prune(key,destination)
            except Exception:
                failed=True;saved=dict(state.get(key,{}));saved['error']='Не удалось создать копию. Проверьте папку назначения и свободное место.';saved['error_utc']=datetime.now(timezone.utc).isoformat();state[key]=saved;atomic_plist(state_path,state)
                if not due:raise
                print('BACKUP_FAILED',key,file=sys.stderr)
        if failed:raise RuntimeError('one or more backups failed')
if __name__=='__main__':main()
