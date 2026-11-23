#!/opt/local/bin/python3.12
"""Create verified self-contained application folders without stopping live servers."""
from pathlib import Path
from datetime import datetime, timezone
import argparse, contextlib, fcntl, hashlib, json, os, plistlib, shutil, sqlite3, subprocess, sys, tempfile, unicodedata

NAMES={'journal':('Бортовой журнал','Voice Journal'),'tasks':('Список дел','Task Tracker')}
SKIP={'.DS_Store','__pycache__','.venv','.git','process.lock'}

def sql_backup(source,destination):
    destination.parent.mkdir(parents=True,exist_ok=True)
    with contextlib.closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=30)) as src,contextlib.closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)
        if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Нарушена целостность базы данных.')
    destination.chmod(0o600)

def copy_tree(source,destination,allowed=None,ancestors=(),copied=None):
    # Export verification remains usable when copied as a standalone script.
    tools = Path(__file__).resolve().parent
    sys.path.insert(0, str(tools.parent if tools.name == "portable" else tools))
    from generic_backup import credential_path, credential_file
    return _copy_tree(source,destination,credential_path,credential_file,allowed,ancestors,copied)

def _copy_tree(source,destination,credential_path,credential_file,allowed,ancestors,copied):
    copied={} if copied is None else copied
    source=Path(source);allowed=source.resolve() if allowed is None else allowed;resolved=source.resolve()
    if not resolved.is_relative_to(allowed):raise RuntimeError('Ссылка выходит за пределы сохраняемой папки: '+str(source))
    if resolved in ancestors:raise RuntimeError('Обнаружена циклическая ссылка: '+str(source))
    if source.is_dir():
        destination.mkdir(mode=0o700,parents=True,exist_ok=True)
        for child in sorted(source.iterdir()):
            if child.name in SKIP or credential_path((resolved/child.name).relative_to(allowed)):continue
            # Only SQLite sidecars are redundant with an online database copy.
            # Ordinary files and directories can legitimately share these suffixes.
            if child.is_file()and not child.is_symlink()and child.name.endswith(('-wal','-shm','-journal')):
                database=child.with_name(child.name.rsplit('-',1)[0])
                if database.is_file()and database.resolve().is_relative_to(allowed):
                    with database.open('rb')as stream:
                        if stream.read(16)==b'SQLite format 3\x00':continue
            _copy_tree(child,destination/child.name,credential_path,credential_file,allowed,ancestors+(resolved,),copied)
    elif source.is_file():
        if credential_path(Path(source.name)) or credential_path(resolved.relative_to(allowed)) or credential_file(source):
            return
        with source.open('rb')as f:header=f.read(16)
        if header==b'SQLite format 3\x00':sql_backup(resolved,destination)
        else:
            before=source.stat();identity=(before.st_dev,before.st_ino)
            previous=copied.get(identity)
            if previous and previous[1:]==(before.st_size,before.st_mtime_ns):
                os.link(previous[0],destination)
            else:
                shutil.copy2(source,destination)
                copied[identity]=(destination,before.st_size,before.st_mtime_ns)
            after=source.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise RuntimeError('Файл изменился во время копирования; повторите создание копии.')
            destination.chmod(0o700 if before.st_mode&0o111 else 0o600)
    else:raise RuntimeError('Неподдерживаемый файл: '+str(source))

def digest(path):
    h=hashlib.sha256()
    with path.open('rb')as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def canonical_files(files):
    result={}
    for name,value in files.items():
        key=unicodedata.normalize('NFC',name)
        if key in result:raise RuntimeError('Имена файлов совпадают после нормализации Unicode.')
        result[key]=value
    return result

def manifest(root):
    files={};cache={}
    for p in sorted(root.rglob('*')):
        if not p.is_file()or p.name=='.DS_Store'or p.relative_to(root)==Path('Состав копии.json'):continue
        st=p.stat();identity=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)
        if identity not in cache:cache[identity]=digest(p)
        files[str(p.relative_to(root))]={'bytes':st.st_size,'sha256':cache[identity]}
    return canonical_files(files)

