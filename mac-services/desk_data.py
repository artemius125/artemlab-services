#!/opt/local/bin/python3.12
"""Shared service metadata, credential redaction and verified data restore.
Application content browsing belongs to the applications, not this control panel.
"""
from pathlib import Path
from contextlib import closing
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import hashlib,json,os,plistlib,re,sqlite3,sys,uuid,shutil,fcntl
sys.path.insert(0,str(Path(__file__).resolve().parent))
from service_catalog import APPLICATIONS, LABELS, PORTS, URLS

ROOT=Path.home()/'Servers'
JOBS=Path('/Library/LaunchDaemons')
SUPPORT=Path.home()/'Library/Application Support/CloudPub Desk'
VAULT=Path.home()/'Library/Application Support/ArtemLab/RepoVault'
VAULT_COPIES=Path('/Shared Items/Backups/GitHub')
TZ=ZoneInfo('Europe/Moscow')
APPS = {label: (app['id'],app['folder'],app['databases'][0]) for label,app in APPLICATIONS.items()}
def read_plist(path,maximum=2_000_000):
    with open(path,'rb')as f:
        data=f.read(maximum+1)
    if len(data)>maximum:raise ValueError('Файл слишком большой.')
    return plistlib.loads(data)
def live_snapshot(name, support=SUPPORT, request=None, timeout=.35):
    import socket
    import stat
    import struct

    path = support / name
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Unsafe statistics socket')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(path))
        if request is not None:
            encoded = plistlib.dumps(request, fmt=plistlib.FMT_BINARY)
            client.sendall(struct.pack('!I', len(encoded)) + encoded)
        with client.makefile('rb') as stream:
            head = stream.read(4)
            if len(head) != 4:
                raise ValueError('Incomplete statistics reply')
            length, = struct.unpack('!I', head)
            if not 0 < length <= 2_000_000:
                raise ValueError('Statistics reply exceeds limit')
            result = plistlib.loads(stream.read(length))
            if not isinstance(result, dict):
                raise ValueError('Invalid statistics reply')
            return result


def engine_status(support=SUPPORT):
    try:
        return live_snapshot('Engine.sock', support)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def worker_status(pid, support=SUPPORT):
    if type(pid) is not int or pid <= 0:
        return {}
    try:
        result = live_snapshot(f'W{pid}.sock', support)
        return result if result.get('worker_pid') == pid else {}
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def service_display_name(label,fallback):
    try:names=read_plist(ROOT/'Tools/Service-names.plist')
    except (OSError,ValueError):names={}
    name=names.get(label)if isinstance(names,dict)else None
    return name if isinstance(name,str)and name else fallback

def metadata(label):
    if not re.fullmatch(r'home\.artemlab\.[a-z0-9.-]{1,80}',label):raise ValueError('Неизвестная служба.')
    job=JOBS/(label+'.plist')
    d=read_plist(job)if job.exists()else{}
    if label in APPS:
        kind,folder,db=APPS[label];base=ROOT/folder if folder else VAULT
        source=base/'Source'if folder else Path('/Shared Items/Projects/RepoVault')
        database=base/'Data'/db if folder else VAULT/db
    elif label.startswith('home.artemlab.user.'):
        identity=label.removeprefix('home.artemlab.user.');uuid.UUID(identity)
        kind='custom';base=ROOT/'Custom'/identity;source=base/'Source';database=None
    else:
        kind='system';base=ROOT/'Tools';source=Path(d.get('WorkingDirectory')or'/usr/local/libexec');database=None
    logs=[]
    streams = d.get('EnvironmentVariables', {}).get('ARTEMLAB_LOG_DIRECTORY')
    if streams:
        for filename, name in (('stdout.log', 'Основной журнал'), ('stderr.log', 'Ошибки')):
            logs.append({'name':name, 'path':str(Path(streams)/filename)})
    for key, name in (('ARTEMLAB_PREVIOUS_STDOUT', 'Прежний основной журнал'),
                      ('ARTEMLAB_PREVIOUS_STDERR', 'Прежний журнал ошибок')):
        path = d.get('EnvironmentVariables', {}).get(key)
        if path and Path(path).is_absolute() and not any(row['path'] == path for row in logs):
            logs.append({'name': name, 'path': path})
    for key,name in [('StandardOutPath','Основной журнал'),('StandardErrorPath','Ошибки')]:
        path=d.get(key)
        if path and path != '/dev/null' and path not in[x['path']for x in logs]:logs.append({'name':name,'path':path})
    return {'kind':kind,'base':base,'source':source,'db':database,'logs':logs,'job':d,'label':label}
