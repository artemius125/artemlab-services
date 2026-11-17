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


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,required=True,help='Repository/source folder')
    parser.add_argument('--build',type=Path,required=True,help='Folder containing the signed .app')
    parser.add_argument('--user',required=True)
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
    for path in(pending,*pending.rglob('*')):os.chown(path,0,0)
    writes=[];app_moved=False
    def replace(src,dst,mode,user_file=False):
        saved=rollback/str(dst).lstrip('/')
        saved.parent.mkdir(parents=True,exist_ok=True)
        existed=dst.exists()
        if existed:shutil.copy2(dst,saved)
        temporary=dst.with_name('.'+dst.name+'.installation-pending')
        old_gid=os.getegid()
        try:
            if user_file:os.setegid(user.pw_gid);os.seteuid(user.pw_uid)
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
            with os.fdopen(fd,'wb')as out:out.write(src.read_bytes())
            os.chmod(temporary,mode);os.replace(temporary,dst)
        finally:
            if user_file:os.seteuid(0);os.setegid(old_gid)
        writes.append((dst,saved,existed,user_file))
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
        replace(source/'service-control.sh',Path('/usr/local/libexec/artemlab-services'),0o755)
        # Dependencies first: the existing sampler/backup jobs can keep running.
        for name in('generic_backup.py','service_runtime.py','import_project.py','backup.py','desk_data.py','maintenance.py','metrics_service.py','tunnel_readout.py'):
            replace(source/name,home/'Servers/Tools'/name,0o700,True)
        if app.exists():app.rename(rollback/app.name);app_moved=True
        pending.rename(app)
        subprocess.run(['/usr/bin/codesign','-v',str(app)],check=True)
    except BaseException:
        if app_moved:
            if app.exists():shutil.rmtree(app)
            (rollback/app.name).rename(app)
        if pending.exists():shutil.rmtree(pending)
        for dst,saved,existed,user_file in reversed(writes):
            # Read root-only rollback bytes before dropping credentials. Never
            # follow a user-controlled destination link with root privileges.
            content=saved.read_bytes()if existed else None
            mode=saved.stat().st_mode&0o777 if existed else 0o600
            old_gid=os.getegid()
            try:
                if user_file:os.setegid(user.pw_gid);os.seteuid(user.pw_uid)
                if existed:
                    import tempfile
                    fd,temp=tempfile.mkstemp(prefix='.rollback-',dir=dst.parent)
                    try:
                        with os.fdopen(fd,'wb')as out:out.write(content)
                        os.chmod(temp,mode);os.replace(temp,dst)
                    finally:
                        if os.path.exists(temp):os.unlink(temp)
                else:dst.unlink(missing_ok=True)
            finally:
                if user_file:os.seteuid(0);os.setegid(old_gid)
        raise
    print('INSTALLED',info['CFBundleShortVersionString'],'ROLLBACK',rollback)

if __name__=='__main__':main()
