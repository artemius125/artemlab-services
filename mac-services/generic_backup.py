"""Data-only snapshots for declared services; SQLite online copies, no external links."""
from pathlib import Path
import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3


CREDENTIAL_NAMES = re.compile(
    r'^(?:\.env(?:\..*)?|\.netrc|\.npmrc|\.pypirc|'
    r'.*(?:^|[._-])(?:tokens?|secrets?|passwords?|credentials?|api[_-]?keys?)'
    r'(?:[._-].*)?|id_(?:rsa|dsa|ecdsa|ed25519)(?:[._-].*)?)$',
    re.IGNORECASE,
)
PRIVATE_KEY_SUFFIXES = {'.key', '.p12', '.pfx', '.kdbx', '.jks'}
PRIVATE_KEY = re.compile(rb'-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----')


def credential_path(path):
    return any(CREDENTIAL_NAMES.fullmatch(part) or Path(part).suffix.lower() in PRIVATE_KEY_SUFFIXES
               for part in path.parts)


def credential_file(path):
    # Detect PEM blocks in files whose names do not identify them as keys.
    with path.open('rb') as stream:
        return bool(PRIVATE_KEY.search(stream.read(16384)))


def task_credentials(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'").fetchone():
        return []
    return db.execute("SELECT key, value FROM settings WHERE key IN ('ai','journal')").fetchall()


def set_task_credentials(path, credentials):
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'").fetchone():
            if credentials:
                raise ValueError('Формат копии не поддерживает действующие настройки доступа.')
            return
        db.execute('PRAGMA secure_delete=ON')
        db.execute("DELETE FROM settings WHERE key IN ('ai','journal')")
        db.executemany('INSERT INTO settings(key,value) VALUES(?,?)', credentials)
        db.commit()
        db.execute('VACUUM')


def clear_task_credentials(path):
    """Remove Task Tracker integration credentials from a staged SQLite copy."""
    set_task_credentials(path, [])


def digest(path):
    result=hashlib.sha256()
    with Path(path).open('rb')as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):result.update(block)
    return result.hexdigest()

def snapshot(source, destination):
    source=Path(source).resolve();destination=Path(destination)
    if not source.is_dir()or destination.resolve().is_relative_to(source):
        raise ValueError('Папка копий должна находиться вне рабочих данных.')
    entries=[]
    (destination/'Данные').mkdir(mode=0o700)
    for path in sorted(source.rglob('*')):
        relative = path.relative_to(source)
        if credential_path(relative):
            continue
        if path.is_symlink():raise ValueError('В папке данных есть ссылки. Для копирования нужны обычные файлы.')
        if path.is_dir():
            (destination/'Данные'/path.relative_to(source)).mkdir(parents=True,exist_ok=True,mode=0o700)
            continue
        if not path.is_file():raise ValueError('В папке данных есть специальный файл.')
        if credential_file(path):
            continue
        # SQLite auxiliary files are captured by the online backup, not copied separately.
        if path.name.endswith(('-wal','-shm','-journal')):
            base=Path(str(path).rsplit('-',1)[0])
            if base.is_file():
                with base.open('rb')as f:
                    if f.read(16)==b'SQLite format 3\0':continue
        relative=path.relative_to(source);target=destination/'Данные'/relative;target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with path.open('rb')as stream:is_db=stream.read(16)==b'SQLite format 3\0'
        if is_db:
            with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5))as src,contextlib.closing(sqlite3.connect(target))as dst:
                src.backup(dst)
                if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Проверка SQLite не пройдена.')
        else:shutil.copy2(path,target)
        os.chmod(target,0o600)
        entries.append(dict(path=str(relative),sha256=digest(target),sqlite=is_db))
    manifest=destination/'Состав.json';manifest.write_text(json.dumps(dict(version=1,files=entries),ensure_ascii=False,indent=2),encoding='utf-8');os.chmod(manifest,0o600)
    return entries

def verify(folder):
    folder=Path(folder)
    if folder.is_symlink():return False
    folder=folder.resolve()
    try:
        manifest=json.loads((folder/'Состав.json').read_text(encoding='utf-8'))
        if not isinstance(manifest,dict)or manifest.get('version')!=1 or not isinstance(manifest.get('files'),list):return False
        tree=folder/'Данные'
        if tree.is_symlink()or not tree.is_dir():return False
        actual=set()
        for path in tree.rglob('*'):
            if path.is_symlink():return False
            if path.is_dir():continue
            if not path.is_file():return False
            actual.add(str(path.relative_to(tree)))
        expected=set()
        for row in manifest['files']:
            if not isinstance(row,dict)or not isinstance(row.get('path'),str)or type(row.get('sqlite'))is not bool:return False
            relative=Path(row['path'])
            if relative.is_absolute()or'..'in relative.parts or not relative.parts or str(relative)in expected:return False
            expected.add(str(relative))
            target=folder/'Данные'/relative
            if any(p.is_symlink()for p in(target,*target.parents))or not target.is_file():return False
            if digest(target)!=row['sha256']:return False
            if row['sqlite']:
                with contextlib.closing(sqlite3.connect(target.as_uri()+'?mode=ro&immutable=1',uri=True))as db:
                    if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':return False
        return actual==expected
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):return False

def restore(source, data_directory, *, prepare=None):
    """Service must be stopped by the privileged lifecycle controller first."""
    import tempfile
    import uuid
    source=Path(source)
    data=Path(data_directory)
    if data.is_symlink()or not data.is_dir()or not verify(source):raise ValueError('Проверьте папку данных и выбранную копию.')
    stage=Path(tempfile.mkdtemp(prefix='.artemlab-restore-',dir=data.parent))
    previous=data.with_name('.'+data.name+'-before-restore-'+uuid.uuid4().hex)
    moved=False
    try:
        shutil.copytree(source/'Данные',stage/'Данные',symlinks=True)
        shutil.copy2(source/'Состав.json',stage/'Состав.json')
        if not verify(stage):raise ValueError('Подготовленная копия повреждена.')
        for copied in (stage/'Данные').rglob('*'):
            if copied.is_file() and (credential_path(copied.relative_to(stage/'Данные')) or credential_file(copied)):
                copied.unlink()
        for live in data.rglob('*'):
            if not live.is_file() or live.is_symlink():
                continue
            relative = live.relative_to(data)
            if credential_path(relative) or credential_file(live):
                target = stage/'Данные'/relative
                if target.exists() and not target.is_file():
                    raise ValueError('Путь действующего секрета занят в копии.')
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shutil.copy2(live, target)
        if prepare is not None:
            prepare(stage/'Данные')
        data.rename(previous);moved=True
        try:(stage/'Данные').rename(data)
        except BaseException:
            previous.rename(data);moved=False;raise
        shutil.rmtree(previous);moved=False
    finally:
        shutil.rmtree(stage,ignore_errors=True)
        if moved and not data.exists():previous.rename(data)
