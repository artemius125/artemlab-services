#!/opt/local/bin/python3.12
"""Install reviewed builds only; preserve rollback copies, never touch app databases.
Run as root on the Mac: deploy-upgrade.py SOURCE_ROOT
The native and manager builds must be in cloud-release/ and release/.
"""
from pathlib import Path
import os,sys,shutil,subprocess,time,json,hashlib
assert os.geteuid()==0
source=Path(sys.argv[1]).resolve()
apps=[(source/'cloud-release/CloudPub Desk.app',Path('/Applications/CloudPub Desk.app')),(source/'release/Сервисы ArtemLab.app',Path('/Applications/Сервисы ArtemLab.app'))]
for new,installed in apps:
    subprocess.run(['/usr/bin/codesign','-v',str(new)],check=True)
    assert(new/'Contents/Info.plist').is_file()and installed.is_dir()
backup_root=Path('/var/root/artemlab-security-backups');backup_root.mkdir(exist_ok=True)
backup_dir=backup_root/('upgrade-20261116-'+time.strftime('%H%M%S',time.gmtime()));backup_dir.mkdir(mode=0o700)
helper=Path('/usr/local/libexec/artemlab-services');tools=Path('/Users/artem/Servers/Tools')
shutil.copy2(helper,backup_dir/'artemlab-services')
for name in('backup.py','desk_data.py','maintenance.py'):
    if(tools/name).exists():shutil.copy2(tools/name,backup_dir/name)
for new,installed in apps:shutil.copytree(installed,backup_dir/installed.name)
# Install bundles by rename after the old bundle has been saved; a failed copy leaves the old path intact.
for new,installed in apps:
    staging=installed.with_name(installed.name+'.pending-upgrade')
    if staging.exists():raise RuntimeError('staging path already exists')
    shutil.copytree(new,staging)
    for p in[staging,*staging.rglob('*')]:os.chown(p,0,0)
    subprocess.run(['/usr/bin/codesign','-v',str(staging)],check=True)
    old=installed.with_name(installed.name+'.previous-upgrade')
    if old.exists():raise RuntimeError('previous upgrade path already exists')
    installed.rename(old)
    try:staging.rename(installed)
    except BaseException:old.rename(installed);raise
    shutil.rmtree(old)
shutil.copy2(source/'mac-services/service-control.py',helper);os.chown(helper,0,0);os.chmod(helper,0o755)
for name in('backup.py','desk_data.py','maintenance.py'):
    shutil.copy2(source/'mac-services'/name,tools/name);os.chown(tools/name,501,20);os.chmod(tools/name,0o700)
subprocess.run(['/usr/sbin/visudo','-c'],check=True)
for new,installed in apps:subprocess.run(['/usr/bin/codesign','-v',str(installed)],check=True)
print('INSTALLED_CLOUDPUB_1_5_SERVICE_DESK_3_1')
print('ROLLBACK_DIRECTORY',backup_dir)