def database(path):
    db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True,timeout=3);db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON');return db
def fmt(value):
    if not value:return '—'
    if len(str(value))==10:
        try:return datetime.fromisoformat(str(value)).strftime('%d.%m.%Y')
        except ValueError:pass
    try:return datetime.fromisoformat(str(value).replace('Z','+00:00')).astimezone(TZ).strftime('%d.%m.%Y %H:%M')
    except (ValueError,TypeError):return str(value)

def backup_path(meta,name):
    if meta['kind']not in('journal','tasks')or not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',str(name)):raise ValueError('Неверная копия.')
    sys.path.insert(0,str(Path(__file__).resolve().parent));import backup as backup_module
    backup_module.ROOT=ROOT
    return backup_module.find_snapshot(meta['kind'], name)
def verify_backup(meta,params):
    folder=backup_path(meta,params.get('snapshot',''));files=APPLICATIONS[LABELS[meta['kind']]]['databases']
    counts=[]
    for name in files:
        path=folder/name
        if not path.is_file()or path.is_symlink():raise ValueError('Не все базы присутствуют в копии.')
        with closing(database(path))as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('SQLite обнаружил повреждение копии.')
            table='entries'if name=='journal.sqlite3'else'notes'if name=='journal.agent.sqlite3'else'tasks'
            count=db.execute('SELECT count(*) FROM '+table).fetchone()[0]
        counts.append(name+': '+str(count)+' записей')
    return {'message':'Все базы целы.\n'+'\n'.join(counts),'complete':True}
def known_secrets():
    result=[]
    for p in[ROOT/'Voice Journal/Data/api-token',ROOT/'Task Tracker/Config/token',VAULT/'github-token',VAULT/'web-secret']:
        try:
            s=p.read_text().strip()
            if 8<=len(s)<=4096:result.append(s)
        except OSError:pass
    try:
        with closing(database(ROOT/'Task Tracker/Data/spisok.sqlite3'))as db:
            for r in db.execute("SELECT value FROM settings WHERE key IN ('ai','journal')"):
                value=json.loads(r[0])
                for key in('key','token'):
                    if isinstance(value.get(key),str)and len(value[key])>=8:result.append(value[key])
    except (OSError,sqlite3.Error,ValueError):pass
    return result
def redact(text):
    for value in known_secrets():text=text.replace(value,'[скрыто]')
    text=re.sub(r'(?i)\b((?:Basic|Bearer)\s+)[A-Za-z0-9._~+/=-]+',r'\1[скрыто]',text)
    text=re.sub(r'(?i)(https?://)[^/\s@]+@',r'\1[скрыто]@',text)
    text=re.sub(r'(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----','[скрыто]',text)
    text=re.sub(r'''(?ix)((?:password|passwd|api[_-]?key|access[_-]?token|token|secret|authorization)["']?\s*[:=]\s*["']?)([^\s,"'};]+)''',r'\1[скрыто]',text)
    text=re.sub(r'gh[pousr]_[A-Za-z0-9_]{15,}|github_pat_[A-Za-z0-9_]{15,}','[скрыто]',text)
    return text

