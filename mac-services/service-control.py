#!/opt/local/bin/python3.12 -I
"""Root-owned mutations for existing home.artemlab jobs only.
The shell dispatcher routes read-only status to the native helper.
Mutation is invoked through macOS administrator authorization by the UI.
"""
import os,sys,re,stat,plistlib,subprocess,pwd,uuid,shutil,tempfile,fcntl,time
from contextlib import contextmanager
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import service_runtime
import service_access
from service_accounts import REGISTRY, create_account, owned_job, registrations, runtime_account
BASE=Path('/Library/LaunchDaemons')
BOOT_POLICY=Path('/var/db/artemlab-services/boot-policy.plist')
USER=None
HOME=None
PENDING=None
def configure_installation():
    global USER,HOME,PENDING
    config=Path('/Library/Application Support/ArtemLab/Installation.plist')
    fd=os.open(config,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        st=os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode)or st.st_uid!=0 or st.st_mode&0o022 or st.st_size>16384:raise ValueError('unsafe installation configuration')
        settings=plistlib.load(stream)
    USER=settings['UserName'];user=pwd.getpwnam(USER)
    if user.pw_uid<500:raise ValueError('regular service user required')
    HOME=Path(user.pw_dir)
    PENDING=HOME/'Library/Application Support/ArtemLab ServiceDesk/Pending'
def read_jobs():
    jobs={}
    for p in sorted(BASE.glob('home.artemlab.*.plist')):
        try:
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,'rb')as f:
                st=os.fstat(f.fileno())
                if st.st_uid!=0 or st.st_mode&0o022 or not stat.S_ISREG(st.st_mode)or st.st_size>131072:continue
                d=plistlib.load(f)
            if not isinstance(d,dict):continue
        except (OSError,ValueError,plistlib.InvalidFileException):continue
        label=d.get('Label','')
        if not isinstance(label,str)or label!=p.stem or not re.fullmatch(r'home\.artemlab\.[a-z0-9.-]{1,80}',label):continue
        jobs[label]=(p,d)
    return jobs
def call(*args):return subprocess.run(args,capture_output=True,text=True,timeout=12)
def launch(*args):return call('/bin/launchctl',*args)
def boot_policies():
    try:return plistlib.loads(BOOT_POLICY.read_bytes())
    except FileNotFoundError:return {}
def remember_keepalive(label,value):
    BOOT_POLICY.parent.mkdir(exist_ok=True,mode=0o700)
    policies=boot_policies();policies[label]=value
    pending=BOOT_POLICY.with_suffix('.pending')
    with pending.open('wb')as f:plistlib.dump(policies,f)
    os.chown(pending,0,0);os.chmod(pending,0o600);os.replace(pending,BOOT_POLICY)
def validate_request(data):
    if not isinstance(data,dict):raise ValueError('dictionary required')
    if data.get('execution_account', 'operator') not in ('operator', 'dedicated'):
        raise ValueError('Выберите учётную запись этой службы в мастере ArtemLab.')
    name=data.get('name');program=data.get('program');runtime=data.get('runtime');cwd=data.get('working_dir');args=data.get('arguments',[])
    if not isinstance(name,str)or not 1<=len(name.strip())<=80 or any(ord(x)<32 for x in name):raise ValueError('invalid name')
    if runtime not in('python','shell','executable'):raise ValueError('invalid runtime')
    if not isinstance(program,str)or'\0'in program or not Path(program).is_absolute()or not Path(program).is_file():raise ValueError('invalid program')
    if runtime=='executable'and not os.access(program,os.X_OK):raise ValueError('program is not executable')
    if not isinstance(cwd,str)or'\0'in cwd or not Path(cwd).is_absolute()or not Path(cwd).is_dir():raise ValueError('invalid working directory')
    if not isinstance(args,list)or len(args)>128 or any(not isinstance(a,str)or'\0'in a or len(a)>4096 for a in args):raise ValueError('invalid arguments')
    port=data.get('port',0)
    if type(port)is not int or(port!=0 and not 1024<=port<=65535):raise ValueError('invalid local port')
    if type(data.get('autostart',False))is not bool:raise ValueError('invalid autostart')
    if type(data.get('keepalive',True))is not bool:raise ValueError('invalid keepalive')
    service_runtime.configuration(data)
    command=([program]if runtime=='executable'else['/opt/local/bin/python3.12','-B','-u',program]if runtime=='python'else['/bin/bash',program])+args
    return name.strip(),command,cwd,port,data.get('autostart',False)

