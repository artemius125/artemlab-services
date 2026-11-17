#!/opt/local/bin/python3.12
"""Maintenance-only API. No record or source-code browsing endpoints."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import fcntl
import sys,os,plistlib,json,time,socket,ssl,http.client,subprocess,concurrent.futures,re,contextlib,io,sqlite3
sys.path.insert(0,str(Path(__file__).resolve().parent))
import desk_data as data
import backup
ROOT=data.ROOT
_CPU_BASELINES={}
NAMES={'home.artemlab.tunnel-agent':'Туннели — системная служба','home.artemlab.resource-sampler':'История ресурсов','home.artemlab.voice-journal':'Бортовой журнал','home.artemlab.task-tracker':'Task Tracker','home.artemlab.repovault':'RepoVault','home.artemlab.cooling':'Охлаждение Mac mini','home.artemlab.fail2ban':'Защита SSH','home.artemlab.personal-apps-backup':'Резервное копирование'}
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

def read_state(sample=False):
    # Manual refresh and the periodic sampler must not overwrite each other's
    # events/snapshot with overlapping observations.
    fd=os.open(ROOT/'Tools/Service-state.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return _read_state(sample)

def _read_state(sample):
    r=subprocess.run(['/usr/bin/sudo','-n','/usr/local/libexec/artemlab-services','status'],capture_output=True,timeout=15)
    if r.returncode:raise ValueError('Не удалось обновить состояние служб.')
    snapshot=plistlib.loads(r.stdout);rows=snapshot['services'];now=time.time()
    try:old=data.read_plist(ROOT/'Tools/Service-state.plist')
    except (OSError,ValueError):old={}
    previous_rows={r['label']:r for r in old.get('services',[])}
    measured_cpu({r['label']:r for r in rows},previous_rows,now,sample,'services')
    for row in rows:row['display_name']=data.service_display_name(row['label'],row.get('display_name',NAMES.get(row['label'],row['label'])))
    event_base=ROOT/'Tools/Events';event_base.mkdir(exist_ok=True,mode=0o700)
    previous_path=event_base/'Last-state.plist'
    try:previous=data.read_plist(previous_path)
    except FileNotFoundError:previous={}
    current={}
    for row in rows:
        label=row['label'];value={k:row.get(k,'')for k in('pid','loaded','enabled','last_exit')};current[label]=value
        if value!=previous.get(label):
            path=event_base/(label+'.log')
            if path.exists()and path.stat().st_size>1_000_000:os.replace(path,Path(str(path)+'.1'))
            fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'a')as f:f.write(datetime.now(data.TZ).strftime('%Y-%m-%d %H:%M:%S')+' '+('Процесс запущен, PID '+str(row['pid'])if row['pid']else'Процесс не запущен')+'; автозапуск '+('включён'if row['enabled']else'выключен')+'; последний код выхода '+str(row.get('last_exit','—'))+'\n')
    if current!=previous:backup.atomic_plist(previous_path,current)
    if sample:
        history=ROOT/'Tools/Service-resources.sqlite3'
        fd=os.open(history,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600);os.close(fd)
        now=time.time()
        with sqlite3.connect(history,timeout=2)as db:
            db.execute('CREATE TABLE IF NOT EXISTS resources(label TEXT,t REAL,pid INTEGER,cpu REAL,rss INTEGER,PRIMARY KEY(label,t))')
            db.execute('CREATE INDEX IF NOT EXISTS resources_time ON resources(t)')
            for row in rows:
                last=db.execute('SELECT max(t) FROM resources WHERE label=?',(row['label'],)).fetchone()[0]or 0
                if now-last>=25:db.execute('INSERT INTO resources VALUES(?,?,?,?,?)',(row['label'],now,row['pid'],float(row['cpu']),int(row['rss_kib'])))
            db.execute('DELETE FROM resources WHERE t<?',(now-30*86400,))
    try:
        engine=data.read_plist(data.SUPPORT/'EngineState.plist');agent_pid=int(engine.get('agent_pid',0))
        try:old_resources=data.read_plist(data.SUPPORT/'TunnelResources.plist')
        except (OSError,ValueError):old_resources={}
        metrics=snapshot.get('tunnel_processes',{});workers={}
        for path in(data.SUPPORT/'Statistics').glob('*.plist'):
            st=data.read_plist(path);pid=int(st.get('worker_pid',0));value=metrics.get(str(pid))
            if value and value.get('ppid')==agent_pid:
                workers[path.stem]=value
        agent=metrics.get(str(agent_pid),{})
        measured_cpu(dict(workers,agent=agent),dict(old_resources.get('profiles',{}),agent=old_resources.get('agent',{})),now,sample,'tunnels')
        backup.atomic_plist(data.SUPPORT/'TunnelResources.plist',{'agent':agent,'profiles':workers,'updated':now})
    except (OSError,ValueError,KeyError):pass
    result={'ok':True,'services':rows,'updated':time.time()}
    backup.atomic_plist(ROOT/'Tools/Service-state.plist',result)
    return result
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

def overview(meta,params):
    pub=data.publications(meta,params);port=pub['port'];start,end=request_period(params);series=[];totals={'bytes_in':0,'bytes_out':0,'connections':0};current={};last_update=0
    for p in pub['rows']:
        try:
            st=data.read_plist(data.SUPPORT/'Statistics'/(p['profile_id']+'.plist'));last_update=st.get('updated',0)
            current=next((r for r in st['routes'].values()if r.get('local_port')==port),{})
            history_db=data.SUPPORT/'Statistics/History.sqlite3'
            samples=[]
            # Import the old small history for display without changing it.
            history=data.SUPPORT/'Statistics'/(p['profile_id']+'.history.jsonl')
            if history.exists():
                with history.open()as stream:
                    for line in stream:
                        try:
                            sample=json.loads(line)
                            if start-90<=sample['t']<=end:samples.append(sample)
                        except (ValueError,KeyError,TypeError):continue
            if history_db.exists():
                with contextlib.closing(sqlite3.connect('file:'+str(history_db)+'?mode=ro',uri=True,timeout=2))as db:
                    for t,session,connections,bytes_in,bytes_out,active in db.execute('SELECT t,session,connections,bytes_in,bytes_out,active FROM samples WHERE profile=? AND port=? AND t>=? AND t<=? ORDER BY t',(p['profile_id'],port,start-90,end)):
                        samples.append({'t':t,'since':session,'routes':{'r':dict(local_port=port,connections=connections,bytes_in=bytes_in,bytes_out=bytes_out,active=active)}})
            previous=None
            for sample in sorted(samples,key=lambda s:s['t']):
                t=float(sample['t']);row=next((r for r in sample['routes'].values()if r.get('local_port')==port),None)
                if not row:continue
                if previous:
                    dt=t-previous[0];same=sample['since']==previous[2]
                    if start<=t<=end and same and 0<dt<=90:
                        delta={k:max(0,row[k]-previous[1][k])for k in totals}
                        for k in totals:totals[k]+=delta[k]
                        series.append({'t':t,'in':delta['bytes_in']/dt,'out':delta['bytes_out']/dt,'active':row.get('active',0),'session':str(sample['since'])})
                previous=(t,row,sample['since'])
        except (OSError,ValueError,KeyError,sqlite3.Error):pass
    # Time buckets preserve missing periods and session boundaries, never join gaps.
    step=max(30,(end-start)/280);buckets={}
    for point in series:
        key=(int((point['t']-start)//step),point['session']);b=buckets.setdefault(key,dict(point,n=0));n=b['n'];b['in']=(b['in']*n+point['in'])/(n+1);b['out']=(b['out']*n+point['out'])/(n+1);b['n']=n+1;b['t']=point['t']
    points=sorted(buckets.values(),key=lambda p:p['t'])
    for point in points:point['gap_seconds']=step*1.8
    cpu_series=[];ram_series=[];resource_db=ROOT/'Tools/Service-resources.sqlite3'
    if resource_db.exists():
        try:
            with contextlib.closing(sqlite3.connect('file:'+str(resource_db)+'?mode=ro',uri=True,timeout=2))as db:
                for t,pid,cpu,rss in db.execute('SELECT avg(t),pid,avg(cpu),avg(rss) FROM resources WHERE label=? AND t>=? AND t<=? GROUP BY cast((t-?)/? AS INTEGER),pid ORDER BY avg(t)',(meta['label'],start,end,start,step)):
                    cpu_series.append(dict(t=t,session=str(pid),gap_seconds=step*1.8,**{'in':cpu,'out':0}))
                    ram_series.append(dict(t=t,session=str(pid),gap_seconds=step*1.8,**{'in':rss/1024,'out':0}))
        except sqlite3.Error:pass
    return {'cpu_series':cpu_series,'ram_series':ram_series,'publications':pub['rows'],'port':port,'health':health(meta,port),'traffic':dict(totals,active=current.get('active',0)if time.time()-last_update<90 else 0),'series':points,'range_start':start,'range_end':end,'message':'Измерения сохраняются до 30 дней. Пробелы на графике — нет измерений. Счётчик соединений не означает число посетителей.','local_address':('127.0.0.1:'+str(port))if port else'','has_samples':bool(points)}

def backup_key(meta):
    return 'custom-'+meta['label'].removeprefix('home.artemlab.user.')if meta['kind']=='custom'else meta['kind']
def backup_result(meta,params):
    key=backup_key(meta);backup.ROOT=ROOT;backup.refresh_apps()
    if key not in backup.APPS:return {'rows':[],'supported':False,'manage_url':data.URLS.get(key,''),'message':'Копирование этой службы настраивается в её собственном приложении.'if key=='vault'else'Для этой службы отдельная копия не требуется. Данные приложений здесь не просматриваются.'}
    backup.ROOT=ROOT;cfg=backup.policy(key)
    if params.get('save_policy'):
        cfg=backup.validate_policy(params['policy']);backup.save_policy(key,cfg)
    data_backup_base=meta['base']/'Backups';destination=Path(cfg['destination'])
    rows=[]
    # Keep the default archive accessible after moving new copies to another folder.
    for base in dict.fromkeys([destination,data_backup_base]):
        for p in sorted(base.glob('*'),reverse=True):
            if not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',p.name)or p.is_symlink()or not p.is_dir():continue
            good=backup.complete(key,p)
            rows.append({'id':p.name,'title':datetime.strptime(p.name,'%Y%m%dT%H%M%S-%fZ').replace(tzinfo=timezone.utc).astimezone(data.TZ).strftime('%d.%m.%Y %H:%M:%S'),'status':'Проверена при создании'if good else'Неполная копия','complete':good,'restorable':True,'path':str(p),'size':sum(x.stat().st_size for x in p.rglob('*')if x.is_file()and not x.is_symlink())})
    rows.sort(key=lambda r:r['id'],reverse=True)
    try:state=data.read_plist(ROOT/'Tools/Backup-state.plist').get(key,{})
    except FileNotFoundError:state={}
    next_text='Автоматические копии выключены'
    if cfg['enabled']:
        try:
            dt=datetime.fromisoformat(state['success_utc'])
            due=(dt.astimezone(data.TZ).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1))if cfg['interval_hours']==24 else dt+timedelta(hours=cfg['interval_hours'])
            next_text='Следующая проверка: '+due.astimezone(data.TZ).strftime('%d.%m %H:%M')+'; после выключения — при следующем запуске'
        except (KeyError,ValueError):next_text='Копия будет создана при ближайшей автоматической проверке'
    return {'rows':rows[:300],'supported':True,'policy':cfg,'state':state,'message':next_text+' • Проверка каждый час работы Mac','saved':bool(params.get('save_policy')),'success_title':data.fmt(state.get('success_utc',''))}

def selected_backup(meta,params):
    available=backup_result(meta,{})['rows'];row=next((r for r in available if r['path']==params.get('path')),None)
    if not row:raise ValueError('Копия недоступна. Обновите список.')
    return Path(row['path'])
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
        paths=[Path(source['path']+'.1'),Path(source['path'])];kept=[]
        for path in paths:
            try:
                with path.open('rb')as f:
                    f.seek(0,2);size=f.tell();f.seek(max(0,size-2_000_000));raw=f.read(2_000_000).decode('utf-8','replace')
                    if size>2_000_000:raw=raw.partition('\n')[2];truncated=True
                stamp=None
                for line in raw.splitlines():
                    value=log_time(line)
                    if value is not None:stamp=value
                    if stamp is None:undated+=1;continue
                    if not start<=stamp<=end:continue
                    if query and query not in line.casefold():continue
                    if only_errors and not any(x in line.casefold()for x in('error','exception','traceback','failed','warning','ошиб','не удалось','отказ','не подтвержден')):continue
                    kept.append(line)
            except PermissionError:kept.append('Этот системный журнал доступен только администратору.')
            except FileNotFoundError:pass
        if kept:blocks.append('— '+source['name']+' —\n'+'\n'.join(kept[-1500:]))
    message='Показаны сообщения с датой за выбранный период.'
    if undated:message+=' Старые строки без даты: '+str(undated)+' (не отнесены к периоду).'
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
    else:
        meta=data.metadata(label)
        actions={'overview':overview,'backups':backup_result,'logs':logs,'verify':verify,'backup-now':create_backup}
        if action not in actions:raise ValueError('Неизвестное действие.')
        result=actions[action](meta,params)
    result['ok']=True;sys.stdout.buffer.write(plistlib.dumps(result,fmt=plistlib.FMT_BINARY))
if __name__=='__main__':
    try:main()
    except Exception as e:
        message=str(e)if isinstance(e,ValueError)else'Операция не выполнена. Проверьте доступ к службе и её файлам.'
        if len(sys.argv)>1 and sys.argv[1]=='sample':print('RESOURCE_SAMPLING_FAILED: '+message,file=sys.stderr)
        sys.stdout.buffer.write(plistlib.dumps({'ok':False,'error':message},fmt=plistlib.FMT_BINARY));sys.exit(1)
