#!/opt/local/bin/python3.12
"""Bounded, local, user-only readers for the native workspace. Never imports an app."""
from pathlib import Path
from contextlib import closing
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import hashlib,json,os,plistlib,re,sqlite3,sys,uuid,shutil,fcntl
ROOT=Path.home()/'Servers'
SUPPORT=Path.home()/'Library/Application Support/CloudPub Desk'
VAULT=Path.home()/'Library/Application Support/ArtemLab/RepoVault'
VAULT_COPIES=Path('/Shared Items/Backups/GitHub')
TZ=ZoneInfo('Europe/Moscow')
APPS={'home.artemlab.voice-journal':('journal','Voice Journal','journal.sqlite3'),
      'home.artemlab.task-tracker':('tasks','Task Tracker','spisok.sqlite3'),
      'home.artemlab.repovault':('vault','','vault.sqlite3')}
URLS={'journal':'https://serenely-prospering-planthopper.cloudpub.ru','tasks':'https://impolitely-believable-accentor.cloudpub.ru','vault':'https://stunningly-emulated-kestrel.cloudpub.ru'}
def read_plist(path,maximum=2_000_000):
    with open(path,'rb')as f:
        data=f.read(maximum+1)
    if len(data)>maximum:raise ValueError('Файл слишком большой.')
    return plistlib.loads(data)
def service_display_name(label,fallback):
    try:names=read_plist(ROOT/'Tools/Service-names.plist')
    except (OSError,ValueError):names={}
    name=names.get(label)if isinstance(names,dict)else None
    return name if isinstance(name,str)and name else fallback

def metadata(label):
    if not re.fullmatch(r'home\.artemlab\.[a-z0-9.-]{1,80}',label):raise ValueError('Неизвестная служба.')
    job=Path('/Library/LaunchDaemons')/(label+'.plist')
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
    for key,name in [('StandardOutPath','Основной журнал'),('StandardErrorPath','Ошибки')]:
        path=d.get(key)
        if path and path not in[x['path']for x in logs]:logs.append({'name':name,'path':path})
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
def selected_database(meta,params):
    snap=params.get('snapshot','')
    if not snap:return meta['db']
    folder=backup_path(meta,snap)
    return folder/('journal.sqlite3'if meta['kind']=='journal'else'spisok.sqlite3')
def custom_data_directory(meta):
    config=meta['base']/'Runtime.plist'
    if not config.exists():config=meta['base']/'Service.plist'
    saved=read_plist(config)if config.exists()else{}
    return Path(saved.get('data_directory')or meta['base']/'Data')

def list_records(meta,params):
    kind=meta['kind'];query=str(params.get('search','')).casefold()[:500];mode=params.get('filter','all');rows=[]
    if kind=='custom':
        base=custom_data_directory(meta);rows=[]
        if base.exists():
            for item in sorted(base.rglob('*')):
                if item.is_symlink()or not item.is_file()or any(x.startswith('.')for x in item.relative_to(base).parts):continue
                name=str(item.relative_to(base))
                if query and query not in name.casefold():continue
                rows.append({'id':name,'title':name,'date':fmt(datetime.fromtimestamp(item.stat().st_mtime,TZ).isoformat()),'status':str(item.stat().st_size)+' Б'})
                if len(rows)>=500:break
        return {'rows':rows,'message':'Файлы данных вашей службы. Если папка пуста, программа ещё не сохранила сюда данные.'}
    if kind not in('journal','tasks','vault'):return {'rows':[],'message':'Системная служба: её состояние и журналы доступны в других разделах.'}
    with closing(database(selected_database(meta,params)))as db:
        if kind=='journal':
            for r in db.execute('SELECT id,title,created_at,category,archived,favorite,text FROM entries WHERE deleted=0 ORDER BY created_at DESC LIMIT 5000'):
                if mode=='active'and r['archived']or mode=='archived'and not r['archived']or mode=='favorite'and not r['favorite']:continue
                if query and query not in(r['title']+' '+r['text']+' '+r['category']).casefold():continue
                rows.append({'id':r['id'],'title':r['title'],'date':fmt(r['created_at']),'status':'Архив'if r['archived']else r['category']or'Заметка'})
                if len(rows)>=500:break
        elif kind=='tasks':
            for r in db.execute('SELECT id,data FROM tasks ORDER BY rowid DESC LIMIT 5000'):
                value=json.loads(r['data']);done=bool(value.get('completed'))
                if mode=='active'and done or mode=='done'and not done:continue
                if query and query not in(value.get('title','')+' '+value.get('body','')).casefold():continue
                rows.append({'id':r['id'],'title':value.get('title','Без названия'),'date':fmt(value.get('start_at')or value.get('planned_date')),'status':'Завершено'if done else'В работе'})
                if len(rows)>=500:break
        else:
            for r in db.execute('SELECT id,name,status,saved,error,warning FROM repos ORDER BY name LIMIT 2000'):
                if query and query not in r['name'].casefold():continue
                rows.append({'id':str(r['id']),'title':r['name'],'date':fmt(r['saved']),'status':{'queued':'В очереди','running':'Копирование','ok':'Актуальна','saved':'Сохранена','error':'Ошибка','empty':'Пустой'}.get(r['status'],r['status'])})
    return {'rows':rows,'message':str(len(rows))+' записей'+(' • уточните поиск, чтобы увидеть остальные'if len(rows)==500 else'')}
