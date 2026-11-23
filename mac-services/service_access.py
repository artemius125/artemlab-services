"""Permissions for accounts created by the service editor."""
import os
import time
from pathlib import Path
import plistlib
import re
import socket
import stat
import subprocess

import service_accounts
import service_runtime
from install_state import atomic_write

ADMIN_STATE = Path('/var/db/artemlab-services')
STATUS_POLICY = Path('/private/etc/sudoers.d/artemlab-services')
SERVER_PROJECTS = Path('/Shared Items/Projects')
READ = 'read,readattr,readextattr,readsecurity'
SEARCH = 'search'
LIST = 'list,search,readattr,readextattr,readsecurity'
WRITE = READ + ',write,append,writeattr,writeextattr,delete'
MODIFY = LIST + ',add_file,add_subdirectory,delete_child,delete,writeattr,writeextattr'
INHERIT = ',file_inherit,directory_inherit'


def as_user(user, *args, check=True):
    return subprocess.run(['/usr/bin/sudo', '-u', user, '-H', *map(str, args)],
                          check=check, capture_output=True, text=True, timeout=30)


def status_rule(name, enabled):
    """Grant only the fixed status command used to check launch dependencies."""
    if not service_accounts.ROLE.fullmatch(name):
        raise ValueError('Некорректная учётная запись службы.')
    original = STATUS_POLICY.read_bytes()
    info = STATUS_POLICY.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o022:
        raise ValueError('Небезопасная конфигурация проверки зависимостей.')
    rule = f'{name} ALL=(root) NOPASSWD: /usr/local/libexec/artemlab-services status'.encode()
    rules = [line for line in original.splitlines() if line != rule]
    if enabled:
        rules.append(rule)
    updated = b'\n'.join(rules) + b'\n'
    if updated == original:
        return
    candidate = STATUS_POLICY.with_name('.artemlab-status-check')
    try:
        atomic_write(candidate, updated, 0o440)
        subprocess.run(['/usr/sbin/visudo', '-c', '-f', str(candidate)], check=True,
                       capture_output=True, timeout=15)
        os.replace(candidate, STATUS_POLICY)
    finally:
        candidate.unlink(missing_ok=True)


def contained(path, root):
    return path != root and path.is_relative_to(root)


def dedicated_paths(data, base, operator):
    if base.resolve(strict=True) != base:
        raise ValueError('Папка ArtemLab не должна проходить через символическую ссылку.')
    home = Path(operator.pw_dir).resolve(strict=True)
    roots = (home, SERVER_PROJECTS.resolve())
    project = Path(data['working_dir']).resolve(strict=True)
    program = Path(data['program']).resolve(strict=True)
    datadir = Path(data.get('data_directory') or base/'Data').resolve(strict=True)
    servers = home/'Servers'
    protected = (home/'Library', home/'.ssh', home/'.config', servers/'Tools', servers/'Custom',
                 servers/'Voice Journal', servers/'Task Tracker')
    if (not any(contained(project, p) for p in roots) or
            any(project.is_relative_to(p) or p.is_relative_to(project) for p in protected) or
            project.stat().st_uid != operator.pw_uid or not contained(program, project)):
        raise ValueError('Для отдельной учётной записи выберите папку проекта в домашней папке или Shared Items/Projects и программу внутри неё.')
    if project.name.startswith('.') or any(p.startswith('.') for p in project.relative_to(
            next(root for root in roots if contained(project, root))).parts):
        raise ValueError('Выберите обычную папку проекта.')
    if datadir != base/'Data' and (
        not any(contained(datadir, p) for p in roots)
        or any(datadir.is_relative_to(p) or p.is_relative_to(datadir) for p in protected)
        or datadir == project or project.is_relative_to(datadir)
        or datadir.stat().st_uid != operator.pw_uid
    ):
        raise ValueError('Выберите отдельную папку данных или оставьте управляемую папку ArtemLab.')
    return project, datadir


def walk_error(error):
    raise error