def write_atomic(path,content,mode,user=None,read_role=None):
    # Snow Leopard has no openat. Drop privileges for every user path write,
    # including rollback, so path races never redirect a privileged write.
    old_gid=os.getegid();pending=None
    try:
        if user:os.setegid(user.pw_gid);os.seteuid(user.pw_uid)
        fd,pending=tempfile.mkstemp(prefix='.artemlab-write-',dir=path.parent)
        with os.fdopen(fd,'wb')as stream:stream.write(content)
        os.chmod(pending,mode)
        if read_role:
            subprocess.run(['/bin/chmod', '-h', '+a', f'user:{read_role} allow {service_access.READ}', pending],
                           check=True, capture_output=True, timeout=15)
        os.replace(pending,path)
    finally:
        if pending and os.path.exists(pending):os.unlink(pending)
        if user:os.seteuid(0);os.setegid(old_gid)

@contextmanager
def file_owner_for_read(user):
    old_gid = os.getegid()
    os.setegid(user.pw_gid)
    try:
        os.seteuid(user.pw_uid)
        try:
            yield
        finally:
            os.seteuid(0)
    finally:
        os.setegid(old_gid)


@contextmanager
def service_transaction(path,runtime,user,label,update,was_running,read_role=None):
    previous_job=path.read_bytes()if update else None
    previous_runtime=None
    if runtime.exists()or runtime.is_symlink():
        fd=os.open(runtime,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb')as stream:
            st=os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode)or st.st_uid!=user.pw_uid or st.st_mode&0o077 or st.st_size>131072:raise ValueError('unsafe runtime configuration')
            previous_runtime=stream.read(131073)
    previous_policies=boot_policies()
    was_loaded=update and launch('list',label).returncode==0
    try:yield
    except BaseException:
        if launch('list',label).returncode==0 and launch('unload',str(path)).returncode:raise RuntimeError('rollback could not stop service')
        if previous_runtime is not None:write_atomic(runtime,previous_runtime,0o600,user,read_role)
        else:
            old_gid=os.getegid()
            try:
                os.setegid(user.pw_gid);os.seteuid(user.pw_uid);runtime.unlink(missing_ok=True)
            finally:os.seteuid(0);os.setegid(old_gid)
        if previous_job is not None:write_atomic(path,previous_job,0o644)
        else:path.unlink(missing_ok=True)
        if BOOT_POLICY.parent.exists():write_atomic(BOOT_POLICY,plistlib.dumps(previous_policies),0o600)
        if was_loaded:
            if launch('load',str(path)).returncode:raise RuntimeError('rollback could not load service')
            if was_running and launch('start',label).returncode:raise RuntimeError('rollback could not start service')
        raise

def dependency_graph(registered, user):
    graph = {}
    for other in registered:
        if not other.startswith('home.artemlab.user.'):continue
        config=HOME/'Servers/Custom'/other[len('home.artemlab.user.'):]/'Runtime.plist'
        if not config.exists():continue
        fd=os.open(config,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb')as stream:
            st=os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode)or st.st_uid!=user.pw_uid or st.st_mode&0o077 or st.st_size>131072:raise ValueError('unsafe dependency configuration')
            graph[other]=plistlib.load(stream).get('dependencies',[])
    return graph


