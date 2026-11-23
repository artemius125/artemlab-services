#!/opt/local/bin/python3.12
"""Online snapshots, one shared policy for automatic and manual copies."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
import os,sqlite3,shutil,sys,plistlib,fcntl,re,tempfile,uuid,json,tarfile
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generic_backup
from service_catalog import APPLICATIONS, LABELS

ROOT=Path.home()/'Servers'
JOBS=Path('/Library/LaunchDaemons')
BUILTINS = {
    app['id']: (app['folder'],list(app['databases']))
    for app in APPLICATIONS.values() if app['folder']
}
APPS=BUILTINS.copy()
SNAPSHOT_NAME=re.compile(r'\d{8}T\d{6}-\d{6}Z')

def refresh_apps():
    found=BUILTINS.copy()
    custom=ROOT/'Custom'
    for folder in custom.iterdir() if custom.is_dir() else ():
        if folder.is_symlink() or not folder.is_dir():
            continue
        identity=folder.name
        try:
            if str(uuid.UUID(identity))!=identity:
                continue
        except ValueError:
            continue
        found['custom-'+identity]=('Custom/'+identity,[])
    APPS.update(found)
    for key in tuple(APPS):
        if key not in found:
            APPS.pop(key,None)

def data_directory(key):
    folder=ROOT/APPS[key][0]
    if key.startswith('custom-'):
        for config_path in (folder/'Runtime.plist',folder/'Service.plist'):
            if config_path.is_symlink():
                raise ValueError('Недопустимая ссылка на настройки службы.')
            if config_path.is_file():
                config=plistlib.loads(config_path.read_bytes())
                return Path(config.get('data_directory') or folder/'Data')
    return folder/'Data'

def application_state(key):
    label=LABELS.get(key) or 'home.artemlab.user.'+key.removeprefix('custom-')
    installed=(JOBS/(label+'.plist')).is_file()
    directory=data_directory(key)
    files=APPS[key][1]
    present=any((directory/name).is_file() for name in files) if files else directory.is_dir()
    return {'installed':installed,'data_present':present,'orphaned':not installed and present}

def read_mapping(path):
    try:
        return plistlib.loads(path.read_bytes())
    except FileNotFoundError:
        return {}

def state_for(key):
    return read_mapping(ROOT/'Tools/Backup-state.plist').get(key,{})

def legacy_archive_since(key, stored, saved):
    if 'archive_orphaned' in stored or application_state(key)['installed']:
        return ''
    migrated=saved.get('legacy_archive_since')
    if isinstance(migrated,str) and migrated:
        return migrated
    previous=Path(saved.get('directory','/nonexistent'))
    if ('installed' not in saved and isinstance(saved.get('success_utc'),str)
        and SNAPSHOT_NAME.fullmatch(previous.name) and complete(key,previous)):
        return saved['success_utc']
    return ''

def policy_details(key):
    stored=read_mapping(ROOT/'Tools/Backup-policy.plist').get(key,{})
    since=legacy_archive_since(key,stored,state_for(key))
    defaults={'enabled':True,'interval_hours':24,'retention_days':0,'max_bytes':0,
              'archive_orphaned':bool(since),'destination':str(default_destination(key))}
    return validate_policy({**defaults,**stored},require_available=False),since

def policy(key):
    cfg,_=policy_details(key)
    return cfg

def default_destination(key):
    return ROOT/APPS[key][0]/'Backups'

def destination_access(key,cfg):
    target=Path(cfg['destination'])
    if target==default_destination(key) and not target.exists():
        return target.parent
    return target

def validate_policy(value, *, require_available=True):
    value={'max_bytes':0,'archive_orphaned':False,**value}
    if type(value.get('enabled'))is not bool or type(value['archive_orphaned']) is not bool:
        raise ValueError('Неверный режим копирования.')
    if type(value.get('interval_hours'))is not int or value.get('interval_hours')not in(1,6,12,24,48,168):raise ValueError('Выберите частоту копирования.')
    if type(value.get('retention_days'))is not int or value.get('retention_days')not in(0,7,30,90,365):raise ValueError('Выберите срок хранения.')
    if type(value['max_bytes']) is not int or not 0<=value['max_bytes']<=2**63-1:
        raise ValueError('Укажите неотрицательный лимит места в байтах.')
    p=Path(value.get('destination',''))
    if not p.is_absolute() or p.is_symlink() or (p.exists() and not p.is_dir()):
        raise ValueError('Выберите папку для копий.')
    if require_available and not p.parent.is_dir():
        raise ValueError('Выберите существующую родительскую папку для копий.')
    target=p.resolve()
    # Reject paths inside a working tree and paths whose snapshots would contain it.
    for key,(folder,_) in tuple(APPS.items()):
        protected_paths=(data_directory(key),ROOT/folder/'Config',ROOT/folder/'Source')
        for path in protected_paths:
            protected=path.resolve()
            if target.is_relative_to(protected) or protected.is_relative_to(target):
                raise ValueError('Папка копий должна быть отделена от рабочих данных, настроек и исходников.')
    return {k:value[k] for k in ('enabled','interval_hours','retention_days','destination','archive_orphaned','max_bytes')}

def save_policy(key,value):
    tools=ROOT/'Tools';tools.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (tools/'Backup.lock').open('a+b')as lock:
        os.chmod(tools/'Backup.lock',0o600);fcntl.flock(lock,fcntl.LOCK_EX)
        path=tools/'Backup-policy.plist'
        try:all_policies=plistlib.loads(path.read_bytes())
        except FileNotFoundError:all_policies={}
        value=validate_policy(value)
        destinations = tools/'Backup-destinations.plist'
        history = read_mapping(destinations)
        known = set(history.get(key, ()))
        old_destination = all_policies.get(key, {}).get('destination')
        if old_destination:
            known.add(old_destination)
        known.add(value['destination'])
        history[key] = sorted(known)
        atomic_plist(destinations, history)
        all_policies[key]=value;atomic_plist(path,all_policies)
    return value

def atomic_plist(path,value):
    fd,pending=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb')as out:plistlib.dump(value,out)
        os.replace(pending,path)
    finally:
        if os.path.exists(pending):os.unlink(pending)

def snapshot_size(path):
    return sum(child.stat().st_size for child in path.rglob('*')
               if child.is_file() and not child.is_symlink())

def owned_snapshots(key,dest):
    for path in dest.iterdir() if dest.is_dir() else ():
        try:
            marker=path/'COMPLETE.plist'
            if (not SNAPSHOT_NAME.fullmatch(path.name) or path.is_symlink() or
                not path.is_dir() or marker.is_symlink()):
                continue
            metadata=plistlib.loads(marker.read_bytes())
            if isinstance(metadata,dict) and metadata.get('application')==key and metadata.get('verified') is True:
                yield path
        except (OSError,ValueError):
            continue

def cleanup_staging(key,dest):
    # Called under Backup.lock by the scheduled/manual task and the restore helper.
    prefix='.artemlab-backup-staging-'+key+'-'
    for path in dest.glob(prefix+'*'):
        if (re.fullmatch(r'[a-f0-9]{32}',path.name.removeprefix(prefix)) and
            not path.is_symlink() and path.is_dir() and
            path.stat().st_uid==os.geteuid() and path.stat().st_mode&0o777==0o700):
            shutil.rmtree(path)

def backup(key):
    folder,names=APPS[key]
    base=ROOT/folder
    data=data_directory(key)
    cfg=policy(key)
    dest=Path(cfg['destination'])
    if dest==default_destination(key):
        dest.mkdir(exist_ok=True,mode=0o700)
    elif not dest.is_dir():
        raise FileNotFoundError('configured backup destination is missing')
    cleanup_staging(key,dest)
    destination=dest/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-%fZ')
    staging=dest/('.artemlab-backup-staging-'+key+'-'+uuid.uuid4().hex)
    staging.mkdir(mode=0o700)
    try:
        if key.startswith('custom-'):
            generic_backup.snapshot(data,staging)
            if not generic_backup.verify(staging):
                raise ValueError('Проверка подготовленной копии не пройдена.')
        for name in names:
            source=data/name
            if not source.is_file():raise FileNotFoundError('required database is missing')
            with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True))as a,closing(sqlite3.connect(staging/name))as b:
                a.backup(b)
                if b.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('SQLite integrity check failed')
            os.chmod(staging/name,0o600)
        if key == 'tasks':
            generic_backup.clear_task_credentials(staging/'spisok.sqlite3')
        atomic_plist(staging/'COMPLETE.plist',{'verified':True,'files':names,'application':key})
        if cfg['max_bytes']:
            retained=sum(snapshot_size(path) for path in owned_snapshots(key,dest)
                         if not expired(path,cfg['retention_days']) or not complete(key,path))
            if retained+snapshot_size(staging)>cfg['max_bytes']:
                raise ValueError('Новая копия превысит лимит места с учётом срока хранения.')
        if destination.exists():
            raise FileExistsError(destination)
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print('BACKUP_OK',key,destination)
    return destination

def archive_destinations(key):
    current = Path(policy(key)['destination'])
    previous = state_for(key).get('directory')
    history = read_mapping(ROOT/'Tools/Backup-destinations.plist').get(key, ())
    locations = [current, default_destination(key), *(Path(entry) for entry in history)]
    if previous:
        locations.append(Path(previous).parent)
    return tuple(dict.fromkeys(locations))


def snapshot_metadata(key, path):
    # Legacy markers without an owner are valid only in the dedicated app archive.
    if (not path.is_absolute() or path.resolve() != path or
        not SNAPSHOT_NAME.fullmatch(path.name) or not path.is_dir()):
        return None
    marker = path/'COMPLETE.plist'
    if marker.is_symlink():
        return None
    try:
        metadata = plistlib.loads(marker.read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    if not isinstance(metadata, dict):
        return None
    if metadata.get('application') != key and not (
        'application' not in metadata and path.parent == default_destination(key)
    ):
        return None
    return metadata


def complete(key, path, *, deep=True):
    metadata = snapshot_metadata(key, path)
    names = APPS[key][1]
    if not metadata or metadata.get('verified') is not True or metadata.get('files') != names:
        return False
    if not all((path/name).is_file() and not (path/name).is_symlink() for name in names):
        return False
    return not deep or not key.startswith('custom-') or generic_backup.verify(path)


def find_snapshot(key, name):
    if not isinstance(name, str) or not SNAPSHOT_NAME.fullmatch(name):
        raise ValueError('Неверная копия.')
    matches = [base/name for base in archive_destinations(key) if complete(key, base/name, deep=False)]
    if len(matches) != 1 or not complete(key, matches[0]):
        raise ValueError('Проверенная копия недоступна или её имя неоднозначно.')
    return matches[0]

def expired(path,days):
    if not days:
        return False
    try:
        stamp=datetime.strptime(path.name,'%Y%m%dT%H%M%S-%fZ').replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return stamp<datetime.now(timezone.utc)-timedelta(days=days)

def prune(key,current):
    days=policy(key)['retention_days']
    if not days:return
    # Only complete, explicitly tagged copies, after a new success.
    for path in owned_snapshots(key,current.parent):
        try:
            if path!=current and expired(path,days) and complete(key,path):
                shutil.rmtree(path)
        except OSError:
            continue

def remove_owned_tree(path):
    """Remove one managed tree without following a redirected parent."""
    if path.parent.resolve() != path.parent or path.is_symlink():
        raise ValueError(f'Недопустимая ссылка: {path}')
    if path.exists():
        shutil.rmtree(path)


def erase_portable_copy(title):
    export = ROOT.parent/'Серверы для переноса'
    if not export.exists():
        return
    if export.is_symlink():
        raise ValueError('Папка переносимых копий является ссылкой.')
    # The deployed exporter takes its lock in the output root.
    with (export/'.Обновление.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        snapshots = [export/'Готовая копия', export/'Предыдущая копия',
                     *export.glob('.Незавершённая копия-*')]
        for snapshot in snapshots:
            if snapshot.is_symlink():
                raise ValueError(f'Недопустимая ссылка: {snapshot}')
            marker = snapshot/'Состав копии.json'
            if marker.is_symlink():
                raise ValueError(f'Недопустимая ссылка: {marker}')
            manifest = json.loads(marker.read_text()) if marker.is_file() else None
            remove_owned_tree(snapshot/title)
            if manifest is not None:
                remaining = {name: info for name, info in manifest['files'].items()
                             if Path(name).parts[:1] != (title,)}
                if remaining != manifest['files']:
                    manifest['files'] = remaining
                    fd, pending = tempfile.mkstemp(dir=snapshot)
                    try:
                        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                            json.dump(manifest, stream, ensure_ascii=False, indent=2)
                        os.replace(pending, marker)
                    finally:
                        Path(pending).unlink(missing_ok=True)


def erase_migration_copy(key):
    migration = ROOT/'.Migration'
    if not migration.exists():
        return
    if migration.resolve() != migration:
        raise ValueError('Папка миграции является ссылкой.')
    if key == 'tasks':
        names = ('tasks-releases.tar', 'tasks-stage.tgz', 'task-runtime-tests.log')
    else:
        names = ('journal-latest-update.tar', 'journal-small.tgz', 'journal-stage.tgz',
                 'journal-runtime-tests.log')
    for name in names:
        (migration/name).unlink(missing_ok=True)
    remove_owned_tree(migration/'FinalSnapshot'/'final'/key)

    archive = migration/'final-data.tgz'
    if archive.is_symlink():
        raise ValueError('Архив миграции является ссылкой.')
    if not archive.exists():
        return
    fd, pending = tempfile.mkstemp(dir=migration)
    os.close(fd)
    try:
        with tarfile.open(archive, 'r:gz') as source:
            owned = ('final', key)
            members = source.getmembers()
            keep = [item for item in members if Path(item.name).parts[:2] != owned]
            if len(keep) == len(members):
                return
            with tarfile.open(pending, 'w:gz') as output:
                for item in keep:
                    if item.islnk() and Path(item.linkname).parts[:2] == owned:
                        raise ValueError('Архив содержит общую ссылку на данные приложения.')
                    output.addfile(item, source.extractfile(item) if item.isfile() else None)
        os.replace(pending, archive)
    finally:
        Path(pending).unlink(missing_ok=True)


def external_purge_destinations(key, policies, state, history):
    destinations = set(history.get(key, ()))
    current = policies.get(key, {}).get('destination')
    last = state.get(key, {}).get('directory')
    if current:
        destinations.add(current)
    if last:
        destinations.add(str(Path(last).parent))
    for entry in sorted(destinations):
        path = Path(entry)
        if path == default_destination(key):
            continue
        if not path.is_absolute() or path.resolve() != path:
            raise ValueError(f'Недопустимый путь копий: {path}')
        if not path.is_dir() or not os.access(path, os.R_OK | os.W_OK | os.X_OK):
            raise ValueError(f'Подключите доступное хранилище копий перед удалением: {path}')
        yield path


def check_purge_tree(key, base):
    if base.resolve() != base or (base.exists() and not base.is_dir()):
        raise ValueError(f'Недопустимая папка службы: {base}')
    for other in APPS:
        if other == key:
            continue
        other_base = ROOT/APPS[other][0]
        references = [data_directory(other)]
        for config in (other_base/'Runtime.plist', other_base/'Service.plist'):
            if config.is_symlink():
                raise ValueError(f'Недопустимая ссылка: {config}')
            settings = read_mapping(config)
            references.extend(Path(settings[field]) for field in
                              ('working_dir', 'program', 'origin_ca', 'requirements')
                              if settings.get(field))
        if any(path.resolve().is_relative_to(base) or base.is_relative_to(path.resolve())
               for path in references):
            raise ValueError(f'Служба {other} использует папку {base}.')


def purge(label, *, preflight=False):
    """Erase data and copies as the service user, after launchd deregistration."""
    if os.geteuid() == 0 or (not preflight and (JOBS/(label+'.plist')).exists()):
        raise ValueError('Сначала снимите регистрацию службы.')
    refresh_apps()
    key = APPLICATIONS.get(label, {}).get('id')
    if key is None and label.startswith('home.artemlab.user.'):
        identity = label.removeprefix('home.artemlab.user.')
        if str(uuid.UUID(identity)) == identity:
            key = 'custom-'+identity
            APPS.setdefault(key, ('Custom/'+identity, []))
    if key not in APPS and key != 'vault':
        raise ValueError('Неизвестное приложение.')
    tools = ROOT/'Tools'
    with (tools/'Backup.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        policy_path = tools/'Backup-policy.plist'
        state_path = tools/'Backup-state.plist'
        history_path = tools/'Backup-destinations.plist'
        policies, state, history = map(read_mapping, (policy_path, state_path, history_path))
        if key in APPS:
            base = ROOT/APPS[key][0]
            check_purge_tree(key, base)
            data = data_directory(key)
            destinations = tuple(external_purge_destinations(key, policies, state, history))
            if preflight:
                return
            # An imported path carries no proof of ownership. Never erase it.
            if not data.resolve().is_relative_to(base):
                print(f'Подключённая папка сохраняется: {data}', file=sys.stderr)
            for destination in destinations:
                for snapshot in owned_snapshots(key, destination):
                    shutil.rmtree(snapshot)
                cleanup_staging(key, destination)
        else:
            base = ROOT.parent/'Library/Application Support/ArtemLab/RepoVault'
            check_purge_tree(key, base)
            if preflight:
                return
            for path in (Path('/Shared Items/Projects/RepoVault'), Path('/Shared Items/Backups/GitHub'),
                         ROOT.parent/'Library/Logs/ArtemLab/RepoVault'):
                remove_owned_tree(path)
        title = {'journal':'Бортовой журнал', 'tasks':'Список дел',
                 'vault':'Хранилище репозиториев'}.get(key)
        if title:
            erase_portable_copy(title)
        if key in ('journal', 'tasks'):
            erase_migration_copy(key)
        if key.startswith('custom-'):
            pending = ROOT.parent/'Library/Application Support/ArtemLab ServiceDesk/Pending'
            (pending/(key.removeprefix('custom-')+'.plist')).unlink(missing_ok=True)
        name_path = tools/'Service-names.plist'
        names = read_mapping(name_path)
        for path, mapping, entry in ((policy_path, policies, key), (state_path, state, key),
                                     (history_path, history, key), (name_path, names, label)):
            if entry in mapping:
                del mapping[entry]
                atomic_plist(path, mapping)
        (tools/'Events'/(label+'.log')).unlink(missing_ok=True)
        (ROOT/(base.name+'.webloc')).unlink(missing_ok=True)
        remove_owned_tree(base)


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
                app=application_state(key)
                if due and not app['installed'] and not app['data_present']:
                    continue
                cfg,legacy_since=policy_details(key);saved=state.get(key,{});previous=Path(saved.get('directory','/nonexistent'))
                if due and not app['installed'] and not cfg['archive_orphaned']:
                    continue
                try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(saved.get('success_utc',''))).total_seconds()
                except ValueError:age=float('inf')
                # Daily policies keep the existing calendar-day catch-up behavior.
                fresh=saved.get('date')==today if cfg['interval_hours']==24 else age<cfg['interval_hours']*3600
                if due and(not cfg['enabled']or(fresh and complete(key,previous)and previous.parent==Path(cfg['destination']))):continue
                destination=backup(key)
                state[key]={'date':today,'success_utc':datetime.now(timezone.utc).isoformat(),
                            'directory':str(destination),'installed':app['installed']}
                if legacy_since:
                    state[key]['legacy_archive_since']=legacy_since
                atomic_plist(state_path,state);prune(key,destination)
            except Exception as exc:
                failed=True;saved=dict(state.get(key,{}));saved['error']=str(exc) if isinstance(exc,ValueError) else 'Не удалось создать копию. Проверьте папку назначения и свободное место.';saved['error_utc']=datetime.now(timezone.utc).isoformat();state[key]=saved;atomic_plist(state_path,state)
                if not due:raise
                print('BACKUP_FAILED',key,file=sys.stderr)
        if failed:raise RuntimeError('one or more backups failed')
if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] in ('purge', 'purge-preflight'):
        try:
            purge(sys.argv[2], preflight=sys.argv[1] == 'purge-preflight')
        except (OSError, ValueError) as error:
            raise SystemExit(str(error))
    else:
        main()