def record(meta,params):
    ident=str(params.get('id',''));kind=meta['kind']
    if kind=='custom':
        base=custom_data_directory(meta).resolve();path=(base/ident).resolve()
        if not path.is_relative_to(base)or not path.is_file()or Path(ident).is_absolute():raise ValueError('Неверный файл данных.')
        if path.suffix in('.db','.sqlite','.sqlite3'):
            parts=[]
            with closing(database(path))as db:
                tables=[r[0]for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT20".replace('LIMIT20','LIMIT 20'))]
                for table in tables:
                    if re.search(r'(?i)(token|secret|password|session|auth)',table):continue
                    values=[]
                    for row in db.execute('SELECT * FROM "'+table.replace('"','""')+'" LIMIT 100'):
                        value={}
                        for key in row.keys():
                            v=row[key]
                            if re.search(r'(?i)(token|secret|password|api_key|cookie)',key):v='[скрыто]'
                            elif isinstance(v,bytes):v='<двоичные данные: '+str(len(v))+' Б>'
                            value[key]=v
                        values.append(value)
                    parts.append(table+'\n'+json.dumps(values,ensure_ascii=False,indent=2))
            body='\n\n'.join(parts)[:500000]
        else:
            if path.stat().st_size>512000:raise ValueError('Этот файл слишком большой для встроенного чтения.')
            body=path.read_text(encoding='utf-8',errors='replace')
            if path.suffix=='.json':
                try:body=json.dumps(json.loads(body),ensure_ascii=False,indent=2)
                except ValueError:pass
            body=redact(body)
        return {'title':path.name,'subtitle':'Данные вашей службы • только чтение','text':body,'id':ident}
    with closing(database(selected_database(meta,params)))as db:
        if kind=='journal':
            uuid.UUID(ident);r=db.execute('SELECT * FROM entries WHERE id=? AND deleted=0',(ident,)).fetchone()
            if not r:raise ValueError('Запись больше не доступна.')
            return {'title':r['title'],'subtitle':fmt(r['created_at'])+' • '+(r['category']or'Без категории'),'text':r['text'],'id':ident}
        if kind=='tasks':
            uuid.UUID(ident);r=db.execute('SELECT data FROM tasks WHERE id=?',(ident,)).fetchone()
            if not r:raise ValueError('Дело больше не доступно.')
            v=json.loads(r['data']);lines=['Завершено'if v.get('completed')else'В работе']
            for key,label in [('planned_date','Запланировано'),('start_at','Начало'),('duration_minutes','Минут'),('category','Категория')]:
                if v.get(key)is not None:lines.append(label+': '+str(v[key]))
            return {'title':v.get('title','Дело'),'subtitle':' • '.join(lines),'text':v.get('body')or'Описание не добавлено.','id':ident}
        if kind=='vault':
            r=db.execute('SELECT name,status,checked,saved,branch,commit_id,commit_date,message,error,warning FROM repos WHERE id=?',(int(ident),)).fetchone()
            if not r:raise ValueError('Репозиторий не найден.')
            text='\n\n'.join(k+': '+str(r[k])for k in r.keys()if r[k]is not None and k!='name')
            return {'title':r['name'],'subtitle':'Локальная копия GitHub','text':redact(text),'id':ident}
    raise ValueError('Просмотр данных этой службы не поддерживается.')
def backup_path(meta,name):
    if meta['kind']not in('journal','tasks')or not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',str(name)):raise ValueError('Неверная копия.')
    sys.path.insert(0,str(Path(__file__).resolve().parent));import backup as backup_module
    backup_module.ROOT=ROOT
    for base in [Path(backup_module.policy(meta['kind'])['destination']),meta['base']/'Backups']:
        path=base/name
        if not path.is_symlink()and path.is_dir()and path.resolve().parent==base.resolve():return path
    raise ValueError('Копия недоступна.')
def list_backups(meta,params):
    if meta['kind']=='vault':
        result=list_records(meta,params)
        for row in result['rows']:row.update(complete=True,vault=True,size=0)
        result['message']='Сохранённые GitHub-проекты. Можно проверить историю, читать файлы и сохранить отдельную копию.'
        return result
    if meta['kind']not in('journal','tasks'):return {'rows':[],'message':'У этой службы нет отдельного формата резервных копий.'}
    rows=[];base=meta['base']/'Backups'
    for p in sorted(base.glob('*'),reverse=True)[:200]:
        if not p.is_dir()or p.is_symlink():continue
        try:
            marker=read_plist(p/'COMPLETE.plist');files=marker.get('files',[])
            complete=marker.get('verified')is True and bool(files)and all((p/n).is_file()for n in files)
        except (OSError,ValueError):complete=False;files=[]
        size=sum(x.stat().st_size for x in p.glob('*.sqlite3')if x.is_file())
        try:date=datetime.strptime(p.name,'%Y%m%dT%H%M%S-%fZ').replace(tzinfo=ZoneInfo('UTC')).astimezone(TZ).strftime('%d.%m.%Y %H:%M:%S')
        except ValueError:date=p.name
        rows.append({'id':p.name,'title':date,'date':'Проверена при создании'if complete else'Нет подтверждения','status':str(len(files))+' базы','size':size,'complete':complete})
    return {'rows':rows,'message':'Копии создаются после включения и по факту дня работы. Ошибки повторяются при следующей проверке.'}
def verify_backup(meta,params):
    folder=backup_path(meta,params.get('snapshot',''));files=['journal.sqlite3','journal.agent.sqlite3']if meta['kind']=='journal'else['spisok.sqlite3']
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
    text=re.sub(r'(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}',r'\1[скрыто]',text)
    text=re.sub(r'''(?ix)((?:password|passwd|api[_-]?key|access[_-]?token|token|secret|authorization)["']?\s*[:=]\s*["']?)([^\s,"'};]+)''',r'\1[скрыто]',text)
    text=re.sub(r'gh[pousr]_[A-Za-z0-9_]{15,}|github_pat_[A-Za-z0-9_]{15,}','[скрыто]',text)
    return text
def logs(meta,params):
    source=params.get('source','all');lines=[]
    for i,item in enumerate(meta['logs']):
        if source not in('all',str(i)):continue
        try:
            with open(item['path'],'rb')as f:
                f.seek(0,2);size=f.tell();f.seek(max(0,size-128_000));text=f.read(128_000).decode('utf-8','replace')
                if size>128_000:text=text.partition('\n')[2]
            lines+=['— '+item['name']+' —']+text.splitlines()[-1000:]
        except PermissionError:lines.append('Этот журнал требует доступа администратора. Его содержимое не запрашивалось от root.')
        except FileNotFoundError:lines.append('Сообщений пока нет.')
    if params.get('network'):
        for p in publications(meta,params)['rows']:
            try:
                states=read_plist(SUPPORT/'EngineState.plist').get('profiles',{})
                lines+=['— Публикация —']+[states.get(p['profile_id'],{}).get('log','Нет событий публикации.')]
            except OSError:pass
    text=redact('\n'.join(lines));query=str(params.get('search','')).casefold()[:500]
    result=[]
    for line in text.splitlines():
        if query and query not in line.casefold():continue
        if params.get('errors')and not any(x in line.casefold()for x in('error','exception','traceback','failed','warning','ошиб','не удалось','отказ')):continue
        result.append(line)
    return {'text':'\n'.join(result[-1500:])or'Сообщений по выбранному фильтру нет.','message':'Последние сообщения • пароли и ключи скрываются','sources':meta['logs']}
EXTENSIONS={'.py','.m','.h','.inc','.sh','.md','.txt','.js','.mjs','.html','.css','.yaml','.yml','.toml','.json','.c','.cpp','.plist'}
EXCLUDED={'.git','.venv','venv','vendor','node_modules','__pycache__','Data','Config','private','.Migration'}
def vault_folder(meta,ident):
    if meta['kind']!='vault':raise ValueError('Это не архив RepoVault.')
    with closing(database(meta['db']))as db:row=db.execute('SELECT name FROM repos WHERE id=?',(int(ident),)).fetchone()
    if not row or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',row[0]):raise ValueError('Репозиторий не найден.')
    path=VAULT_COPIES/row[0]
    if not path.resolve().is_relative_to(VAULT_COPIES.resolve()):raise ValueError('Неверный путь архива.')
    return path

def vault_check(meta,params):
    if meta['kind']!='vault':raise ValueError('Это не RepoVault.')
    ident=int(params.get('id','0'))
    with closing(sqlite3.connect(meta['db'],timeout=5))as db:
        if ident:db.execute("UPDATE repos SET next_check=0,status='queued' WHERE id=? AND enabled=1",(ident,))
        else:db.execute("UPDATE repos SET next_check=0,status='queued' WHERE enabled=1")
        db.commit()
    return {'message':'Проверка копии поставлена в очередь RepoVault. Результат появится после работы сервера.'}

def vault_verify(meta,params):
    import subprocess
    folder=vault_folder(meta,params.get('id',''))
    result=subprocess.run(['/opt/local/bin/git','-C',str(folder/'history.git'),'fsck','--connectivity-only','--no-dangling'],capture_output=True,timeout=90)
    if result.returncode:raise ValueError('Git обнаружил проблему. Посмотрите журнал RepoVault; файлы не изменялись.')
    return {'message':'Сохранённая история Git прошла проверку связности. Сеть не использовалась.'}

def vault_export(meta,params):
    folder=vault_folder(meta,params.get('id',''));source=(folder/'current').resolve()
    if not source.is_dir()or not source.is_relative_to(folder.resolve()):raise ValueError('Готовых исходников в этой копии пока нет.')
    dest=Path(str(params.get('destination','')))
    if not dest.is_absolute()or not dest.parent.is_dir()or dest.exists()or dest.is_symlink():raise ValueError('Выберите новое имя для сохраняемой папки.')
    shutil.copytree(source,dest,symlinks=True);dest.chmod(0o700)
    return {'message':'Копия сохранена. Исходный архив RepoVault не изменялся.'}

def source_files(meta,params):
    if meta['kind']=='system':return {'rows':[{'id':'@service','title':'Как работает эта служба','date':'','status':''}],'message':'Сведения о системной службе • без редактирования внутренних файлов'}
    if meta['kind']=='vault'and params.get('repo_id'):
        folder=vault_folder(meta,params['repo_id']);source=(folder/'current').resolve()
        if not source.is_relative_to(folder.resolve()):raise ValueError('Неверный путь сохранённых исходников.')
        meta=dict(meta,source=source)
    base=meta['source'];query=str(params.get('search','')).casefold()[:300];rows=[]
    if not base.exists():return {'rows':[],'message':'Исходники службы не найдены.'}
    for directory,dirs,files in os.walk(base,followlinks=False):
        dirs[:]=sorted(d for d in dirs if d not in EXCLUDED and not d.startswith('.'))
        for name in sorted(files):
            p=Path(directory)/name;relative=str(p.relative_to(base))
            if p.suffix not in EXTENSIONS or p.is_symlink()or re.search(r'(?i)(secret|password|credential|api-token|github-token|\.env)',relative):continue
            if query and query not in relative.casefold():continue
            rows.append({'id':relative,'title':relative,'date':'','status':''})
            if len(rows)>=500:return {'rows':rows,'message':'Первые500 файлов. Уточните поиск.'}
    return {'rows':rows,'message':'Только чтение • секретные файлы и базы не показываются'}
def source_file(meta,params):
    relative=params.get('id','')
    if meta['kind']=='system'and relative=='@service':
        d=meta['job'];program=(d.get('ProgramArguments')or['Не указана'])[0]
        return {'title':'Сведения о службе','subtitle':meta['label'],'text':'Программа: '+program+'\n\nЭта служба управляется launchd. Её состояние и сообщения доступны в разделах Обзор и Журналы. Системные файлы не нужно менять для обычной работы.'}
    if meta['kind']=='vault'and params.get('repo_id'):
        folder=vault_folder(meta,params['repo_id']);source=(folder/'current').resolve()
        if not source.is_relative_to(folder.resolve()):raise ValueError('Неверный путь сохранённых исходников.')
        meta=dict(meta,source=source)
    base=meta['source'].resolve();p=(base/relative).resolve()
    if p.suffix not in EXTENSIONS or not p.is_relative_to(base)or any(x in EXCLUDED for x in Path(relative).parts)or re.search(r'(?i)(secret|password|credential|api-token|github-token|\.env)',relative):raise ValueError('Этот файл не доступен для просмотра.')
    with p.open('rb')as f:data=f.read(512_001)
    if len(data)>512_000:raise ValueError('Файл больше512КБ. Откройте его в отдельном редакторе.')
    return {'title':p.name,'subtitle':relative,'text':data.decode('utf-8','replace'),'path':str(p)}
def publications(meta,params):
    try:profiles=read_plist(SUPPORT/'Profiles.plist')
    except FileNotFoundError:profiles=[]
    try:urls=read_plist(SUPPORT/'CurrentURLs.plist')
    except FileNotFoundError:urls={}
    try:states=read_plist(SUPPORT/'EngineState.plist').get('profiles',{})
    except FileNotFoundError:states={}
    kind=meta['kind'];rows=[]
    port={'journal':8787,'tasks':8788,'vault':18443}.get(kind,int(meta['job'].get('EnvironmentVariables',{}).get('ARTEMLAB_SERVICE_PORT',0)))
    for p in profiles:
        adapter=p.get('adapter');matches=adapter=='personal-apps'and kind in('journal','tasks')or adapter=='repovault'and kind=='vault'or not adapter and (p.get('serviceLabel')==meta['job'].get('Label') if p.get('serviceLabel') else p.get('port')==port and port>0)
        if not matches:continue
        route_guid='1a084e3a-3220-4e57-a617-08bc793a3cfd'if kind=='journal'else'c3a3beee-1c80-4907-a729-72ff858d54da'if kind=='tasks'else''
        if adapter=='personal-apps'and route_guid in p.get('removedRoutes',[]):continue
        identity=p['id'];statpath=SUPPORT/'Statistics'/(identity+'.plist')
        try:st=read_plist(statpath);live=__import__('time').time()-st['updated']<15 and any(r.get('connected')for r in st.get('routes',{}).values()if r.get('local_port')==port)
        except (OSError,ValueError,KeyError):live=False
        url=URLS.get(kind,urls.get(identity,''));state=states.get(identity,{})
        status='Подключено'if live else state.get('status','Отключено')
        if adapter=='personal-apps'and not live:status='Отключено'if('1a084e3a-3220-4e57-a617-08bc793a3cfd'if kind=='journal'else'c3a3beee-1c80-4907-a729-72ff858d54da')in p.get('disabledRoutes',[])else'Соединение ещё не установлено'
        rows.append({'id':identity,'profile_id':identity,'title':service_display_name(meta['label'],meta['job'].get('Comment',p.get('name','Публикация'))),'url':url,'date':status,'status':'Собственный вход приложения'if p.get('applicationAuth')else'Публичный доступ'if p.get('public')else'Вход CloudPub','connected':live,'port':port,'adapter':adapter or'','route_guid':('1a084e3a-3220-4e57-a617-08bc793a3cfd'if kind=='journal'else'c3a3beee-1c80-4907-a729-72ff858d54da'if kind=='tasks'else'')})
    return {'rows':rows,'message':'Адреса доступны, когда Mac включён и CloudPub подключён.','port':port}
def overview(meta,params):
    pub=publications(meta,params);port=pub['port'];series=[];current={};activity=[];counts=[]
    for p in pub['rows']:
        path=SUPPORT/'Statistics'/(p['profile_id']+'.plist')
        try:
            st=read_plist(path)
            for row in st.get('routes',{}).values():
                if row.get('local_port')==port:current=row
            history=SUPPORT/'Statistics'/(p['profile_id']+'.history.jsonl')
            previous=None
            if history.exists():
                for line in history.read_text().splitlines()[-1000:]:
                    try:sample=json.loads(line)
                    except ValueError:continue
                    if sample.get('since')!=st.get('since'):continue
                    row=next((r for r in sample.get('routes',{}).values()if r.get('local_port')==port),None)
                    if not row:continue
                    if previous:
                        dt=sample['t']-previous[0]
                        if 0<dt<=60 and sample.get('since')==previous[2]:series.append({'t':sample['t'],'in':max(0,row['bytes_in']-previous[1]['bytes_in'])/dt,'out':max(0,row['bytes_out']-previous[1]['bytes_out'])/dt,'active':row.get('active',0)})
                    previous=(sample['t'],row,sample.get('since'))
        except (OSError,ValueError,KeyError):pass
    days={(datetime.now(TZ).date()-timedelta(days=i)).isoformat():0 for i in range(13,-1,-1)}
    try:
        with closing(database(meta['db']))as db:
            if meta['kind']=='journal':
                counts=[{'label':'Записей','value':db.execute('SELECT count(*) FROM entries WHERE deleted=0').fetchone()[0]},{'label':'В архиве','value':db.execute('SELECT count(*) FROM entries WHERE deleted=0 AND archived=1').fetchone()[0]}]
                for r in db.execute('SELECT created_at FROM entries WHERE deleted=0'):
                    key=datetime.fromisoformat(str(r[0]).replace('Z','+00:00')).astimezone(TZ).date().isoformat()
                    if key in days:days[key]+=1
            elif meta['kind']=='tasks':
                values=[json.loads(r[0])for r in db.execute('SELECT data FROM tasks')];counts=[{'label':'Дел','value':len(values)},{'label':'Завершено','value':sum(bool(x.get('completed'))for x in values)}]
                for v in values:
                    when=str(v.get('completed_at')or'');key=datetime.fromisoformat(when.replace('Z','+00:00')).astimezone(TZ).date().isoformat()if when else''
                    if v.get('completed')and key in days:days[key]+=1
            elif meta['kind']=='vault':counts=[{'label':'Репозиториев','value':db.execute('SELECT count(*) FROM repos').fetchone()[0]},{'label':'С копией','value':db.execute('SELECT count(*) FROM repos WHERE saved IS NOT NULL').fetchone()[0]}]
    except (OSError,sqlite3.Error,TypeError):pass
    activity=[{'label':key[8:10]+'.'+key[5:7],'value':value}for key,value in days.items()]if meta['kind']in('journal','tasks')else[]
    return {'traffic':current,'series':series[-180:],'activity':activity,'counts':counts,'activity_title':'Записи за14дней'if meta['kind']=='journal'else'Завершённые дела за14дней'if meta['kind']=='tasks'else'','message':'График — реальные данные туннеля; история начинает накапливаться после обновления клиента.'}
def restore_data(meta,params):
    if meta['kind']=='custom':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import backup as backup_module
        import contextlib,io
        key='custom-'+meta['label'].removeprefix('home.artemlab.user.')
        identity=params.get('snapshot','')
        if not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',identity):raise ValueError('Неверная копия.')
        backup_module.ROOT=ROOT;backup_module.refresh_apps()
        source=None
        for archive in (Path(backup_module.policy(key)['destination']),meta['base']/'Backups'):
            candidate=archive/identity
            if not candidate.is_symlink()and backup_module.complete(key,candidate):
                source=candidate;break
        if source is None:raise ValueError('Копия не проверена.')
        tools=ROOT/'Tools'
        with(tools/'Backup.lock').open('a+b')as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            with contextlib.redirect_stdout(io.StringIO()):safety=backup_module.backup(key)
            backup_module.generic_backup.restore(source,backup_module.data_directory(key))
        return {'message':'Папка данных восстановлена; предварительная копия сохранена.','safety_backup':safety.name}

    # The privileged helper stops only the chosen launchd job, then runs this as artem.
    # This function never changes services or credentials.
    if meta['kind']not in('journal','tasks'):raise ValueError('Нет поддерживаемого формата восстановления.')
    verify_backup(meta,params)
    folder=backup_path(meta,params.get('snapshot',''));files=['journal.sqlite3','journal.agent.sqlite3']if meta['kind']=='journal'else['spisok.sqlite3']
    tools=ROOT/'Tools';tools.mkdir(parents=True,exist_ok=True,mode=0o700)
    sys.path.insert(0,str(Path(__file__).resolve().parent));import backup as backup_module
    previous_root=backup_module.ROOT;backup_module.ROOT=ROOT
    with (tools/'Backup.lock').open('a+b')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        import contextlib,io
        with contextlib.redirect_stdout(io.StringIO()):safety=backup_module.backup(meta['kind'])
        staging=meta['base']/'Data'/('.restore-'+str(uuid.uuid4()));staging.mkdir(mode=0o700)
        replaced=[]
        try:
            for name in files:
                shutil.copyfile(folder/name,staging/name);os.chmod(staging/name,0o600)
            for name in files:
                with closing(database(staging/name))as check:
                    if check.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Проверка подготовленных файлов не пройдена.')
            for name in files:
                destination=meta['base']/'Data'/name
                replaced.append(name)
                for suffix in('-wal','-shm','-journal'):Path(str(destination)+suffix).unlink(missing_ok=True)
                os.replace(staging/name,destination)
        except Exception:
            for name in replaced:
                rollback=staging/(name+'.rollback');shutil.copyfile(safety/name,rollback);os.replace(rollback,meta['base']/'Data'/name)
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
    functions={'records':list_records,'record':record,'backups':list_backups,'verify-backup':verify_backup,'logs':logs,'sources':source_files,'source':source_file,'publications':publications,'overview':overview,'restore-data':restore_data,'vault-check':vault_check,'vault-verify':vault_verify,'vault-export':vault_export}
    if action not in functions:raise ValueError('Неизвестное действие.')
    result=functions[action](metadata(label),params);result['ok']=True
    sys.stdout.buffer.write(plistlib.dumps(result,fmt=plistlib.FMT_BINARY))
if __name__=='__main__':
    try:main()
    except Exception as e:
        message=str(e)if isinstance(e,ValueError)else'Не удалось прочитать данные. Проверьте доступность файлов службы.'
        sys.stdout.buffer.write(plistlib.dumps({'ok':False,'error':message},fmt=plistlib.FMT_BINARY));sys.exit(1)
