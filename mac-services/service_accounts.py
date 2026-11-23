"""Root-registered runtime accounts for managed services."""
from pathlib import Path
import os
import plistlib
import pwd
import re
import stat
import subprocess

REGISTRY = Path('/Library/Application Support/ArtemLab/ServiceAccounts.plist')
ROLE = re.compile(r'_al[a-z0-9]+\Z')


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
        return job.get('UserName') == role.pw_name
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
