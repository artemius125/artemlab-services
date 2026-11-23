#!/opt/local/bin/python3.12 -I
"""Install a reviewed build with a root-only rollback and optional activation."""
import argparse
import fcntl
import runpy
import stat
from pathlib import Path
import os
import plistlib
import pwd
import shutil
import subprocess
import time
import tempfile
from contextlib import contextmanager
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_state import InstallJournal, atomic_write, restore_application, sync_directory


APPLICATION = Path('/Applications/Сервисы ArtemLab.app')
ROLLBACK = Path('/var/root/artemlab-security-backups')
RECOVERY = Path('/var/db/artemlab-services/Update-in-progress.plist')


@contextmanager
def file_owner(user):
    old_uid, old_gid = os.geteuid(), os.getegid()
    if user is None:
        yield
        return
    os.setegid(user.pw_gid)
    try:
        os.seteuid(user.pw_uid)
        try:
            yield
        finally:
            os.seteuid(old_uid)
    finally:
        os.setegid(old_gid)


replace_bytes = atomic_write


def restore_files(rollback, writes, user):
    for entry in reversed(writes):
        dst = Path(entry['path'])
        saved = rollback / str(dst).lstrip('/')
        previous = saved.read_bytes() if entry['existed'] else None
        mode = entry['mode']
        with file_owner(user if entry['user_file'] else None):
            if previous is None:
                dst.unlink(missing_ok=True)
            else:
                replace_bytes(dst, previous, mode)


