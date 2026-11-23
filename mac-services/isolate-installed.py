#!/opt/local/bin/python3.12 -I
"""Move the declared ArtemLab installations to dedicated local service accounts."""
import argparse
import fcntl
import os
from pathlib import Path
import plistlib
import pwd
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_state import atomic_write
from service_accounts import REGISTRY, registrations

JOBS = Path('/Library/LaunchDaemons')
CONFIG = REGISTRY.with_name('Installation.plist')
TOOLS = Path('/usr/local/libexec')
DSCL = '/usr/bin/dscl'
LAUNCH = '/bin/launchctl'
ROLE_LOCK = Path('/var/db/artemlab-services/mutations.lock')
FILE_READ = 'read,readattr,readextattr,readsecurity'
FILE_WRITE = FILE_READ + ',write,append,writeattr,writeextattr,delete'
DIR_READ = 'list,search,readattr,readextattr,readsecurity'
DIR_WRITE = DIR_READ + ',add_file,add_subdirectory,delete_child,delete,writeattr,writeextattr'
TREE_WRITE = DIR_WRITE + ',file_inherit,directory_inherit'


def call(*args, check=True, timeout=25):
    return subprocess.run(args, capture_output=True, text=True, check=check, timeout=timeout)


def account_number():
    numbers = set()
    for path, attr in (('/Users', 'UniqueID'), ('/Groups', 'PrimaryGroupID')):
        data = call(DSCL, '.', '-list', path, attr).stdout
        numbers.update(int(row.split()[-1]) for row in data.splitlines() if row.split() and row.split()[-1].isdigit())
    return next(uid for uid in range(400, 500) if uid not in numbers)


def create_account(name, records):
    uid = account_number()
    for path, key in (('/Groups/', 'PrimaryGroupID'), ('/Users/', 'UniqueID')):
        path += name
        if call(DSCL, '.', '-read', path, check=False).returncode == 0:
            raise ValueError('Учётная запись уже существует вне реестра ArtemLab.')
        call(DSCL, '.', '-create', path, key, str(uid))
        records.append(path)
    for key, value in (('PrimaryGroupID', str(uid)), ('UserShell', '/usr/bin/false'),
                       ('NFSHomeDirectory', '/var/empty'), ('Password', '*'),
                       ('IsHidden', '1'), ('RealName', 'ArtemLab service account')):
        call(DSCL, '.', '-create', '/Users/'+name, key, value)
    entry = pwd.getpwnam(name)
    if (entry.pw_uid, entry.pw_gid) != (uid, uid):
        raise ValueError('Служебная учётная запись не готова.')
    return entry


def grant(journal, name, rights, paths):
    paths = sorted(set(paths))
    if not paths:
        return
    rule = f'user:{name} allow {rights}'
    for offset in range(0, len(paths), 40):
        batch = [str(path) for path in paths[offset:offset+40]]
        # Record before running chmod so partial changes are also reversible.
        journal.append((rule, batch))
        call('/bin/chmod', '+a', rule, *batch)


def tree(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f'Некорректная папка приложения: {root}')
    dirs, regular, executable = [root], [], []
    for folder, children, files in os.walk(root, followlinks=False):
        for name in children + files:
            path = Path(folder)/name
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                dirs.append(path)
            elif stat.S_ISREG(info.st_mode):
                (executable if info.st_mode & 0o111 else regular).append(path)
            # Symlinks keep their original policy. No target is changed.
    return dirs, regular, executable


def acl_tree(journal, role, operator, root, writable):
    dirs, files, executable = tree(root)
    grant(journal, role, TREE_WRITE if writable else DIR_READ, dirs)
    flags = FILE_WRITE if writable else FILE_READ
    grant(journal, role, flags, files)
    grant(journal, role, flags+',execute', executable)
    if writable:
        grant(journal, operator, TREE_WRITE, dirs)