def create_dedicated(label, identity, user, base, path, logs, job, runtime, settings):
    original = registrations()
    plan = service_access.access_plan(settings, base, user, original)
    name = '_alsvc' + identity.replace('-', '')[:24]
    records = []
    applied = []
    streams = logs/'Streams'
    ledger = service_access.access_file(identity)
    role = None
    has_streams = False
    status_granted = False
    registered = False
    try:
        role = create_account(name, records)
        streams.mkdir(mode=0o700)
        has_streams = True
        os.chown(streams, role.pw_uid, role.pw_gid)
        service_access.operator_access(streams, user)
        service_access.apply_plan(plan, user.pw_name, name, applied)
        data_path = Path(plan['data'])
        service_access.acl(user.pw_name, '+a', user.pw_name,
                           service_access.MODIFY + service_access.INHERIT, [str(data_path)])
        if settings.get('dependencies'):
            service_access.status_rule(name, True)
            status_granted = True
        write_atomic(ledger, plistlib.dumps(applied), 0o600)
        updated = dict(original)
        updated[label] = {'operator': user.pw_name, 'account': name, 'uid': role.pw_uid,
                          'gid': role.pw_gid, 'status_access': status_granted, 'access': {'project': plan['project'], 'data': plan['data']}}
        job.update(UserName=name, GroupName=name)
        job['EnvironmentVariables'].update(HOME='/var/empty', ARTEMLAB_MANAGED_OWNER=user.pw_name,
                                          ARTEMLAB_RUNTIME_OWNER_UID=str(user.pw_uid),
                                          ARTEMLAB_RUNTIME_STATE_DIRECTORY=str(streams))
        job['ProgramArguments'][3] = '/usr/local/libexec/service_runtime.py'
        with service_transaction(path, runtime, user, label, False, False):
            write_atomic(runtime, plistlib.dumps(settings), 0o600, user, name)
            service_access.verify_program(settings, name, plan, base)
            write_atomic(REGISTRY, plistlib.dumps(updated), 0o644)
            registered = True
            remember_keepalive(label, settings.get('keepalive', True))
            write_atomic(path, plistlib.dumps(job), 0o644)
            start_time = time.time()
            if launch('load', str(path)).returncode or launch('start', label).returncode:
                raise ValueError('Не удалось запустить задание launchd.')
            service_access.wait_started(launch, label, role, streams/'Runtime-state.plist',
                                        int(job['EnvironmentVariables']['ARTEMLAB_SERVICE_PORT']), start_time)
    except BaseException:
        if registered and launch('list', label).returncode == 0:
            raise RuntimeError('Не удалось остановить службу для отката. Регистрация сохранена для безопасного удаления.')
        if registered:
            write_atomic(REGISTRY, plistlib.dumps(original), 0o644)
        if status_granted:
            service_access.status_rule(name, False)
        if applied:
            service_access.revoke_plan(applied, user.pw_name, name)
        ledger.unlink(missing_ok=True)
        if has_streams:
            clean_streams(streams, role)
        if records:
            service_access.remove_records(records)
        try:
            logs.rmdir()
        except OSError:
            pass
        raise
    print('USER_SERVICE_SAVED')


def clean_streams(streams, owner):
    info = streams.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != owner.pw_uid:
        raise ValueError('Недопустимая папка журналов.')
    with file_owner_for_read(owner):
        for child in streams.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
    streams.rmdir()


