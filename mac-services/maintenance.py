#!/opt/local/bin/python3.12
"""Maintenance-only API. No record or source-code browsing endpoints."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import fcntl
from collections import deque
from threading import Lock
import stat
import sys,os,plistlib,json,time,socket,ssl,http.client,subprocess,concurrent.futures,re,contextlib,io,sqlite3
sys.path.insert(0,str(Path(__file__).resolve().parent))
import tunnel_readout
import desk_data as data
import backup
ROOT=data.ROOT
_CPU_BASELINES={}
_LAST_STATUS={}
_LAST_RESOURCE_PRUNE=0
_STATUS_LOCK=Lock()
_RESOURCES=deque(maxlen=120)
_RESOURCE_SEGMENTS={}
_MAX_HISTORY_BYTES=64*1024*1024
_ROLLUP_MINUTES=5
_ROLLUP_START=None
_ROLLUP_RESOURCES={}
_ROLLUP_TRAFFIC={}
_TRAFFIC_BASELINES={}
_TRAFFIC_SEGMENTS={}
PERSIST_HISTORY=os.environ.get('ARTEMLAB_PERSIST_RESOURCE_HISTORY')=='1'
NAMES={'home.artemlab.tunnel-agent':'Туннели — системная служба','home.artemlab.resource-sampler':'История ресурсов','home.artemlab.voice-journal':'Бортовой журнал','home.artemlab.task-tracker':'Task Tracker','home.artemlab.repovault':'RepoVault','home.artemlab.cooling':'Охлаждение Mac mini','home.artemlab.fail2ban':'Защита SSH','home.artemlab.personal-apps-backup':'Резервное копирование'}
def history_policy():
    try:
        value = data.read_plist(data.SUPPORT / 'History-policy.plist', maximum=4096)
    except FileNotFoundError:
        return os.environ.get('ARTEMLAB_PERSIST_RESOURCE_HISTORY') == '1'
    if not isinstance(value, dict) or type(value.get('enabled')) is not bool:
        raise ValueError('Повреждены настройки истории.')
    return value['enabled']


def apply_history_policy(enabled):
    global PERSIST_HISTORY, _ROLLUP_START
    with _STATUS_LOCK:
        if enabled != PERSIST_HISTORY:
            PERSIST_HISTORY = enabled
            _ROLLUP_START = None
            for state in (_ROLLUP_RESOURCES, _ROLLUP_TRAFFIC, _TRAFFIC_BASELINES, _TRAFFIC_SEGMENTS):
                state.clear()


def save_history_policy(label, params):
    enabled = params.get('enabled')
    if label != 'home.artemlab.resource-sampler' or type(enabled) is not bool:
        raise ValueError('Неверные настройки истории.')
    if history_policy() != enabled:
        backup.atomic_plist(data.SUPPORT / 'History-policy.plist', {'enabled': enabled})
    reply = data.live_snapshot('Metrics.sock', data.SUPPORT, {'action': 'history-policy'}, timeout=10)
    if reply.get('enabled') is not enabled:
        raise ValueError('Настройка сохранена. Сборщик пока не подтвердил изменение.')
    return {'message': 'Настройка истории сохранена.'}


def apply_cpu_delta(row,previous,seconds):
    if ('cpu_ns'in row and row.get('pid',0)>0 and row.get('pid')==previous.get('pid')
            and row.get('started')==previous.get('started') and 'cpu_ns'in previous and seconds>0):
        row['cpu']=str(round(max(0,row['cpu_ns']-previous['cpu_ns'])/1e9/seconds*100,2))

def measured_cpu(rows,previous,now,sample,key):
    # UI refreshes must not turn a 30-second rate into a noisy 50-ms rate.
    baseline=_CPU_BASELINES.get(key)
    for identity,row in rows.items():
        if 'pid'not in row:continue
        if sample and baseline:
            apply_cpu_delta(row,baseline[1].get(identity,{}),now-baseline[0])
        elif not sample:
            old=previous.get(identity,{})
            if row.get('pid')==old.get('pid') and row.get('started')==old.get('started'):
                row['cpu']=old.get('cpu','0')
    if sample:_CPU_BASELINES[key]=(now,{identity:dict(row)for identity,row in rows.items()})

def read_state(sample=False, force=False):
    with _STATUS_LOCK:
        if not (sample or force) and _LAST_STATUS and time.time()-_LAST_STATUS['updated']<2:
            return _LAST_STATUS
        return _read_state(sample)


def orphan_rows(installed_labels):
    """Retained data appears in the UI without entering process metrics or history."""
    backup.ROOT=ROOT
    backup.refresh_apps()
    try:
        state=data.read_plist(ROOT/'Tools/Backup-state.plist')
    except (OSError,ValueError):
        state={}
    if not isinstance(state,dict):
        state={}
    rows=[]
    for key,(folder,_) in tuple(backup.APPS.items()):
        label=backup.LABELS.get(key) or 'home.artemlab.user.'+key.removeprefix('custom-')
        if label in installed_labels:
            continue
        try:
            app=backup.application_state(key)
        except (OSError,ValueError,TypeError):
            continue
        directory=ROOT/folder
        saved=state.get(key)
        if app['installed'] or not (app['data_present'] or saved or (directory/'Backups').is_dir()):
            continue
        custom=key.startswith('custom-')
        title=NAMES.get(label,'Пользовательская служба')
        if custom:
            for name in ('Runtime.plist','Service.plist'):
                try:
                    stored=data.read_plist(directory/name)
                except (OSError,ValueError):
                    continue
                if isinstance(stored,dict) and isinstance(stored.get('name'),str):
                    title=stored['name'] or title
                    break
        success=saved.get('success_utc') if isinstance(saved,dict) else None
        rows.append({'label':label,'display_name':data.service_display_name(label,title),
                     'role':'application','installed':False,'orphaned':True,'data_present':app['data_present'],
                     'custom':custom,'directory':str(directory),'pid':0,'rss_kib':0,'cpu':'0',
                     'uptime':'','last_exit':'','scheduled':False,'loaded':False,'enabled':False,
                     'removable':True,'keepalive_policy':False,'last_backup':data.fmt(success)})
    return rows


def _read_state(sample):
    global _LAST_STATUS
    r=subprocess.run(['/usr/bin/sudo','-n','/usr/local/libexec/artemlab-services','status'],capture_output=True,timeout=15)
    if r.returncode:raise ValueError('Не удалось обновить состояние служб.')
    snapshot=plistlib.loads(r.stdout);rows=snapshot['services'];now=time.time()
    previous_rows={r['label']:r for r in _LAST_STATUS.get('services',[])}
    cpu_samples = _CPU_BASELINES.get('services')
    collect_cpu = not cpu_samples or now-cpu_samples[0]>=20
    measured_cpu({r['label']:r for r in rows},previous_rows,now,collect_cpu,'services')
    for row in rows:
        label=row['label']
        row['display_name']=data.service_display_name(label,row.get('display_name',NAMES.get(label,label)))
        row['role']='application' if label in data.APPS or row.get('custom') else 'utility'
        row['installed']=True
    result={'ok':True,'services':rows+orphan_rows({row['label'] for row in rows}),'updated':now}
    engine=data.engine_status(data.SUPPORT)
    agent_pid=engine.get('agent_pid',0)
    metrics=snapshot.get('tunnel_processes',{})
    workers={}
    for identity,state in engine.get('profiles',{}).items():
        pid=state.get('worker_pid')
        value=metrics.get(str(pid))
        if value and value.get('ppid')==agent_pid:
            workers[identity]=value
    agent=metrics.get(str(agent_pid),{})
    old_resources=_LAST_STATUS.get('tunnel_resources',{})
    measured_cpu(dict(workers,agent=agent),
                 dict(old_resources.get('profiles',{}),agent=old_resources.get('agent',{})),
                 now,collect_cpu,'tunnels')
    result['tunnel_resources']={'agent':agent,'profiles':workers,'updated':now}
    _LAST_STATUS=result
    if sample or not _RESOURCES or now-_RESOURCES[-1][0]>=20:
        measures=[]
        for row in rows:
            label=row['label']
            pid=row.get('pid',0)
            process=(pid,row.get('started',0))
            old=_RESOURCE_SEGMENTS.get(label)
            segment=old[2] if old and old[0]==process and 0<now-old[1]<=90 else now
            _RESOURCE_SEGMENTS[label]=(process,now,segment)
            measures.append((label,pid,f'{process[1]}:{segment}',float(row.get('cpu',0)),int(row.get('rss_kib',0))))
        for label in set(_RESOURCE_SEGMENTS)-{row[0] for row in measures}:
            del _RESOURCE_SEGMENTS[label]
        _RESOURCES.append((now,tuple(measures)))
        traffic={}
        for identity,state in engine.get('profiles',{}).items():
            live=data.worker_status(state.get('worker_pid'),data.SUPPORT)
            for route in live.get('routes',{}).values():
                if route.get('connected'):
                    traffic.setdefault(identity,[]).append(
                        (now,route.get('session',live['since']),route['local_port'],*(route[key] for key in tunnel_readout.COUNTERS)))
        tunnel_readout.RECENT.append((now,traffic))
        if sample and PERSIST_HISTORY:
            collect_history(now,_RESOURCES[-1][1],traffic)
    return result


def collect_history(now, resources, traffic):
    global _ROLLUP_START, _LAST_RESOURCE_PRUNE
    start=int(now//(_ROLLUP_MINUTES*60))*(_ROLLUP_MINUTES*60)
    if _ROLLUP_START is None:
        _ROLLUP_START=start
    if start>_ROLLUP_START:
        path=data.SUPPORT/'Telemetry.sqlite3'
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:
                raise ValueError('Unsafe history database')
        finally:os.close(fd)
        with contextlib.closing(sqlite3.connect(path,timeout=2)) as db, db:
            page_size=db.execute('PRAGMA page_size').fetchone()[0]
            page_limit=_MAX_HISTORY_BYTES//page_size
            db.execute(f'PRAGMA max_page_count={page_limit}')
            db.execute('CREATE TABLE IF NOT EXISTS resources(label TEXT,t REAL,session TEXT,cpu_min REAL,cpu_max REAL,cpu_avg REAL,rss_min INTEGER,rss_max INTEGER,rss_avg REAL,PRIMARY KEY(label,t,session)) WITHOUT ROWID')
            db.execute('CREATE TABLE IF NOT EXISTS traffic(profile TEXT,t REAL,session TEXT,port INTEGER,elapsed REAL,connections INTEGER,bytes_in INTEGER,bytes_out INTEGER,PRIMARY KEY(profile,t,port,session)) WITHOUT ROWID')
            db.execute('CREATE INDEX IF NOT EXISTS resource_rollups_time ON resources(t)')
            db.execute('CREATE INDEX IF NOT EXISTS traffic_rollups_time ON traffic(t)')
            used=db.execute('PRAGMA page_count').fetchone()[0]-db.execute('PRAGMA freelist_count').fetchone()[0]
            if now-_LAST_RESOURCE_PRUNE>=86400 or used>=page_limit*.9:
                cutoff=now-30*86400
                if used>=page_limit*.9:
                    # Keep the newest 80 percent when the configured budget is approached.
                    for table in ('resources','traffic'):
                        count=db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                        oldest=db.execute(f'SELECT t FROM {table} ORDER BY t LIMIT 1 OFFSET ?',(count//5,)).fetchone()
                        if oldest:db.execute(f'DELETE FROM {table} WHERE t<=?',(oldest[0],))
                db.execute('DELETE FROM resources WHERE t<?',(cutoff,))
                db.execute('DELETE FROM traffic WHERE t<?',(cutoff,))
                _LAST_RESOURCE_PRUNE=now
            db.executemany('INSERT OR REPLACE INTO resources VALUES(?,?,?,?,?,?,?,?,?)',
                ((label,t,session,cmin,cmax,csum/n,rmin,rmax,rsum/n)
                 for (label,session),(t,n,cmin,cmax,csum,rmin,rmax,rsum) in _ROLLUP_RESOURCES.items()))
            db.executemany('INSERT OR REPLACE INTO traffic VALUES(?,?,?,?,?,?,?,?)',
                ((profile,t,session,port,elapsed,count,received,sent)
                 for (profile,port,session),(t,elapsed,count,received,sent) in _ROLLUP_TRAFFIC.items()))
        _ROLLUP_START=start
        _ROLLUP_RESOURCES.clear()
        _ROLLUP_TRAFFIC.clear()
    for label,pid,started,cpu,rss in resources:
        key=(label,f'{pid}:{started}')
        _,n,cmin,cmax,csum,rmin,rmax,rsum=_ROLLUP_RESOURCES.get(key,(now,0,cpu,cpu,0,rss,rss,0))
        _ROLLUP_RESOURCES[key]=(now,n+1,min(cmin,cpu),max(cmax,cpu),csum+cpu,min(rmin,rss),max(rmax,rss),rsum+rss)
    present={}
    for identity,samples in traffic.items():
        for stamp,session,port,*counters in samples:
            key=(identity,port)
            present[key]=(stamp,session,counters)
            old=_TRAFFIC_BASELINES.get(key)
            if not old or old[1]!=session or not 0<stamp-old[0]<=90 or any(a<b for a,b in zip(counters,old[2])):
                _TRAFFIC_SEGMENTS[key]=f'{session}:{stamp}'
                continue
            rollup=key+(_TRAFFIC_SEGMENTS[key],)
            _,elapsed,*totals=_ROLLUP_TRAFFIC.get(rollup,(0,0,0,0,0))
            _ROLLUP_TRAFFIC[rollup]=(stamp,elapsed+stamp-old[0],*(total+a-b for total,a,b in zip(totals,counters,old[2])))
    _TRAFFIC_BASELINES.clear()
    _TRAFFIC_BASELINES.update(present)
    for key in list(_TRAFFIC_SEGMENTS):
        if key not in present:del _TRAFFIC_SEGMENTS[key]


def request_period(params):
    hours=params.get('hours',24)
    if hours not in(1,24,168,720):raise ValueError('Неверный период.')
    end=time.time();return end-hours*3600,end

def health(meta,port):
    if not port:return 'Для этой службы сетевой ответ не проверяется.'
    if meta['kind']in('journal','tasks','vault'):
        cert=meta['base']/'Config/server.crt'if meta['kind']!='vault'else data.VAULT/'server-cert.pem'
        host={'journal':'voice-journal','tasks':'spisok-del.lan','vault':'localhost'}[meta['kind']]
        try:
            ctx=ssl.create_default_context(cafile=str(cert));ctx.minimum_version=ssl.TLSVersion.TLSv1_2
            with socket.create_connection(('127.0.0.1',8443 if meta['kind']=='vault'else port),timeout=2)as raw:
                with ctx.wrap_socket(raw,server_hostname=host)as tls:
                    tls.sendall(('GET / HTTP/1.0\r\nHost: '+host+'\r\nConnection: close\r\n\r\n').encode())
                    response=http.client.HTTPResponse(tls);response.begin();code=response.status
                    response.read(131072)
                    return 'Сервер отвечает • HTTPS проверен'if 200<=code<500 else'Сервер ответил с ошибкой HTTP '+str(code)
        except ssl.SSLError:return 'Не прошла проверка сертификата HTTPS'
        except (OSError,ValueError,IndexError,http.client.HTTPException):return 'Сервер пока не отвечает'
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=2):return 'Локальный порт принимает соединения'
    except OSError:return 'Локальный порт не отвечает'

def overview_paths(meta, port):
    kind = meta['kind']
    options = meta['job'].get('EnvironmentVariables', {})
    https = kind in ('journal', 'tasks', 'vault') or options.get('ARTEMLAB_ORIGIN_PROTOCOL') == 'https'
    socket_port = 8443 if kind == 'vault' else port
    local_url = '%s://127.0.0.1:%d/' % ('https' if https else 'http', socket_port) if socket_port else ''
    paths = {}
    if kind != 'system':
        candidates = {
            'source': meta['job'].get('WorkingDirectory') if kind == 'custom' else str(meta['source']),
            'data': options.get('ARTEMLAB_SERVICE_DATA') or str(meta['base']/'Data'),
            'logs': str(Path(meta['logs'][0]['path']).parent) if meta['logs'] else '',
            'backups': str(meta['base']/'Backups') if kind != 'vault' else str(data.VAULT_COPIES),
        }
        if kind == 'vault':
            candidates['data'] = str(meta['base'])
        else:
            backup.ROOT = ROOT
            backup.refresh_apps()
            key = backup_key(meta)
            if key in backup.APPS:
                try:
                    candidates['backups'] = backup.policy(key)['destination']
                except (OSError, ValueError):
                    pass
        paths = {key: value for key, value in candidates.items()
                 if value and Path(value).is_absolute() and Path(value).is_dir()}
    result = {'local_url': local_url, 'finder_paths': paths}
    if kind == 'custom':
        try:
            state_dir = options.get('ARTEMLAB_RUNTIME_STATE_DIRECTORY')
            runtime = data.read_plist((Path(state_dir) if state_dir else meta['base'])/'Runtime-state.plist', maximum=4096)
            if isinstance(runtime, dict) and isinstance(runtime.get('message'), str):
                result['runtime_state'] = data.redact(runtime['message'])[:400]
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    return result


def overview(meta,params):
    pub=data.publications(meta,params)
    port=pub['port']
    start,end=request_period(params)
    totals=dict.fromkeys(tunnel_readout.COUNTERS,0)
    points=[]
    active=0
    engine=data.engine_status(data.SUPPORT)
    for item in pub['rows']:
        identity=item['profile_id']
        report=tunnel_readout.readout(identity,params.get('hours',24),data.SUPPORT,end,port_filter=port)
        for key in totals:totals[key]+=report['totals'][key]
        points.extend(report['series'])
        current=data.worker_status(engine.get('profiles',{}).get(identity,{}).get('worker_pid'),data.SUPPORT)
        active+=sum(row.get('active',0) for row in current.get('routes',{}).values() if row.get('local_port')==port)
    points.sort(key=lambda row:row['t'])
    cpu_series=[];ram_series=[]
    step=max(30,(end-start)/240)
    buckets={}
    def add(stamp,session,cpu,rss,min_gap=90):
        index=int((stamp-start)//step)
        row=buckets.get(index)
        if row is None or row[1]!=session:
            buckets[index]=[stamp,session,cpu,rss,1,min_gap]
        else:
            row[0]=stamp
            row[2]+=cpu
            row[3]+=rss
            row[4]+=1
            row[5]=max(row[5],min_gap)
    resource_db=ROOT/'Tools/Service-resources.sqlite3'
    rollups=data.SUPPORT/'Telemetry.sqlite3'
    recent=_RESOURCES.copy()
    first_live=recent[0][0] if recent else end+1
    for path,query in (
        (resource_db,'SELECT t,CAST(pid AS TEXT),cpu,rss FROM resources WHERE label=? AND t>=? AND t<=? ORDER BY t'),
        (rollups,'SELECT t,session,cpu_avg,rss_avg FROM resources WHERE label=? AND t>=? AND t<=? ORDER BY t'),
    ):
        if not path.is_file():continue
        try:
            with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
                for stamp,session,cpu,rss in db.execute(query,(meta['label'],start,min(end,first_live))):
                    add(stamp,session,cpu,rss,540 if path==rollups else 90)
        except sqlite3.Error:pass
    for stamp,rows in recent:
        if not start<=stamp<=end:continue
        for label,pid,started,cpu,rss in rows:
            if label==meta['label']:add(stamp,f'{pid}:{started}',cpu,rss)
    last=None
    for stamp,session,cpu,rss,n,min_gap in sorted(buckets.values()):
        gap=max(min_gap,step*1.8)
        if last is None or last[0]!=session or stamp-last[1]>gap:
            group=f'{session}:{stamp}'
        last=(session,stamp)
        cpu_series.append(dict(t=stamp,session=group,gap_seconds=gap,**{'in':cpu/n,'out':0}))
        ram_series.append(dict(t=stamp,session=group,gap_seconds=gap,**{'in':rss/n/1024,'out':0}))
    return {**overview_paths(meta, port),'cpu_series':cpu_series,'ram_series':ram_series,'publications':pub['rows'],'port':port,'health':health(meta,port),'traffic':dict(totals,active=active),'series':points,'range_start':start,'range_end':end,'message':'Пробелы на графике обозначают отсутствие измерений. Счётчик соединений показывает подключения к туннелю.','local_address':('127.0.0.1:'+str(port))if port else'','has_samples':bool(points)}


def backup_key(meta):
    return 'custom-'+meta['label'].removeprefix('home.artemlab.user.')if meta['kind']=='custom'else meta['kind']
def backup_result(meta,params):
    key=backup_key(meta);backup.ROOT=ROOT;backup.refresh_apps()
    if key not in backup.APPS:return {'rows':[],'supported':False,'manage_url':data.URLS.get(key,''),'message':'Копирование этой службы настраивается в её собственном приложении.'if key=='vault'else'Для этой службы отдельная копия не требуется. Данные приложений здесь не просматриваются.'}
    cfg,legacy_since=backup.policy_details(key)
    app=backup.application_state(key)
    destination=Path(cfg['destination'])
    rows=[]
    destination_parent=backup.destination_access(key,cfg)
    available=destination_parent.is_dir() and os.access(destination_parent,os.W_OK)
    storage={'destination_available':available,'destination_bytes':0}
    try:
        storage['same_device']=destination_parent.stat().st_dev==backup.data_directory(key).stat().st_dev
    except OSError:
        pass
    for base in backup.archive_destinations(key):
        for p in sorted(base.glob('*'),reverse=True):
            if not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',p.name)or p.is_symlink()or not p.is_dir():continue
            if not backup.snapshot_metadata(key,p):
                continue
            try:
                date=datetime.strptime(p.name,'%Y%m%dT%H%M%S-%fZ').replace(tzinfo=timezone.utc)
                size=backup.snapshot_size(p)
            except (OSError,ValueError):
                continue
            good=backup.complete(key,p,deep=False)
            if base==destination and good:storage['destination_bytes']+=size
            rows.append({'id':p.name,'title':date.astimezone(data.TZ).strftime('%d.%m.%Y %H:%M:%S'),'status':'Проверена при создании'if good else'Неполная копия','complete':good,'restorable':good and app['installed'],'path':str(p),'size':size})
    rows.sort(key=lambda r:r['id'],reverse=True)
    try:state=data.read_plist(ROOT/'Tools/Backup-state.plist').get(key,{})
    except FileNotFoundError:state={}
    next_text='Автоматические копии выключены'
    if app['orphaned'] and not cfg['archive_orphaned']:
        next_text='Остались данные снятой службы. Для автоматического копирования включите их архивацию'
    elif not app['installed'] and not app['data_present']:
        next_text='Рабочие данные отсутствуют'
    elif not available:
        next_text='Папка назначения недоступна'
    elif cfg['enabled']:
        try:
            dt=datetime.fromisoformat(state['success_utc'])
            due=(dt.astimezone(data.TZ).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1))if cfg['interval_hours']==24 else dt+timedelta(hours=cfg['interval_hours'])
            next_text='Следующая проверка: '+due.astimezone(data.TZ).strftime('%d.%m %H:%M')+'; после выключения — при следующем запуске'
        except (KeyError,ValueError):next_text='Копия будет создана при ближайшей автоматической проверке'
    if legacy_since and cfg['enabled']:
        next_text+=' · Архивация сохранена по копии от '+data.fmt(legacy_since)
    return {'rows':rows[:300],'supported':True,'policy':cfg,'state':state,'message':next_text+' • Проверка каждый час работы Mac','success_title':data.fmt(state.get('success_utc','')),**app,**storage,'archive_available':any(row['complete'] for row in rows),'archive_orphaned_legacy_since':legacy_since}

def save_backup_policy(meta, params):
    key = backup_key(meta)
    backup.ROOT = ROOT
    backup.refresh_apps()
    policy = params.get('policy')
    if key not in backup.APPS or not isinstance(policy, dict):
        raise ValueError('Неверная настройка копирования.')
    backup.save_policy(key, {**backup.policy(key), **policy})
    return {'message': 'Настройки копирования сохранены.'}


def selected_backup(meta, params):
    key = backup_key(meta)
    backup.ROOT = ROOT
    backup.refresh_apps()
    if key not in backup.APPS:
        raise ValueError('Копия недоступна.')
    folder = Path(params.get('path', ''))
    if folder.parent not in backup.archive_destinations(key) or not backup.complete(key, folder, deep=False):
        raise ValueError('Копия недоступна. Обновите список.')
    return folder
def verify(meta,params):
    folder=selected_backup(meta,params);counts=[]
    if meta['kind']=='custom':
        if not backup.generic_backup.verify(folder):raise ValueError('Копия повреждена.')
        return {'message':'Состав, контрольные суммы и целостность SQLite проверены.'}
    for name in backup.APPS[meta['kind']][1]:
        p=folder/name
        if p.is_symlink()or not p.is_file():raise ValueError('Не все базы присутствуют в копии.')
        with contextlib.closing(data.database(p))as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Копия повреждена.')
        counts.append(name)
    return {'message':'Целостность всех баз подтверждена. Рабочие данные не изменялись.'}

def create_backup(meta,params):
    key=backup_key(meta);backup.refresh_apps()
    if key not in backup.APPS:raise ValueError('Для этой службы используйте её собственные настройки копирования.')
    r=subprocess.run(['/opt/local/bin/python3.12','-I','-B',str(ROOT/'Tools/backup.py'),key],capture_output=True,timeout=180)
    if r.returncode:raise ValueError('Копия не создана. Проверьте папку назначения и свободное место.')
    return {'message':'Копия создана и проверена.'}

def log_time(line):
    m=re.search(r'\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?',line)
    if not m:return None
    try:
        dt=datetime.fromisoformat(m[0].replace('Z','+00:00'));return (dt if dt.tzinfo else dt.replace(tzinfo=data.TZ)).timestamp()
    except ValueError:return None

def logs(meta,params):
    start,end=request_period(params);query=str(params.get('search','')).casefold()[:500];only_errors=params.get('errors',False);blocks=[];undated=0;truncated=False
    sources=list(meta['logs'])+[{'name':'Состояние службы','path':str(ROOT/'Tools/Events'/(meta['label']+'.log'))}]
    for p in data.publications(meta,{})['rows']:
        path=data.SUPPORT/'Events'/(p['profile_id']+'.log');sources.append({'path':str(path),'name':'Соединение CloudPub'})
    for source in sources:
        paths=[Path(source['path']+suffix) for suffix in ('.2','.1','')];kept=[]
        for path in paths:
            try:
                with path.open('rb')as f:
                    f.seek(0,2);size=f.tell();f.seek(max(0,size-2_000_000));raw=f.read(2_000_000).decode('utf-8','replace')
                    if size>2_000_000:raw=raw.partition('\n')[2];truncated=True
                stamp=None
                for line in raw.splitlines():
                    value=log_time(line)
                    if value is not None:stamp=value
                    if stamp is not None and not start<=stamp<=end:continue
                    if query and query not in line.casefold():continue
                    if only_errors and not any(x in line.casefold()for x in('error','exception','traceback','failed','warning','ошиб','не удалось','отказ','не подтвержден')):continue
                    if stamp is None:
                        undated += 1
                        line = '[без даты] ' + line
                    kept.append(line)
            except PermissionError:kept.append('Этот системный журнал доступен только администратору.')
            except FileNotFoundError:pass
        if kept:blocks.append('— '+source['name']+' —\n'+'\n'.join(kept[-1500:]))
    message='Показаны сообщения с датой за выбранный период.'
    if undated:message+=' Старые строки без даты: '+str(undated)+' (показаны с пометкой).'
    if truncated:message+=' Большие журналы прочитаны частично.'
    return {'text':data.redact('\n\n'.join(blocks))or'Сообщений за выбранный период нет.','message':message}

def main():
    os.umask(0o077);action,label=sys.argv[1:]
    if action=='serve':
        import metrics_service
        metrics_service.serve(sys.modules[__name__]);return
    raw=sys.stdin.buffer.read(32769)
    if len(raw)>32768:raise ValueError('Слишком большой запрос.')
    params=plistlib.loads(raw)if raw else{}
    if not isinstance(params,dict):raise ValueError('Неверные параметры.')
    if action in('status','sample'):result=read_state(sample=action=='sample')
    elif action=='set-history-policy':result=save_history_policy(label,params)
    else:
        meta=data.metadata(label)
        actions={'overview':overview,'backups':backup_result,'logs':logs,'verify':verify,'backup-now':create_backup,'save-backup-policy':save_backup_policy}
        if action not in actions:raise ValueError('Неизвестное действие.')
        result=actions[action](meta,params)
    result['ok']=True;sys.stdout.buffer.write(plistlib.dumps(result,fmt=plistlib.FMT_BINARY))
if __name__=='__main__':
    try:main()
    except Exception as e:
        message=str(e)if isinstance(e,ValueError)else'Операция не выполнена. Проверьте доступ к службе и её файлам.'
        if len(sys.argv)>1 and sys.argv[1]=='sample':print('RESOURCE_SAMPLING_FAILED: '+message,file=sys.stderr)
        sys.stdout.buffer.write(plistlib.dumps({'ok':False,'error':message},fmt=plistlib.FMT_BINARY));sys.exit(1)