def composed_manifest(root):
    """Reuse newly built child manifests; the final verification rereads bytes."""
    files={}
    for child in sorted(root.iterdir()):
        if child.name in ('.DS_Store','Состав копии.json'):continue
        if child.is_dir():
            child_marker=child/'Состав копии.json'
            for name,entry in json.loads(child_marker.read_text())['files'].items():
                if Path(name).is_absolute()or'..'in Path(name).parts:raise RuntimeError('Неверный путь в составе приложения.')
                files[str(Path(child.name)/name)]=entry
            files[str(child_marker.relative_to(root))]={'bytes':child_marker.stat().st_size,'sha256':digest(child_marker)}
        else:files[child.name]={'bytes':child.stat().st_size,'sha256':digest(child)}
    return canonical_files(files)

def verify(root):
    root=Path(root).resolve();m=json.loads((root/'Состав копии.json').read_text())
    if m.get('format')!=1:raise RuntimeError('Неизвестный формат копии.')
    if any(p.is_symlink()for p in root.rglob('*')):raise RuntimeError('Копия содержит символические ссылки.')
    if manifest(root)!=canonical_files(m['files']):raise RuntimeError('Состав или контрольные суммы копии изменились.')
    databases=0
    for p in root.rglob('*'):
        if not p.is_file():continue
        with p.open('rb')as f:header=f.read(16)
        if header==b'SQLite format 3\x00':
            with contextlib.closing(sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True))as db:
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Нарушена целостность базы.')
            databases+=1
    return {'verified':True,'files':len(m['files']),'sqlite_databases':databases,'symlinks':0}

