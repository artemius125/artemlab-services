"""Root-registered runtime accounts for managed services."""
from pathlib import Path
import os
import plistlib
import pwd
import re
import stat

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
    if user.pw_uid != entry['uid'] or user.pw_gid != entry['gid'] or not 400 <= user.pw_uid < 500:
        raise ValueError('Системная учётная запись службы изменилась.')
    return user


def owned_job(label, job, operator):
    role = runtime_account(label, operator)
    if role:
        return job.get('UserName') == role.pw_name
    return job.get('UserName') == operator
