#!/opt/local/bin/python3.12 -I
"""Install a reviewed build with a root-only rollback; does not restart services."""
import argparse
from pathlib import Path
import os
import plistlib
import pwd
import shutil
import subprocess
import time
import tempfile
from contextlib import contextmanager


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


def replace_bytes(path, content, mode):
    fd, temporary = tempfile.mkstemp(prefix='.artemlab-install-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            os.fchmod(fd, mode)
            output.write(content)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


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


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,required=True,help='Repository/source folder')
    parser.add_argument('--build',type=Path,required=True,help='Folder containing the signed .app')
    parser.add_argument('--user',required=True)
    parser.add_argument('--update-cooling',action='store_true',help='Replace the configured Macmini3,1 cooling executable for its next restart')
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit('Administrator required')
    user=pwd.getpwnam(args.user)
    if user.pw_uid<500:raise ValueError('Use a regular service account')
    home=Path(user.pw_dir)
    source=args.source.resolve()/'mac-services'
    new=args.build.resolve()/'Сервисы ArtemLab.app'
    helper='Contents/Helpers/ArtemLab Tunnel Agent.app'
    for bundle in(new,new/helper):subprocess.run(['/usr/bin/codesign','-v',str(bundle)],check=True)
    info=plistlib.loads((new/'Contents/Info.plist').read_bytes())
    if info['CFBundleIdentifier']!='home.artemlab.ServiceDesk':raise ValueError('Wrong application')
    rollback=Path('/var/root/artemlab-security-backups')/('unified-'+info['CFBundleShortVersionString']+'-'+str(time.time_ns()))
    rollback.mkdir(mode=0o700)
    app=Path('/Applications/Сервисы ArtemLab.app')
    pending=app.with_name(app.name+'.install-pending')
    if pending.exists():raise ValueError('A previous installation is incomplete')
    shutil.copytree(new,pending,symlinks=True)
    for path in (pending, *pending.rglob('*')):
        if path.is_symlink() and not path.resolve(strict=True).is_relative_to(pending):
            raise ValueError('Unexpected external bundle link')
        os.lchown(path, 0, 0)
    writes = []
    app_moved = False
    new_installed = False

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
            saved.write_bytes(prior)
        entry = dict(path=str(dst), user_file=user_file, existed=prior is not None, mode=previous_mode)
        with file_owner(user if user_file else None):
            replace_bytes(dst, content, mode)
        writes.append(entry)
    try:
        installation=Path('/Library/Application Support/ArtemLab')
        installation.mkdir(exist_ok=True,mode=0o755)
        if installation.is_symlink()or installation.stat().st_uid!=0 or installation.stat().st_mode&0o022:raise ValueError('Unsafe installation directory')
        settings=plistlib.loads((installation/'Installation.plist').read_bytes())if(installation/'Installation.plist').exists()else{}
        settings['UserName']=user.pw_name
        config=rollback/'New-installation.plist';config.write_bytes(plistlib.dumps(settings));config.chmod(0o644)
        replace(config,installation/'Installation.plist',0o644)
        replace(source/'service_runtime.py',Path('/usr/local/libexec/service_runtime.py'),0o644)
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
        for name in('generic_backup.py','service_catalog.py','service_runtime.py','import_project.py','backup.py','desk_data.py','maintenance.py','metrics_service.py','tunnel_readout.py','run-task-tls.py','local_journal.py'):
            replace(source/name,home/'Servers/Tools'/name,0o700,True)
        replace(source/'portable/export_portable.py',home/'Servers/Tools/export-portable.py',0o700,True)
        if app.exists():app.rename(rollback/app.name);app_moved=True
        pending.rename(app)
        new_installed = True
        subprocess.run(['/usr/bin/codesign','-v',str(app)],check=True)
        (rollback/'Installed-files.plist').write_bytes(plistlib.dumps(writes))
    except BaseException:
        if new_installed and app.exists():shutil.rmtree(app)
        if app_moved:
            (rollback/app.name).rename(app)
        if pending.exists():shutil.rmtree(pending)
        restore_files(rollback, writes, user)
        raise
    print('INSTALLED',info['CFBundleShortVersionString'],'ROLLBACK',rollback)

if __name__=='__main__':main()