def publications(meta,params):
    try:profiles=read_plist(SUPPORT/'Profiles.plist')
    except FileNotFoundError:profiles=[]
    try:urls=read_plist(SUPPORT/'CurrentURLs.plist')
    except FileNotFoundError:urls={}
    states=engine_status(SUPPORT).get('profiles',{})
    kind=meta['kind'];rows=[]
    port=PORTS.get(kind,int(meta['job'].get('EnvironmentVariables',{}).get('ARTEMLAB_SERVICE_PORT',0)))
    for p in profiles:
        adapter=p.get('adapter');matches=adapter=='personal-apps'and kind in('journal','tasks')or adapter=='repovault'and kind=='vault'or not adapter and (p.get('serviceLabel')==meta['job'].get('Label') if p.get('serviceLabel') else p.get('port')==port and port>0)
        if not matches:continue
        route_guid='1a084e3a-3220-4e57-a617-08bc793a3cfd'if kind=='journal'else'c3a3beee-1c80-4907-a729-72ff858d54da'if kind=='tasks'else''
        if adapter=='personal-apps'and route_guid in p.get('removedRoutes',[]):continue
        identity=p['id']
        st=worker_status(states.get(identity,{}).get('worker_pid'),SUPPORT)
        live=any(r.get('connected') for r in st.get('routes',{}).values() if r.get('local_port')==port)
        url=(URLS.get(kind,'') if adapter=='personal-apps' else urls.get(identity,'') or (URLS.get(kind,'') if adapter=='repovault' else ''));state=states.get(identity,{})
        status='Подключено'if live else state.get('status','Отключено')
        if adapter=='personal-apps'and not live:status='Отключено'if('1a084e3a-3220-4e57-a617-08bc793a3cfd'if kind=='journal'else'c3a3beee-1c80-4907-a729-72ff858d54da')in p.get('disabledRoutes',[])else'Соединение ещё не установлено'
        rows.append({'id':identity,'profile_id':identity,'title':service_display_name(meta['label'],meta['job'].get('Comment',p.get('name','Публикация'))),'url':url,'date':status,'status':'Собственный вход приложения'if p.get('applicationAuth')else'Публичный доступ'if p.get('public')else'Вход CloudPub','automatic':p.get('routeAutomatic',{}).get(route_guid,p.get('autoResume',bool(adapter)) and route_guid not in p.get('disabledRoutes',[])) if adapter=='personal-apps' else p.get('autoResume',bool(adapter)),'connected':live,'port':port,'adapter':adapter or'','route_guid':('1a084e3a-3220-4e57-a617-08bc793a3cfd'if kind=='journal'else'c3a3beee-1c80-4907-a729-72ff858d54da'if kind=='tasks'else'')})
    return {'rows':rows,'message':'Адреса доступны, когда Mac включён и CloudPub подключён.','port':port}
