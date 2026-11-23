#!/opt/local/bin/python3.12 -I
"""Audit or remove named application credentials in completed legacy snapshots."""
from contextlib import closing
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup
from generic_backup import credential_file, credential_path, set_task_credentials, task_credentials

PORTABLE_NAMES = ('Готовая копия', 'Предыдущая копия')
APP_FOLDERS = ('Бортовой журнал', 'Список дел', 'Хранилище репозиториев')
DATA_FOLDERS = {'Данные', 'Настройки', 'Данные и настройки', 'Резервные копии'}


def plain_tree(base):
    if base.is_symlink():
        raise ValueError('Ссылка вместо папки снимка.')
    if not base.is_dir():
        return []
    files = []
    for path in base.rglob('*'):
        if path.is_symlink():
            raise ValueError('Ссылка в снимке.')
        if path.is_file():
            files.append(path)
        elif not path.is_dir():
            raise ValueError('Специальный файл в снимке.')
    return files


def credential_files(base, roots):
    result = []
    for folder in roots:
        for path in plain_tree(folder):
            relative = path.relative_to(base)
            if credential_path(relative) or credential_file(path):
                result.append(path)
    return result


def tasks_has_credentials(path):
    if path.is_symlink() or not path.is_file():
        return False
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        return bool(task_credentials(db))


def redact_database(path):
    # Copy before editing. A portable snapshot can share hard links with an older generation.
    fd, pending = tempfile.mkstemp(prefix='.artemlab-database-', dir=path.parent)
    os.close(fd)
    try:
        shutil.copyfile(path, pending)
        set_task_credentials(pending, [])
        with closing(sqlite3.connect(pending)) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Проверка очищенной базы не пройдена.')
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


def normal_snapshots(apply):
    backup.refresh_apps()
    tools = backup.ROOT/'Tools'
    stats = {'checked': 0, 'credential_files': 0, 'databases': 0, 'unavailable': 0}
    with (tools/'Backup.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for key in ('journal', 'tasks'):
            for archive in backup.archive_destinations(key):
                if not archive.is_dir() or archive.resolve() != archive:
                    if archive != backup.default_destination(key):
                        stats['unavailable'] += 1
                    continue
                for folder in archive.iterdir():
                    if not backup.complete(key, folder, deep=False):
                        continue
                    stats['checked'] += 1
                    candidates = credential_files(folder, (folder/'Config',))
                    direct = folder/'api-token'
                    if direct.is_symlink():
                        raise ValueError('Ссылка вместо файла учётных данных.')
                    if direct.is_file():
                        candidates.append(direct)
                    task_db = folder/'spisok.sqlite3'
                    dirty_db = key == 'tasks' and tasks_has_credentials(task_db)
                    stats['credential_files'] += len(candidates)
                    stats['databases'] += dirty_db
                    if apply:
                        if dirty_db:
                            redact_database(task_db)
                        for path in candidates:
                            path.unlink()
    return stats


def portable_candidates(folder):
    secrets, databases = [], []
    for app in folder.iterdir():
        if unicodedata.normalize('NFC', app.name) not in APP_FOLDERS:
            continue
        roots = [path for path in app.iterdir() if unicodedata.normalize('NFC', path.name) in DATA_FOLDERS]
        secrets.extend(credential_files(app, roots))
        if app.name == 'Список дел':
            for root in roots:
                databases.extend(path for path in plain_tree(root)
                                 if path.name == 'spisok.sqlite3' and tasks_has_credentials(path))
    return secrets, databases


def exporter_module():
    root = Path(__file__).resolve().parent
    source = root/'portable/export_portable.py'
    if not source.is_file():
        source = root/'export-portable.py'
    spec = importlib.util.spec_from_file_location('artemlab_export', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def update_manifest(folder, module):
    reference = folder/'Состав копии.json'
    info = json.loads(reference.read_text())
    info['files'] = module.manifest(folder)
    fd, pending = tempfile.mkstemp(prefix='.artemlab-manifest-', dir=folder)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(info, stream, ensure_ascii=False, indent=2)
        os.replace(pending, reference)
    finally:
        Path(pending).unlink(missing_ok=True)


def portable_snapshots(root, apply):
    module = exporter_module()
    stats = {'checked': 0, 'credential_files': 0, 'databases': 0}
    if not root.is_dir():
        return stats
    if root.is_symlink() or root.resolve() != root:
        raise ValueError('Некорректный путь переносимых копий.')
    with (root/'.Обновление.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for position, name in enumerate(PORTABLE_NAMES):
            target = root/name
            work = root/f'.artemlab-sanitize-{position}'
            previous = work/'original'
            if work.is_symlink() or target.is_symlink():
                raise ValueError('Ссылка вместо снимка или папки миграции.')
            if work.exists():
                if not apply:
                    raise ValueError('Сначала завершите прерванную обработку переносимой копии.')
                if not target.exists() and previous.exists():
                    previous.rename(target)
                if target.exists():
                    module.verify(target)
                shutil.rmtree(work)
            if not target.is_dir():
                continue
            module.verify(target)
            secrets, databases = portable_candidates(target)
            stats['checked'] += 1
            stats['credential_files'] += len(secrets)
            stats['databases'] += len(databases)
            if not apply or not (secrets or databases):
                continue
            work.mkdir(mode=0o700)
            pending = work/'sanitized'
            try:
                shutil.copytree(target, pending, copy_function=os.link)
                for source in secrets:
                    (pending/source.relative_to(target)).unlink()
                for database in databases:
                    redact_database(pending/database.relative_to(target))
                for app in pending.iterdir():
                    if app.is_dir() and (app/'Состав копии.json').is_file():
                        update_manifest(app, module)
                update_manifest(pending, module)
                module.verify(pending)
                target.rename(previous)
                pending.rename(target)
                module.verify(target)
            except BaseException:
                if previous.exists():
                    if target.exists():
                        target.rename(work/'failed')
                    previous.rename(target)
                raise
            shutil.rmtree(work)
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', choices=('scheduled', 'portable'))
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    if os.geteuid() == 0:
        raise SystemExit('Запускайте команду как владелец снимков.')
    result = normal_snapshots(args.apply) if args.scope == 'scheduled' else portable_snapshots(
        Path.home()/'Серверы для переноса', args.apply)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