def create_service(identity,update=False):
    if str(uuid.UUID(identity))!=identity:raise ValueError('invalid service ID')
    label='home.artemlab.user.'+identity;user=pwd.getpwnam(USER)
    request=PENDING/(identity+'.plist')
    fd=os.open(request,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode)or st.st_uid!=user.pw_uid or st.st_mode&0o777!=0o600 or st.st_size>32768:raise ValueError('unsafe request file')
        raw=f.read(32769)
    if len(raw)>32768:raise ValueError('oversized request')
    request_data=plistlib.loads(raw)
    name,command,cwd,port,auto=validate_request(request_data)
    with file_owner_for_read(user):
        service_runtime.validate_credential_references(request_data)
    dependencies=request_data.get('dependencies',[])
    registered=read_jobs()
    if label in dependencies or any(x not in registered for x in dependencies):raise ValueError('unknown or self dependency')
    # Validate the entire dependency graph before unloading anything.
    graph = dependency_graph(registered, user)
    graph[label] = dependencies
    def visit(node,active,done):
        if node in active:raise ValueError('cyclic service dependency')
        if node in done:return
        active.add(node)
        for dependency in graph.get(node,[]):visit(dependency,active,done)
        active.remove(node);done.add(node)
    visit(label,set(),set())
    path=BASE/(label+'.plist');exists=path.exists()
    if exists!=update:raise ValueError('service existence mismatch')
    base=HOME/'Servers/Custom'/identity
    if not base.is_dir()or base.is_symlink()or base.stat().st_uid!=user.pw_uid:raise ValueError('private service folder required')
    was_running=False
    if update:
        jobs=read_jobs()
        if label not in jobs or not owned_job(label, jobs[label][1], USER):raise ValueError('not a managed user service')
        was_running=bool(re.search(r'"PID"\s*=',launch('list',label).stdout))
    logs=Path('/var/log/artemlab-services')/identity
    for directory in[logs.parent,logs]:
        directory.mkdir(exist_ok=True)
        st=directory.lstat()
        if not stat.S_ISDIR(st.st_mode)or st.st_uid!=0 or st.st_mode&0o022:raise ValueError('unsafe log directory')
        os.chmod(directory,0o755)
    role = runtime_account(label, USER)
    streams = logs/'Streams'
    dedicated = request_data.get('execution_account') == 'dedicated'
    if update and 'execution_account' in request_data and dedicated != bool(role):
        raise ValueError('Учётная запись выбирается при создании службы.')
    if not role and not dedicated:
        try:
            streams.mkdir(mode=0o700)
            os.chown(streams, user.pw_uid, user.pw_gid)
        except FileExistsError:
            pass
        info = streams.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != user.pw_uid or info.st_mode & 0o077:
            raise ValueError('unsafe service log directory')
    env={'HOME':str(HOME),'PATH':'/opt/local/bin:/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1','ARTEMLAB_SERVICE_DATA':str(request_data.get('data_directory')or base/'Data'),'ARTEMLAB_SERVICE_PORT':str(port),'ARTEMLAB_ORIGIN_PROTOCOL':request_data.get('origin_protocol','http'),'ARTEMLAB_ORIGIN_CA':request_data.get('origin_ca',''),'ARTEMLAB_LOG_DIRECTORY':str(streams)}
    job={'Label':label,'Comment':name,'UserName':USER,'GroupName':'staff','ProgramArguments':command,'WorkingDirectory':cwd,'RunAtLoad':auto,'KeepAlive':auto and request_data.get('keepalive',True),'ThrottleInterval':10,'Umask':63,'EnvironmentVariables':env,'StandardOutPath':'/dev/null','StandardErrorPath':'/dev/null'}
    runtime=base/'Runtime.plist'
    # Runtime and launchd plist form one change. Roll back both if a write or
    # launchctl operation fails, including a failed restart after unloading.
    job['ProgramArguments'] = ['/opt/local/bin/python3.12','-I','-B',str(HOME/'Servers/Tools/service_runtime.py'),'run',str(runtime)]
    with file_owner_for_read(user):
        previous = service_runtime.private_plist(runtime, owner=user.pw_uid) if update else {}
    if update and 'execution_account' in previous and 'execution_account' not in request_data:
        request_data['execution_account'] = previous['execution_account']
    next_settings = dict(request_data, command=command)
    if not update and dedicated:
        create_dedicated(label, identity, user, base, path, logs, job, runtime, next_settings)
        return
    read_role = role.pw_name if role else None
    if role:
        if not update or any(previous.get(field) != next_settings.get(field) for field in (
            'working_dir', 'program', 'data_directory', 'interpreter',
            'origin_ca', 'environment', 'requirements', 'dependencies',
        )):
            raise ValueError('Пути и права изолированной службы меняются через системное развёртывание.')
        prior_job = registered[label][1]
        job['UserName'] = role.pw_name
        job['GroupName'] = prior_job['GroupName']
        job['WorkingDirectory'] = prior_job['WorkingDirectory']
        job['EnvironmentVariables'] = dict(prior_job.get('EnvironmentVariables', {}),
                                           **{'ARTEMLAB_SERVICE_PORT':str(port),
                                              'ARTEMLAB_ORIGIN_PROTOCOL':env['ARTEMLAB_ORIGIN_PROTOCOL']})
        job['StandardOutPath'] = prior_job['StandardOutPath']
        job['StandardErrorPath'] = prior_job['StandardErrorPath']
        job['ProgramArguments'] = prior_job['ProgramArguments']
    metadata_keys = {'name', 'autostart', 'keepalive'}
    start_required = not update or was_running
    if update and all(previous.get(key) == next_settings.get(key)
                      for key in (previous.keys() | next_settings.keys()) - metadata_keys):
        # launchd reads changed boot policy on next load. Do not restart for text/boot settings.
        start_required = False
        write_atomic(runtime, plistlib.dumps(next_settings), 0o600, user, read_role)
        try:
            write_atomic(path, plistlib.dumps(job), 0o644)
            remember_keepalive(label, request_data.get('keepalive', True))
        except BaseException:
            write_atomic(runtime, plistlib.dumps(previous), 0o600, user, read_role)
            write_atomic(path, plistlib.dumps(registered[label][1]), 0o644)
            raise
        print('USER_SERVICE_SAVED')
        return
    origin_keys = ('port', 'origin_protocol', 'origin_ca')
    if update and any(previous.get(key) != next_settings.get(key) for key in origin_keys):
        with file_owner_for_read(user):
            profile_path = HOME/'Library/Application Support/CloudPub Desk/Profiles.plist'
            try:
                publications = service_runtime.private_plist(profile_path)
            except FileNotFoundError:
                publications = []
        if not isinstance(publications, list) or any(
            profile.get('serviceLabel') == label for profile in publications
        ):
            raise ValueError('Сначала удалите туннель этой службы, затем измените локальный адрес.')
    with service_transaction(path, runtime, user, label, update, was_running, read_role):
        write_atomic(runtime, plistlib.dumps(next_settings), 0o600, user, read_role)
        if update and launch('list', label).returncode == 0:
            if launch('unload', str(path)).returncode:
                raise RuntimeError('unable to unload service')
        remember_keepalive(label, request_data.get('keepalive', True))
        write_atomic(path, plistlib.dumps(job), 0o644)
        if start_required and launch('load', str(path)).returncode:
            raise RuntimeError('unable to load service')
        if start_required and launch('start', label).returncode:
            raise RuntimeError('unable to start service')
    print('USER_SERVICE_SAVED')