def restore_data(meta,params):
    if meta['kind']=='custom':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import backup as backup_module
        import contextlib,io
        key='custom-'+meta['label'].removeprefix('home.artemlab.user.')
        identity=params.get('snapshot','')
        if not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',identity):raise ValueError('Неверная копия.')
        backup_module.ROOT=ROOT;backup_module.refresh_apps()
        tools=ROOT/'Tools'
        with(tools/'Backup.lock').open('a+b')as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            source=backup_module.find_snapshot(key,identity)
            with contextlib.redirect_stdout(io.StringIO()):safety=backup_module.backup(key)
            from service_accounts import runtime_account, restore_data_access
            import pwd
            operator = pwd.getpwuid(os.getuid()).pw_name
            role = runtime_account(meta['label'], operator)
            prepare = (lambda staged: restore_data_access(staged, role.pw_name)) if role else None
            backup_module.generic_backup.restore(source, backup_module.data_directory(key),
                                                  prepare=prepare)
        return {'message':'Папка данных восстановлена; предварительная копия сохранена.','safety_backup':safety.name}

    # The privileged helper stops only the chosen launchd job, then runs this as artem.
    # This function never changes services or credentials.
    if meta['kind']not in('journal','tasks'):raise ValueError('Нет поддерживаемого формата восстановления.')
    files=APPLICATIONS[LABELS[meta['kind']]]['databases']
    tools=ROOT/'Tools';tools.mkdir(parents=True,exist_ok=True,mode=0o700)
    sys.path.insert(0,str(Path(__file__).resolve().parent));import backup as backup_module
    previous_root=backup_module.ROOT;backup_module.ROOT=ROOT
    with (tools/'Backup.lock').open('a+b')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        import contextlib,io
        verify_backup(meta,params)
        folder=backup_path(meta,params.get('snapshot',''))
        with contextlib.redirect_stdout(io.StringIO()):safety=backup_module.backup(meta['kind'])
        staging=meta['base']/'Data'/('.restore-'+str(uuid.uuid4()));staging.mkdir(mode=0o700)
        replaced=[]
        mirror=meta['base']/'Data'/'entries'
        mirror_archive=mirror.with_name('.entries-before-restore-'+str(uuid.uuid4()))
        archived_mirror=False
        active_credentials = []
        if meta['kind'] == 'tasks':
            with closing(database(meta['base']/'Data/spisok.sqlite3')) as live:
                active_credentials = backup_module.generic_backup.task_credentials(live)
        try:
            for name in files:
                shutil.copyfile(folder/name,staging/name);os.chmod(staging/name,0o600)
            if meta['kind'] == 'tasks':
                backup_module.generic_backup.set_task_credentials(staging/'spisok.sqlite3', active_credentials)
            if meta['kind']=='journal':
                with closing(sqlite3.connect(staging/'journal.sqlite3'))as db, db:
                    pending=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='markdown_pending'").fetchone()
                    if pending:
                        db.execute('INSERT OR IGNORE INTO markdown_pending SELECT id FROM entries')
            for name in files:
                with closing(database(staging/name))as check:
                    if check.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Проверка подготовленных файлов не пройдена.')
            for name in files:
                destination=meta['base']/'Data'/name
                replaced.append(name)
                for suffix in('-wal','-shm','-journal'):Path(str(destination)+suffix).unlink(missing_ok=True)
                os.replace(staging/name,destination)
            if meta['kind']=='journal' and (mirror.exists() or mirror.is_symlink()):
                mirror.rename(mirror_archive)
                archived_mirror=True
        except Exception:
            if archived_mirror:
                mirror_archive.rename(mirror)
            for name in replaced:
                rollback=staging/(name+'.rollback');shutil.copyfile(safety/name,rollback)
                if meta['kind'] == 'tasks':
                    backup_module.generic_backup.set_task_credentials(rollback, active_credentials)
                os.replace(rollback,meta['base']/'Data'/name)
            raise
        finally:
            shutil.rmtree(staging,ignore_errors=True);backup_module.ROOT=previous_root
    return {'message':'Данные восстановлены. Предварительная копия: '+safety.name,'safety_backup':safety.name}
def main():
    os.umask(0o077)
    if len(sys.argv)!=3:raise ValueError('Неверный запрос.')
    action,label=sys.argv[1:];raw=sys.stdin.buffer.read(32769)
    if len(raw)>32768:raise ValueError('Слишком большой запрос.')
    params=plistlib.loads(raw)if raw else{}
    if not isinstance(params,dict):raise ValueError('Неверные параметры.')
    if action!='restore-data':raise ValueError('Неизвестное действие.')
    result=restore_data(metadata(label),params)
    result['ok']=True
    sys.stdout.buffer.write(plistlib.dumps(result,fmt=plistlib.FMT_BINARY))
if __name__=='__main__':
    try:main()
    except Exception as e:
        message=str(e)if isinstance(e,ValueError)else'Не удалось прочитать данные. Проверьте доступность файлов службы.'
        sys.stdout.buffer.write(plistlib.dumps({'ok':False,'error':message},fmt=plistlib.FMT_BINARY));sys.exit(1)