def readable(app,key):
    out=app/'Для просмотра';out.mkdir()
    primary=app/'Данные'/('journal.sqlite3'if key=='journal'else'spisok.sqlite3')
    with contextlib.closing(sqlite3.connect(primary))as db:
        db.row_factory=sqlite3.Row
        if key=='journal':
            records=[dict(r)for r in db.execute('SELECT * FROM entries')]
            (out/'Записи.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
            # One readable file, retaining deleted/archive flags in JSON above.
            with(out/'Записи.txt').open('w')as f:
                for r in records:
                    f.write(str(r.get('title')or'Без названия')+'\n'+str(r.get('created_at')or'')+'\n'+str(r.get('text')or'')+'\n\n'+'─'*40+'\n\n')
        else:
            records=[json.loads(r['data'])for r in db.execute('SELECT data FROM tasks')]
            (out/'Задачи.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
    for p in out.iterdir():p.chmod(0o600)

def write(path,text):path.write_text(text);path.chmod(0o600)

def application(home,root,key):
    title,folder=NAMES[key];live=home/'Servers'/folder;app=root/title;app.mkdir()
    for old,new in [('Source','Код'),('Data','Данные'),('Config','Настройки')]:
        copy_tree(live/old,app/new)
    if key == 'tasks':
        from generic_backup import clear_task_credentials
        clear_task_credentials(app/'Данные/spisok.sqlite3')
    if key=='tasks':
        support=app/'Служебные компоненты';support.mkdir()
        for name in ['run-task-tls.py','local_journal.py']:copy_tree(home/'Servers/Tools'/name,support/name)
        copy_tree(home/'Servers/Voice Journal/Config/server.crt',app/'Настройки/Сертификат бортового журнала.crt')
    readable(app,key)
    # A launcher for an isolated restore check / manually chosen loopback port.
    launcher='''#!/usr/bin/env python3
from pathlib import Path
import argparse,os,runpy,sys
p=argparse.ArgumentParser(description='Локальный запуск восстановленной копии; основной сервер не изменяется.')
p.add_argument('--port',type=int,required=True);a=p.parse_args();root=Path(__file__).resolve().parent
'''
    if key=='journal':launcher+="sys.argv=[str(root/'Код/journal_server.py'),'--host','127.0.0.1','--port',str(a.port),'--data',str(root/'Данные'),'--cert',str(root/'Настройки/server.crt'),'--key',str(root/'Настройки/server.key')]\nrunpy.run_path(sys.argv[0],run_name='__main__')\n"
    else:
        # Use relative exported locations, retaining the application's source unchanged.
        wrapper=(app/'Служебные компоненты/run-task-tls.py').read_text()
        wrapper=wrapper.replace("base/'Source/server'","base/'Код/server'").replace("base/'Config/server.crt'","base/'Настройки/server.crt'").replace("base/'Config/server.key'","base/'Настройки/server.key'")
        (app/'Служебные компоненты/run-task-tls.py').write_text(wrapper)
        launcher+="os.environ['ARTEMLAB_TASK_ROOT']=str(root)\nos.environ['ARTEMLAB_JOURNAL_CERT']=str(root/'Настройки/Сертификат бортового журнала.crt')\nsys.argv=[str(root/'Служебные компоненты/run-task-tls.py'),'--host','127.0.0.1','--port',str(a.port),'--data',str(root/'Данные'),'--token-file',str(root/'Настройки/token')]\nrunpy.run_path(sys.argv[0],run_name='__main__')\n"
    write(app/'Запустить локально.py',launcher)
    write(app/'ПРОЧИТАЙТЕ.txt',f'''{title} — самостоятельная копия на {datetime.now().astimezone().isoformat(timespec='seconds')}.
Можно скопировать всю эту папку на флешку. Здесь нет ссылок на рабочие каталоги.
Данные — базы SQLite, вложения, файлы обновлений и внутренние данные приложения.
Для просмотра — читаемый экспорт записей/задач. Это представление, не второе хранилище.
Код — исходный код приложения. Настройки содержат публичные сертификаты и обычные файлы конфигурации.
Для запуска подготовьте новый локальный TLS-сертификат и ключ в «Настройки».
Для входа задайте новый токен приложения. Старые копии и учётные данные не переносятся.
Копия содержит частные рабочие данные. Храните её в закрытом хранилище.
Для локальной проверки нужен Python 3.12 с SSL. Например:
/opt/local/bin/python3.12 "Запустить локально.py" --port {18787 if key=='journal'else 18788}
Запуск не устанавливает службу и не создаёт CloudPub-туннель.
Базы скопированы SQLite Online Backup и проверены integrity_check. Несколько баз
снимаются последовательно, общей транзакции между приложениями не существует.
''')

def vault(home,root):
    app=root/'Хранилище репозиториев';app.mkdir()
    copy_tree(Path('/Shared Items/Projects/RepoVault'),app/'Код')
    copy_tree(home/'Library/Application Support/ArtemLab/RepoVault',app/'Данные и настройки')
    archives=app/'Репозитории';archives.mkdir()
    base=Path('/Shared Items/Backups/GitHub')
    for folder in sorted(base.glob('*/*')):
        if not folder.is_dir()or not(folder/'history.git').exists():continue
        dst=archives/folder.parent.name/folder.name;dst.mkdir(parents=True)
        marker=(folder/'current.json').read_bytes()
        current=(folder/'current').resolve(strict=True);copy_tree(current,dst/'Файлы')
        git='/opt/local/bin/git'
        subprocess.run([git,'clone','--mirror','--no-hardlinks',str(folder/'history.git'),str(dst/'История.git')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        subprocess.run([git,'--git-dir='+str(dst/'История.git'),'fsck','--full'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        subprocess.run([git,'--git-dir='+str(dst/'История.git'),'config','--remove-section','remote.origin'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if (dst/'История.git/objects/info/alternates').exists():raise RuntimeError('Архив Git зависит от внешнего хранилища.')
        for name in ['current.json','versions.json','BACKUP.txt']:
            if(folder/name).exists():copy_tree(folder/name,dst/name)
        # Preserve non-current generations (e.g. manual changes), without links.
        for old in sorted((folder/'.trees').iterdir()):
            if old.is_dir()and old.resolve()!=current:copy_tree(old,dst/'Дополнительные сохранённые версии'/old.name)
        if (folder/'current.json').read_bytes()!=marker or(folder/'current').resolve()!=current:raise RuntimeError('RepoVault обновился во время экспорта; повторите копирование.')
    write(app/'ПРОЧИТАЙТЕ.txt','''RepoVault — полная переносимая копия приложения и архива репозиториев.
Репозитории/<владелец>/<название>/Файлы — обычные файлы последнего сохранённого дерева.
История.git — самостоятельный Git-архив всей сохранённой истории, без hardlink/alternates.
Чтобы получить обычный Git-репозиторий: git clone "История.git" "Рабочая копия".
Данные и настройки — проверенная SQLite-база и обычные настройки. Создайте новые учётные данные при установке.
История Git содержит всё, что вошло в коммиты. Храните её как исходные приватные репозитории.
Код — исходники без машинозависимого .venv. Для запуска установите Python 3.12,
зависимости из requirements.lock и Git. Переменные VAULT_STATE и VAULT_ROOT задают
папки данных и архива. Сертификаты/порты и задание launchd требуют адаптации.
Для просмотра и восстановления отдельных репозиториев запуск сервера не требуется.
Это снимок: после создания рабочий RepoVault продолжает меняться независимо.
''')

def create(home,destination):
    home=Path(home).resolve();destination=Path(destination).resolve();destination.mkdir(parents=True,exist_ok=True,mode=0o700)
    with(destination/'.Обновление.lock').open('a+b')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        stage=Path(tempfile.mkdtemp(prefix='.Незавершённая копия-',dir=destination))
        try:
            apps = []
            for key, (title, folder) in NAMES.items():
                if not (home/'Servers'/folder).is_dir():
                    continue
                print('Сохраняю: '+title+'…',file=sys.stderr,flush=True)
                application(home,stage,key)
                apps.append(stage/title)
            if (home/'Library/Application Support/ArtemLab/RepoVault').is_dir():
                print('Сохраняю хранилище репозиториев…',file=sys.stderr,flush=True)
                vault(home,stage)
                apps.append(stage/'Хранилище репозиториев')
            if not apps:
                raise RuntimeError('Нет приложений для копирования.')
            print('Проверяю состав, контрольные суммы и базы данных…',file=sys.stderr,flush=True)
            for app in apps:
                shutil.copy2(Path(__file__),app/'Проверить копию.py')
                write(app/'Состав копии.json',json.dumps({'format':1,'created_utc':datetime.now(timezone.utc).isoformat(),'files':manifest(app)},ensure_ascii=False,indent=2))
            shutil.copy2(Path(__file__),stage/'Проверить копию.py')
            write(stage/'ПРОЧИТАЙТЕ.txt','''Готовая переносимая копия серверных приложений.
Скопируйте нужную папку приложения целиком либо всю эту папку на внешний диск.
Каждое приложение содержит код, данные, настройки и собственную инструкцию.
Это копия на указанную дату, а не работающий сервер. Рабочие папки и launchd не изменены.
Для свежей копии запустите «Обновить переносимую копию.command» уровнем выше.
Данные и настройки приватные. Токены CloudPub из Keychain сюда не экспортируются.
Для проверки: /opt/local/bin/python3.12 "Проверить копию.py" verify .
Проверка сверяет каждый файл по SHA-256 и все SQLite-базы по integrity_check.
Python, macOS, системные библиотеки и Keychain не копируются: это данные и исходники,
а не загрузочный образ Mac и не обещание запуска на любом компьютере одним кликом.
''')
            write(stage/'Состав копии.json',json.dumps({'format':1,'created_utc':datetime.now(timezone.utc).isoformat(),'files':composed_manifest(stage)},ensure_ascii=False,indent=2))
            report=verify(stage)
            final=destination/'Готовая копия';previous=destination/'Предыдущая копия'
            if previous.exists():
                verify(previous);shutil.rmtree(previous)
            if final.exists():
                verify(final);final.rename(previous)
            try:stage.rename(final)
            except BaseException:
                if previous.exists()and not final.exists():previous.rename(final)
                raise
            write(destination/'ПРОЧИТАЙТЕ.txt','''«Готовая копия» — последний успешно проверенный снимок; копируйте её целиком
или отдельную папку приложения внутри. «Предыдущая копия», если есть, — предыдущий снимок.
Дата каждого снимка указана в «Состав копии.json». Обновление выполняется только вручную:
«Обновить переносимую копию.command». Во время обновления прежняя готовая копия доступна.
Рабочие серверы остаются в ~/Servers и /Shared Items; перенос не останавливает их.
Это осознанное разделение: работающий сервер и безопасная папка для переноса.
''')
            return report
        except BaseException:
            if stage.exists():shutil.rmtree(stage)
            raise

def main():
    os.umask(0o077);p=argparse.ArgumentParser();sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('create');a.add_argument('--home',type=Path,default=Path.home());a.add_argument('--destination',type=Path,default=Path.home()/'Серверы для переноса')
    a=sub.add_parser('verify');a.add_argument('folder',type=Path)
    a=p.parse_args();result=create(a.home,a.destination)if a.command=='create'else verify(a.folder)
    print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