USER_APPLICATIONS = {
    'home.artemlab.voice-journal',
    'home.artemlab.task-tracker',
    'home.artemlab.repovault',
}
CUSTOM_LABEL = re.compile(r'home\.artemlab\.user\.([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})')


def remove_service(label, *, preflight=False):
    custom = CUSTOM_LABEL.fullmatch(label)
    if label not in USER_APPLICATIONS and not custom:
        raise ValueError('Эту службу нельзя удалить.')
    jobs = read_jobs()
    path = BASE/(label+'.plist')
    user = pwd.getpwnam(USER)
    dependents = sorted(other for other, dependencies in dependency_graph(jobs, user).items()
                        if label in dependencies)
    if dependents:
        raise ValueError('Удаление заблокировано зависимыми службами: ' + ', '.join(dependents))
    if label in jobs and not owned_job(label, jobs[label][1], USER):
        raise ValueError('Служба принадлежит другому пользователю.')
    if label not in jobs and (path.exists() or path.is_symlink() or launch('list', label).returncode == 0):
        raise ValueError('Не удалось проверить регистрацию службы.')
    purge_command = ['/usr/bin/sudo', '-u', USER, '-H', '/opt/local/bin/python3.12',
                     '-I', '-B', str(HOME/'Servers/Tools/backup.py')]
    check = subprocess.run([*purge_command, 'purge-preflight', label], capture_output=True, text=True)
    if check.returncode:
        raise ValueError(check.stderr.strip() or 'Не удалось проверить план удаления.')
    if preflight:
        return
    role = runtime_account(label, USER)
    if label in jobs:
        if not owned_job(label, jobs[label][1], USER):
            raise ValueError('Служба принадлежит другому пользователю.')
        status = launch('list', label)
        if status.returncode == 0:
            if launch('unload', str(path)).returncode and launch('list', label).returncode == 0:
                raise ValueError('Не удалось остановить службу.')
            if role:
                pid = re.search(r'"PID"\s*=\s*(\d+)', status.stdout)
                if pid:
                    service_access.wait_stopped(int(pid[1]), role.pw_uid)
        path.unlink()
    elif path.exists() or path.is_symlink() or launch('list', label).returncode == 0:
        raise ValueError('Не удалось подтвердить снятие регистрации службы.')

    policies = boot_policies()
    if label in policies:
        del policies[label]
        write_atomic(BOOT_POLICY, plistlib.dumps(policies), 0o600)
    archives = Path('/var').resolve()/'root/artemlab-security-backups'
    patterns = ['removed-'+label+'-*.plist']
    if custom:
        identity = custom[1]
        patterns.append('user-service-'+identity+'-*.plist')
        log_dir = (Path('/var').resolve()/'log/artemlab-services')/identity
        if log_dir.is_dir():
            if log_dir.resolve() != log_dir or log_dir.stat().st_uid != 0:
                raise ValueError('Недопустимая папка журналов.')
            streams = log_dir/'Streams'
            if streams.exists() or streams.is_symlink():
                clean_streams(streams, role or user)
            for name in ('stdout.log', 'stderr.log'):
                (log_dir/name).unlink(missing_ok=True)
            log_dir.rmdir()
    for pattern in patterns:
        for archive in archives.glob(pattern):
            if archive.name.rsplit('-', 1)[-1].removesuffix('.plist').isdigit():
                archive.unlink()
    builtin_folders = {
        'home.artemlab.task-tracker': HOME/'Servers/Task Tracker',
        'home.artemlab.voice-journal': HOME/'Servers/Voice Journal',
        'home.artemlab.repovault': HOME/'Library/Application Support/ArtemLab/RepoVault',
    }
    if label in builtin_folders:
        relative = builtin_folders[label].relative_to('/')
        for release in archives.glob('pre-review-*'):
            saved = release/relative
            if saved.is_dir():
                if saved.resolve() != saved:
                    raise ValueError(f'Недопустимая ссылка в архиве: {saved}')
                shutil.rmtree(saved)
    subprocess.run([*purge_command, 'purge', label], check=True)
    if role:
        if label == 'home.artemlab.repovault':
            bridge = REGISTRY.with_name('VaultLink')
            if bridge.exists() or bridge.is_symlink():
                info = bridge.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != role.pw_uid:
                    raise ValueError('Небезопасная папка сокета RepoVault.')
                endpoint = bridge/'knowledge-library.sock'
                if endpoint.exists() or endpoint.is_symlink():
                    info = endpoint.lstat()
                    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != role.pw_uid:
                        raise ValueError('Небезопасный путь сокета RepoVault.')
                    endpoint.unlink()
                bridge.rmdir()
        entry = registrations()[label]
        if 'access' in entry:
            ledger = service_access.access_file(custom[1])
            if ledger.exists():
                service_access.revoke_plan(plistlib.loads(ledger.read_bytes()), USER, role.pw_name)
                ledger.unlink()
            if entry.get('status_access'):
                service_access.status_rule(role.pw_name, False)
        for folder in ('/Groups/', '/Users/'):
            record = folder+role.pw_name
            found = call('/usr/bin/dscl', '.', '-read', record)
            if found.returncode == 0 and call('/usr/bin/dscl', '.', '-delete', record).returncode:
                raise ValueError('Не удалось удалить системную учётную запись службы.')
        call('/usr/bin/dscacheutil','-flushcache')
        current = registrations()
        del current[label]
        write_atomic(REGISTRY, plistlib.dumps(current), 0o644)
    print('USER_APPLICATION_REMOVED')