def standard_jobs(home):
    journal = home/'Servers/Voice Journal'
    vault_state = home/'Library/Application Support/ArtemLab/RepoVault'
    vault_source = Path('/Shared Items/Projects/RepoVault')
    library = home/'knowledge-library'
    private = library/'private'
    custom = home/'Servers/Custom'
    panel = 'c6cefdd2-f4b6-5bfd-bf99-edd53e26f58f'
    worker = 'dd80b12b-6fc0-58a3-b66e-e7fced1460c3'
    library_read = [library/'.venv', library/'deploy', library/'knowledge_library']
    return {
        'home.artemlab.voice-journal': dict(role='_aljournal', source=[journal/'Source', journal/'Config'],
            writable=[journal/'Data'], files=[], directory=journal/'Logs', port=8787),
        'home.artemlab.repovault': dict(role='_alvault', source=[vault_source],
            writable=[vault_state, Path('/Shared Items/Backups/GitHub')], files=[],
            directory=home/'Library/Logs/ArtemLab/RepoVault', port=8443,
            env={'VAULT_STATE': str(vault_state), 'VAULT_ROOT':'/Shared Items/Backups/GitHub'}),
        'home.artemlab.user.'+panel: dict(role='_allibrarypanel', source=library_read,
            writable=[library/'data', custom/panel/'Data'],
            files=[private/'panel.json', custom/panel/'Runtime.plist'], list_dirs=[library],
            directory=custom/panel, port=18767, custom=custom/panel),
        'home.artemlab.user.'+worker: dict(role='_allibraryworker', source=[*library_read, Path('/Shared Items/Backups/GitHub')], list_dirs=[library],
            writable=[library/'data', private/'library-snapshots', custom/worker/'Data'],
            files=[private/'worker.json', private/'routerai.key', private/'collector-token',
                   custom/worker/'Runtime.plist'],
            directory=custom/worker, port=0, custom=custom/worker),
    }


def running_pid(label):
    result = call(LAUNCH, 'list', label, check=False)
    if result.returncode:
        return None, False
    match = re.search(r'"PID"\s*=\s*(\d+)', result.stdout)
    return (int(match[1]) if match else None), True


def wait_for_job(label, uid, port):
    deadline = time.monotonic() + 80
    stable_since = None
    while time.monotonic() < deadline:
        pid, _ = running_pid(label)
        try:
            if pid and int(call('/bin/ps', '-p', str(pid), '-o', 'uid=').stdout) == uid:
                if port:
                    with socket.create_connection(('127.0.0.1', port), timeout=1):
                        pass
                if stable_since is None or stable_since[0] != pid:
                    stable_since = (pid, time.monotonic())
                elif time.monotonic() - stable_since[1] >= 3:
                    return
        except (OSError, ValueError, subprocess.SubprocessError):
            stable_since = None
        time.sleep(.4)
    raise RuntimeError('Служба не подтвердила запуск под отдельным UID.')


def wait_for_previous_exit(pid, port):
    if not pid:
        return
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        gone = call('/bin/ps', '-p', str(pid), '-o', 'pid=', check=False).returncode != 0
        if gone:
            if not port:
                return
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=.3):
                    pass
            except OSError:
                return
        time.sleep(.5)
    raise RuntimeError('Прежний процесс не освободил рабочий порт.')


