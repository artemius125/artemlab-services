"""Root-registered runtime accounts for managed services."""
from pathlib import Path
import grp
import os
import plistlib
import pwd
import re
import stat
import subprocess

REGISTRY = Path('/Library/Application Support/ArtemLab/ServiceAccounts.plist')
ROLE = re.compile(r'_al[a-z0-9]+\Z')


DSCL = '/usr/bin/dscl'
NEXT_ACCOUNT_ID = Path('/var/db/artemlab-services/next-account-id')


def directory_call(*args, check=True):
    return subprocess.run(args, capture_output=True, text=True, check=check, timeout=25)


def account_numbers(start=600):
    numbers = set()
    for path, attr in (('/Users', 'UniqueID'), ('/Groups', 'PrimaryGroupID')):
        data = directory_call(DSCL, '.', '-list', path, attr).stdout
        numbers.update(int(row.split()[-1]) for row in data.splitlines() if row.split() and row.split()[-1].isdigit())
    for uid in range(start, 60000):
        if uid not in numbers and not id_in_search_path(pwd.getpwuid, uid) and not id_in_search_path(grp.getgrgid, uid):
            yield uid


def id_in_search_path(lookup, number):
    try:
        lookup(number)
    except KeyError:
        return False
    return True


def create_account(name, records):
    from install_state import atomic_write, root_directory

    root_directory(NEXT_ACCOUNT_ID.parent)
    try:
        fd = os.open(NEXT_ACCOUNT_ID, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        start = 600
    else:
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o077 or info.st_size > 10:
                raise ValueError('Некорректный указатель UID ArtemLab.')
            start = max(600, int(stream.read()))
    uid = next(account_numbers(start), None)
    if uid is None:
        raise ValueError('Нет свободных номеров для новой учётной записи.')
    # Never reassign a UID whose files could still exist outside a managed tree.
    atomic_write(NEXT_ACCOUNT_ID, str(uid + 1).encode())

    for path, key in (('/Groups/', 'PrimaryGroupID'), ('/Users/', 'UniqueID')):
        path += name
        if directory_call(DSCL, '.', '-read', path, check=False).returncode == 0:
            raise ValueError('Учётная запись уже существует вне реестра ArtemLab.')
        directory_call(DSCL, '.', '-create', path, key, str(uid))
        records.append(path)
    for key, value in (('PrimaryGroupID', str(uid)), ('UserShell', '/usr/bin/false'),
                       ('NFSHomeDirectory', '/var/empty'), ('Password', '*'),
                       ('IsHidden', '1'), ('RealName', 'ArtemLab service account')):
        directory_call(DSCL, '.', '-create', '/Users/'+name, key, value)
    entry = pwd.getpwnam(name)
    if (entry.pw_uid, entry.pw_gid) != (uid, uid):
        raise ValueError('Служебная учётная запись не готова.')
    return entry

def registrations():
    try:
        fd = os.open(REGISTRY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o022 or info.st_size > 131072:
            raise ValueError('Некорректный реестр учётных записей служб.')
        return plistlib.load(stream)


def runtime_account(label, operator):
    entry = registrations().get(label)
    if not entry:
        return None
    name = entry['account']
    if entry['operator'] != operator or not ROLE.fullmatch(name):
        raise ValueError('Неожиданный владелец учётной записи службы.')
    user = pwd.getpwnam(name)
    # The old range remains readable so upgrades can migrate existing records.
    registered_id = user.pw_uid > 500 or 400 <= user.pw_uid < 500
    if not registered_id or user.pw_uid != entry['uid'] or user.pw_gid != entry['gid']:
        raise ValueError('Системная учётная запись службы изменилась.')
    return user


def owned_job(label, job, operator):
    role = runtime_account(label, operator)
    if role:
        return job.get('UserName') == role.pw_name and job.get('GroupName', role.pw_name) == role.pw_name
    return job.get('UserName') == operator


def restore_data_access(directory, account):
    """Grant the registered runtime user access before a new data tree is published."""
    if not ROLE.fullmatch(account):
        raise ValueError('Некорректная учётная запись службы.')
    dirs, files = [directory], []
    for folder, children, names in os.walk(directory, followlinks=False):
        for name in children + names:
            path = Path(folder)/name
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                dirs.append(path)
            elif stat.S_ISREG(mode):
                files.append(path)
    dir_acl = 'list,search,readattr,readextattr,readsecurity,add_file,add_subdirectory,delete_child,delete,writeattr,writeextattr,file_inherit,directory_inherit'
    file_acl = 'read,write,append,readattr,writeattr,readextattr,writeextattr,readsecurity,delete'
    for paths, acl in ((dirs, dir_acl), (files, file_acl)):
        for start in range(0, len(paths), 40):
            subprocess.run(['/bin/chmod', '+a', f'user:{account} allow {acl}',
                            *paths[start:start+40]], check=True, timeout=25)