def enable_builtin_logs(label):
    import service_logs
    import socket
    import time

    directories = {
        'home.artemlab.voice-journal': HOME/'Servers/Voice Journal/Logs/Bounded',
        'home.artemlab.repovault': HOME/'Library/Logs/ArtemLab/RepoVault/Bounded',
        'home.artemlab.personal-apps-backup': HOME/'Servers/Logs/Bounded-Backup',
    }
    endpoints = {'home.artemlab.voice-journal': 8787, 'home.artemlab.repovault': 8443}
    if label not in directories:
        raise ValueError('Ротация для этой службы настраивается отдельно.')
    path, job = read_jobs()[label]
    if not owned_job(label, job, USER):
        raise ValueError('Неожиданный владелец задания.')
    if job.get('EnvironmentVariables', {}).get('ARTEMLAB_LOG_DIRECTORY'):
        print('SERVICE_LOGS_ALREADY_BOUNDED')
        return
    directory = directories[label]
    owner = pwd.getpwnam(USER)
    with file_owner_for_read(owner):
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != owner.pw_uid or info.st_mode & 0o077:
            raise ValueError('Небезопасная папка журналов.')
    updated = service_logs.wrapped_job(job, directory, HOME/'Servers/Tools')
    before = launch('list', label)
    loaded = before.returncode == 0
    running = bool(re.search(r'"PID"\s*=\s*[1-9]', before.stdout))
    if running and label not in endpoints:
        raise ValueError('Дождитесь окончания текущего задания копирования.')
    original = path.read_bytes()
    if loaded and launch('unload', str(path)).returncode:
        raise ValueError('Не удалось снять задание для смены журналов.')
    try:
        write_atomic(path, plistlib.dumps(updated), 0o644)
        if loaded and launch('load', str(path)).returncode:
            raise ValueError('Не удалось восстановить задание.')
        if running:
            if launch('start', label).returncode:
                raise ValueError('Не удалось запустить службу.')
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(('127.0.0.1', endpoints[label]), timeout=1):
                        if re.search(r'"PID"\s*=\s*[1-9]', launch('list', label).stdout):
                            break
                except OSError:
                    pass
                time.sleep(.25)
            else:
                raise ValueError('Служба не подтвердила запуск.')
    except BaseException:
        if launch('list', label).returncode == 0:
            if launch('unload', str(path)).returncode:
                raise RuntimeError('Не удалось остановить новое задание для отката.')
        write_atomic(path, original, 0o644)
        if loaded and launch('load', str(path)).returncode:
            raise RuntimeError('Не удалось восстановить прежнее задание.')
        if running and launch('start', label).returncode:
            raise RuntimeError('Не удалось запустить прежнее задание.')
        raise
    print('SERVICE_LOGS_BOUNDED')