def installation_lock():
    parent = Path('/var/db/artemlab-services')
    parent.mkdir(mode=0o700, exist_ok=True)
    info = parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid or info.st_mode & 0o022:
        raise ValueError('Unsafe installation lock directory')
    fd = os.open(parent/'install.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    lock = os.fdopen(fd, 'a+b')
    info = os.fstat(lock.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_nlink != 1:
        lock.close()
        raise ValueError('Unsafe installation lock')
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def recover(journal, source):
    if not journal.location.exists() and not journal.location.is_symlink():
        return False
    state = journal.read()
    rollback = journal.rollback(state)
    if not state.get('committed'):
        owner = pwd.getpwnam(state['user'])
        if state.get('activation'):
            snapshot = journal.activation(state, state['activation'])
            restore = runpy.run_path(str(source/'configure-system-tunnels.py'))['restore']
            restore(snapshot)
        else:
            restore_application(APPLICATION, rollback, state['had_app'])
            manifest = rollback/'Installed-files.plist'
            if manifest.is_file():
                restore_files(rollback, plistlib.loads(manifest.read_bytes()), owner)
        print('PREVIOUS_INSTALLATION_RECOVERED', rollback)
    journal.finish(state)
    return True


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,required=True,help='Repository/source folder')
    parser.add_argument('--build',type=Path,required=True,help='Folder containing the signed .app')
    parser.add_argument('--user',required=True)
    parser.add_argument('--update-cooling',action='store_true',help='Replace the configured Macmini3,1 cooling executable for its next restart')
    parser.add_argument('--activate', action='store_true', help='Switch and verify the existing system jobs')
    parser.add_argument('--recover-only', action='store_true')
    parser.add_argument('--keychain-interactive', action='store_true', help='Allow the usual System Keychain administrator confirmation')
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit('Administrator required')
    with installation_lock():
        root = ROLLBACK.resolve()
        journal = InstallJournal(RECOVERY, root, APPLICATION.parent)
        recovered = recover(journal, args.source.resolve()/'mac-services')
        if args.recover_only:
            if not recovered:
                print('NO_INTERRUPTED_UPDATE')
        else:
            install(args, journal)


def install(args, journal):
    user=pwd.getpwnam(args.user)
    if user.pw_uid<500:raise ValueError('Use a regular service account')
    home=Path(user.pw_dir)
    source=args.source.resolve()/'mac-services'
    new=args.build.resolve()/'Сервисы ArtemLab.app'
    helper='Contents/Helpers/ArtemLab Tunnel Agent.app'
    for bundle in(new,new/helper):subprocess.run(['/usr/bin/codesign','-v',str(bundle)],check=True)
    info=plistlib.loads((new/'Contents/Info.plist').read_bytes())
    if info['CFBundleIdentifier']!='home.artemlab.ServiceDesk':raise ValueError('Wrong application')
    rollback_root = journal.rollback_root
    rollback_root.mkdir(mode=0o700, exist_ok=True)
    st = rollback_root.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid or st.st_mode & 0o077:
        raise ValueError('Unsafe rollback directory')
    rollback = rollback_root/('unified-'+info['CFBundleShortVersionString']+'-'+str(time.time_ns()))
    rollback.mkdir(mode=0o700)
    app=APPLICATION
    staging = Path(tempfile.mkdtemp(prefix='.artemlab-update-', dir=app.parent))
    staging.chmod(0o755)
    pending = staging/app.name
    writes = []
    state = {'user': user.pw_name, 'rollback': rollback.name, 'stage': staging.name,
             'had_app': app.exists()}
    journal.write(state)
    manifest = rollback/'Installed-files.plist'
    replace_bytes(manifest, plistlib.dumps(writes), 0o600)

    def replace(src, dst, mode, user_file=False):
        content = src.read_bytes()
        with file_owner(user if user_file else None):
            if dst.is_symlink():
                raise ValueError('Unexpected installation target link')
            try:
                prior = dst.read_bytes()
                previous_mode = dst.stat().st_mode & 0o777
            except FileNotFoundError:
                prior = None
                previous_mode = mode
        if prior is not None:
            saved = rollback / str(dst).lstrip('/')
            saved.parent.mkdir(parents=True, exist_ok=True)
            replace_bytes(saved, prior, 0o600)
        entry = dict(path=str(dst), user_file=user_file, existed=prior is not None, mode=previous_mode)
        writes.append(entry)
        replace_bytes(manifest, plistlib.dumps(writes), 0o600)
        with file_owner(user if user_file else None):
            replace_bytes(dst, content, mode)
    try:
        shutil.copytree(new,pending,symlinks=True)
        for path in (pending, *pending.rglob('*')):
            if path.is_symlink() and not path.resolve(strict=True).is_relative_to(pending):
                raise ValueError('Unexpected external bundle link')
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                path.chmod(0o755)
            elif stat.S_ISREG(mode):
                path.chmod(0o755 if mode & 0o111 else 0o644)
            os.lchown(path, 0, 0)
        if args.activate:
            configured = Path('/Library/Application Support/ArtemLab/Installation.plist')
            if not app.is_dir() or not configured.is_file() or plistlib.loads(configured.read_bytes()).get('UserName') != args.user:
                raise ValueError('Для обновления нужна рабочая установка ArtemLab этого пользователя.')
            prepare_keychain = [str(pending/'Contents/Helpers/KeychainUpgrade'), 'staged']
            if args.keychain_interactive:
                namespace = runpy.run_path(str(source/'configure-system-tunnels.py'))['aqua_process'](user)
                if not namespace:
                    raise ValueError('Для подтверждения Связки ключей нужен открытый графический сеанс владельца.')
                prepare_keychain = ['/bin/launchctl', 'bsexec', namespace,
                                    *prepare_keychain, '--interactive']
            subprocess.run(prepare_keychain, check=True, timeout=300)
            for bundle in (app, pending):
                subprocess.run(['/usr/bin/sudo', '-u', user.pw_name, '-H',
                                str(bundle/helper/'Contents/MacOS/TunnelAgent'), '--check-credentials'],
                               check=True, timeout=20)
        installation=Path('/Library/Application Support/ArtemLab')
        installation.mkdir(exist_ok=True,mode=0o755)
        if installation.is_symlink()or installation.stat().st_uid!=0 or installation.stat().st_mode&0o022:raise ValueError('Unsafe installation directory')
        settings=plistlib.loads((installation/'Installation.plist').read_bytes())if(installation/'Installation.plist').exists()else{}
        settings['UserName']=user.pw_name
        config=rollback/'New-installation.plist';config.write_bytes(plistlib.dumps(settings));config.chmod(0o644)
        replace(config,installation/'Installation.plist',0o644)
        old_identity = app/helper/'Contents/Resources/cloudpub-identity.json'
        new_identity = home/'Library/Application Support/CloudPub Desk/LegacyRoutes.json'
        if old_identity.is_file() and not new_identity.exists():
            if old_identity.is_symlink() or old_identity.stat().st_uid != 0:
                raise ValueError('Unsafe legacy identity in existing application')
            replace(old_identity,new_identity,0o600,True)
        replace(source/'service_runtime.py',Path('/usr/local/libexec/service_runtime.py'),0o644)
        replace(source/'service_logs.py',Path('/usr/local/libexec/service_logs.py'),0o644)
        replace(source/'service_accounts.py',Path('/usr/local/libexec/service_accounts.py'),0o644)
        replace(source/'service_access.py',Path('/usr/local/libexec/service_access.py'),0o644)
        replace(source/'install_state.py',Path('/usr/local/libexec/install_state.py'),0o644)
        replace(source/'service-control.py',Path('/usr/local/libexec/artemlab-services.py'),0o755)
        replace(args.build.resolve()/'artemlab-service-status',Path('/usr/local/libexec/artemlab-service-status'),0o755)
        if args.update_cooling:
            cooling=Path('/usr/local/libexec/artemlab-cooling')
            if not cooling.is_file() or not Path('/Library/LaunchDaemons/home.artemlab.cooling.plist').is_file():
                raise ValueError('Cooling must already be configured on this host')
            model=subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()
            if model!='Macmini3,1':
                raise ValueError('Wrong hardware for ArtemLab cooling')
            candidate=args.build.resolve()/'artemlab-cooling'
            replace(candidate,cooling,0o755)
        replace(source/'service-control.sh',Path('/usr/local/libexec/artemlab-services'),0o755)
        # Dependencies first: the existing sampler/backup jobs can keep running.
        for name in('generic_backup.py','service_catalog.py','service_runtime.py','service_logs.py','service_accounts.py','import_project.py','backup.py','backup_remediation.py','desk_data.py','maintenance.py','metrics_service.py','tunnel_readout.py','run-task-tls.py','local_journal.py'):
            replace(source/name,home/'Servers/Tools'/name,0o700,True)
        replace(source/'portable/export_portable.py',home/'Servers/Tools/export-portable.py',0o700,True)
        if app.exists():
            app.rename(rollback/app.name)
            sync_directory(rollback)
        pending.rename(app)
        sync_directory(app.parent)
        subprocess.run(['/usr/bin/codesign','-v',str(app)],check=True)
        if args.activate:
            activate = runpy.run_path(str(source/'configure-system-tunnels.py'))['activate']

            def record_activation(snapshot):
                state['activation'] = snapshot.name
                journal.write(state)

            activate(rollback, record_recovery=record_activation)
        state['committed'] = True
        journal.write(state)
    except BaseException:
        recover(journal, source)
        raise
    journal.finish(state)
    print('INSTALLED',info['CFBundleShortVersionString'],'ROLLBACK',rollback)

if __name__=='__main__':main()