def migrate(label, spec, owner):
    original_registry = registrations()
    if label in original_registry:
        from service_accounts import runtime_account
        runtime_account(label, owner.pw_name)
        print('ALREADY_ISOLATED', label)
        return
    path = JOBS/(label+'.plist')
    meta = path.lstat()
    original = path.read_bytes()
    job = plistlib.loads(original)
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid or meta.st_mode & 0o022 or job.get('UserName') != owner.pw_name:
        raise ValueError('Неожиданный владелец задания launchd.')
    old_pid, was_loaded = running_pid(label)
    acl, records = [], []
    changed_job = False
    logdir = None
    rollback = Path(tempfile.mkdtemp(prefix='service-isolation-', dir='/var/root/artemlab-security-backups'))
    atomic_write(rollback/'LaunchDaemon.plist', original)
    atomic_write(rollback/'ServiceAccounts.plist', plistlib.dumps(original_registry))
    atomic_write(rollback/'Label', label.encode())
    try:
        role = create_account(spec['role'], records)
        targets = [*spec['source'], *spec['writable'], *spec['files'], spec['directory']]
        paths = {parent for target in targets for parent in target.parents if parent != Path('/')}
        grant(acl, role.pw_name, 'search', paths)
        grant(acl, role.pw_name, DIR_READ, spec.get('list_dirs', []))
        for item in spec['source']:
            acl_tree(acl, role.pw_name, owner.pw_name, item, writable=False)
        for item in spec['writable']:
            acl_tree(acl, role.pw_name, owner.pw_name, item, writable=True)
        for item in spec['files']:
            if not stat.S_ISREG(item.lstat().st_mode):
                raise ValueError(f'Некорректный выделенный файл службы: {item}')
        grant(acl, role.pw_name, FILE_READ, spec['files'])
        grant(acl, role.pw_name, 'search', (spec['directory'],))
        logdir = Path(tempfile.mkdtemp(prefix='Isolated-Logs-', dir=spec['directory']))
        os.chown(logdir, role.pw_uid, role.pw_gid)
        grant(acl, owner.pw_name, TREE_WRITE, (logdir,))
        job['UserName'] = role.pw_name
        job['GroupName'] = role.pw_name
        env = job.setdefault('EnvironmentVariables', {})
        env.update(spec.get('env', {}))
        env.update(HOME='/var/empty', ARTEMLAB_MANAGED_OWNER=owner.pw_name,
                   ARTEMLAB_LOG_DIRECTORY=str(logdir))
        args = job['ProgramArguments']
        if spec.get('custom'):
            args = [args[0], '-I', '-B', str(TOOLS/'service_runtime.py'), 'run', str(spec['custom']/'Runtime.plist')]
            env['ARTEMLAB_RUNTIME_OWNER_UID'] = str(owner.pw_uid)
            env['ARTEMLAB_RUNTIME_STATE_DIRECTORY'] = str(spec['custom']/'Data')
        else:
            args[3] = str(TOOLS/'service_logs.py')
        job['ProgramArguments'] = args
        job['StandardOutPath'] = job['StandardErrorPath'] = '/dev/null'
        current = {**original_registry, label: {'operator': owner.pw_name, 'account': role.pw_name,
                                                'uid': role.pw_uid, 'gid': role.pw_gid}}
        if was_loaded:
            call(LAUNCH, 'unload', str(path))
        changed_job = True
        wait_for_previous_exit(old_pid, spec['port'])
        atomic_write(path, plistlib.dumps(job), 0o644)
        atomic_write(REGISTRY, plistlib.dumps(current), 0o644)
        if was_loaded:
            call(LAUNCH, 'load', str(path))
        if old_pid:
            call(LAUNCH, 'start', label)
            wait_for_job(label, role.pw_uid, spec['port'])
        print('SERVICE_ISOLATED', label, role.pw_uid)
    except BaseException:
        if changed_job:
            call(LAUNCH, 'unload', str(path), check=False)
            atomic_write(path, original, 0o644)
            atomic_write(REGISTRY, plistlib.dumps(original_registry), 0o644)
        for rule, batch in reversed(acl):
            call('/bin/chmod', '-a', rule, *batch, check=False)
        if changed_job and was_loaded:
            call(LAUNCH, 'load', str(path))
            if old_pid:
                call(LAUNCH, 'start', label)
                wait_for_job(label, owner.pw_uid, spec['port'])
        if logdir is not None:
            if any(logdir.iterdir()):
                logdir.rename(rollback/'failed-logs')
            else:
                logdir.rmdir()
        for item in reversed(records):
            call(DSCL, '.', '-delete', item, check=False)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('labels', nargs='+')
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit(77)
    owner = pwd.getpwnam(plistlib.loads(CONFIG.read_bytes())['UserName'])
    specs = standard_jobs(Path(owner.pw_dir))
    if any(label not in specs for label in args.labels):
        parser.error('служба отсутствует в профиле развёртывания')
    with ROLE_LOCK.open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for label in args.labels:
            migrate(label, specs[label], owner)


if __name__ == '__main__':
    main()