def main():
    if os.geteuid()!=0:raise SystemExit(77)
    configure_installation()
    if len(sys.argv) == 3 and sys.argv[1] == 'enable-bounded-logs':
        enable_builtin_logs(sys.argv[2]);return
    if len(sys.argv)==3 and sys.argv[1] in ('remove', 'remove-preflight'):
        remove_service(sys.argv[2], preflight=sys.argv[1] == 'remove-preflight');return
    if len(sys.argv)==3 and sys.argv[1]in('create','update'):
        create_service(sys.argv[2],sys.argv[1]=='update');return
    if len(sys.argv)==4 and sys.argv[1]=='restore':
        app,copy=sys.argv[2:]
        custom=re.fullmatch(r'custom-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})',app)
        if (app not in('journal','tasks')and not custom)or not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',copy):raise SystemExit(64)
        label='home.artemlab.user.'+custom[1]if custom else'home.artemlab.'+('voice-journal'if app=='journal'else'task-tracker')
        path,job=read_jobs()[label]
        if not owned_job(label, job, USER):raise SystemExit(64)
        previous_status=launch('list',label);loaded=previous_status.returncode==0;was_running=bool(re.search(r'"PID"\s*=\s*[1-9]',previous_status.stdout))
        if loaded and launch('unload',str(path)).returncode:raise SystemExit(1)
        try:
            result=subprocess.run(['/usr/bin/sudo','-u',USER,'-H','/opt/local/bin/python3.12','-I','-B',str(HOME/'Servers/Tools/desk_data.py'),'restore-data',label],input=plistlib.dumps({'snapshot':copy}),capture_output=True,timeout=120)
            success=plistlib.loads(result.stdout).get('ok')is True and result.returncode==0
        finally:
            # Loading a RunAtLoad/KeepAlive job starts it implicitly. A stopped
            # service must stay stopped after restore, including failed restores.
            if was_running:
                if launch('load',str(path)).returncode:raise SystemExit(1)
                if launch('start',label).returncode:raise SystemExit(1)
        if not success:raise SystemExit(1)
        print('RESTORE_COMPLETE_SAFETY_BACKUP_RETAINED');return
    jobs=read_jobs()
    if len(sys.argv)!=3 or sys.argv[1]not in('start','stop','restart','autostart-on','autostart-off')or sys.argv[2]not in jobs:raise SystemExit(64)
    action,label=sys.argv[1:];path,_=jobs[label]
    if action.startswith('autostart-'):
        if label in('home.artemlab.cooling','home.artemlab.fail2ban','home.artemlab.personal-apps-backup','home.artemlab.tunnel-agent','home.artemlab.resource-sampler'):raise SystemExit(64)
        job=jobs[label][1];on=action=='autostart-on'
        policies=boot_policies();wanted=policies.get(label,job.get('KeepAlive',False));remember_keepalive(label,wanted);job['RunAtLoad']=on;job['KeepAlive']=wanted if on else False
        pending=path.with_suffix('.pending')
        with pending.open('wb')as f:plistlib.dump(job,f)
        os.chown(pending,0,0);os.chmod(pending,0o644);os.replace(pending,path)
        print('AUTOSTART_SAVED_FOR_NEXT_BOOT');return
    if action in('stop','restart'):

        cmd=['/bin/launchctl','unload',str(path)]
        r=launch(*cmd[1:])
        if r.returncode and launch('list',label).returncode==0:raise SystemExit(1)
    if action in('start','restart'):
        if launch('list',label).returncode:
            r=launch('load','-w',str(path))
            if r.returncode:raise SystemExit(1)
        d=jobs[label][1]
        if not d.get('StartCalendarInterval')and not d.get('StartInterval'):
            if launch('start',label).returncode:raise SystemExit(1)
    print('SERVICE_ACTION_OK')
if __name__ == '__main__':
    if os.geteuid() != 0:
        raise SystemExit(77)
    BOOT_POLICY.parent.mkdir(mode=0o700, exist_ok=True)
    with (BOOT_POLICY.parent/'mutations.lock').open('a+b') as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            main()
        except (ValueError, subprocess.CalledProcessError) as error:
            raise SystemExit(str(error))