def access_plan(data, base, operator, roles):
    project, datadir = dedicated_paths(data, base, operator)
    for item in roles.values():
        if 'access' not in item:
            continue
        other_data = Path(item['access']['data'])
        other_project = Path(item['access']['project'])
        if any(a.is_relative_to(b) or b.is_relative_to(a)
               for a, b in ((project, other_data), (datadir, other_data), (datadir, other_project))):
            raise ValueError('Папка данных пересекается с папками другой изолированной службы.')
    paths = {}

    def add(path, rights):
        info = path.lstat()
        if info.st_uid == operator.pw_uid:
            paths[path] = rights

    extras = [Path(value).resolve(strict=True) for value in
              (data.get('origin_ca'), data.get('requirements')) if value]
    for key, value in service_runtime.environment(data.get('environment', '')).items():
        if key.endswith('_FILE') and service_runtime.SENSITIVE_SETTING.search(key):
            extras.append(Path(value).resolve(strict=True))
    interpreter = Path(data.get('interpreter', '/opt/local/bin/python3.12')).resolve(strict=True)
    if interpreter.stat().st_uid == operator.pw_uid:
        extras.append(interpreter)
    for location in (base, datadir, project, *extras):
        for parent in location.parents:
            if parent not in paths:
                add(parent, SEARCH)
    add(base, SEARCH)
    for root, writable in ((project, False), (datadir, True)):
        for folder, dirs, files in os.walk(root, onerror=walk_error):
            parent = Path(folder)
            if not writable:
                dirs[:] = [name for name in dirs if name != '.git' and parent/name != datadir]
            add(parent, MODIFY + INHERIT if writable else LIST)
            for name in files:
                path = parent/name
                info = path.lstat()
                if stat.S_ISREG(info.st_mode):
                    rights = WRITE if writable else READ
                    add(path, rights + (',execute' if info.st_mode & 0o111 else ''))
    for extra in extras:
        if extra not in paths:
            add(extra, READ + (',execute' if extra == interpreter else ''))
    return {'project': str(project), 'data': str(datadir),
            'paths': [[str(path), rights] for path, rights in sorted(paths.items())]}


def acl(user, operation, name, rights, paths, *, check=True):
    if paths:
        as_user(user, '/bin/chmod', '-h', operation, f'user:{name} allow {rights}', *paths,
                check=check)


def apply_plan(plan, operator, role, applied):
    grouped = {}
    for path, rights in plan['paths']:
        grouped.setdefault(rights, []).append(path)
    for rights, paths in grouped.items():
        for start in range(0, len(paths), 40):
            batch = paths[start:start+40]
            applied.extend((path, rights) for path in batch)
            acl(operator, '+a', role, rights, batch)


def revoke_plan(paths, operator, role):
    for path, rights in reversed(paths):
        item = Path(path)
        if item.exists() and not item.is_symlink():
            acl(operator, '-a', role, rights, [path], check=False)


def operator_access(path, operator):
    subprocess.run(['/bin/chmod', '-h', '+a',
                    f'user:{operator.pw_name} allow ' + MODIFY + INHERIT, str(path)],
                   check=True, capture_output=True, timeout=15)


def verify_program(data, role, plan, base):
    """Ask the kernel to check the paths using the actual account and groups."""
    runtime = data['runtime']
    checks = [(plan['project'], '-x'), (data['program'], '-x' if runtime == 'executable' else '-r'),
              (plan['data'], '-w'), (str(base/'Runtime.plist'), '-r')]
    if runtime == 'python':
        checks.append((data.get('interpreter', '/opt/local/bin/python3.12'), '-x'))
    for key, value in service_runtime.environment(data.get('environment', '')).items():
        if key.endswith('_FILE') and service_runtime.SENSITIVE_SETTING.search(key):
            checks.append((value, '-r'))
    if data.get('origin_ca'):
        checks.append((data['origin_ca'], '-r'))
    for path, flag in checks:
        if as_user(role, '/bin/test', flag, path, check=False).returncode:
            raise ValueError(f'Учётная запись {role} не имеет нужного доступа: {path}')


def access_file(identity):
    return ADMIN_STATE/(identity+'.access.plist')


def remove_records(records):
    for path in reversed(records):
        service_accounts.directory_call(service_accounts.DSCL, '.', '-delete', path)
    service_accounts.directory_call('/usr/bin/dscacheutil', '-flushcache')


def wait_started(launch, label, role, state, port, start_time):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            diagnostic = plistlib.loads(state.read_bytes())
            prepared = diagnostic['updated'] >= start_time and diagnostic.get('ready') is True
            if prepared and not port:
                return
            if prepared:
                match = re.search(r'"PID"\s*=\s*(\d+)', launch('list', label).stdout)
                if match:
                    ps = subprocess.run(['/bin/ps', '-p', match[1], '-o', 'uid='],
                                        capture_output=True, text=True, timeout=3)
                    if ps.stdout.strip() == str(role.pw_uid):
                        with socket.create_connection(('127.0.0.1', port), timeout=.4):
                            return
        except (OSError, ValueError, KeyError, plistlib.InvalidFileException):
            pass
        time.sleep(.2)
    raise ValueError('Служба не подтвердила запуск под выбранной учётной записью. Проверьте порт, файлы и зависимости.')


def wait_stopped(pid, uid):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        ps = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'uid='],
                            capture_output=True, text=True, timeout=3)
        if ps.stdout.strip() != str(uid):
            return
        time.sleep(.2)
    raise ValueError('Процесс ещё завершает работу. Повторите удаление после остановки.')
