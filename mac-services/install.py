#!/opt/local/bin/python3.12
"""Administrator-only installer for the native replacement of the existing panel."""
from pathlib import Path
import os,shutil,subprocess,time
assert os.geteuid()==0
source=Path('/Users/artem/Developer/CloudPubDesk-1.3-source')
helper=Path('/usr/local/libexec/artemlab-services')
for p in[Path('/usr/local'),helper.parent]:
 st=p.stat();assert st.st_uid==0 and not st.st_mode&0o022 and not p.is_symlink()
shutil.copy2(source/'mac-services/service-control.py',helper);os.chown(helper,0,0);os.chmod(helper,0o755)
spec=Path('/etc/sudoers.d/artemlab-services');spec.parent.mkdir(mode=0o750,exist_ok=True)
spec.write_text('artem ALL=(root) NOPASSWD: /usr/local/libexec/artemlab-services status\n');os.chown(spec,0,0);os.chmod(spec,0o440)
main=Path('/etc/sudoers');line='#include /etc/sudoers.d/artemlab-services'
if line not in main.read_text().splitlines():
 with main.open('a')as out:out.write('\n'+line+'\n')
subprocess.run(['/usr/sbin/visudo','-c'],check=True)
app=Path('/Applications/Сервисы ArtemLab.app');new=Path('/Users/artem/Developer/ServiceDesk-2.1-final/Сервисы ArtemLab.app')
subprocess.run(['/usr/bin/codesign','-v',str(new)],check=True)
backup=Path('/var/root/artemlab-security-backups');backup.mkdir(exist_ok=True)
stamp=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
if app.exists():shutil.move(str(app),str(backup/('Services-ArtemLab-before-native-'+stamp+'.app')))
shutil.copytree(new,app)
for p in[app,*app.rglob('*')]:os.chown(p,0,0)
subprocess.run(['/usr/bin/codesign','-v',str(app)],check=True)
print('NATIVE_PANEL_INSTALLED_READ_ONLY_STATUS_WITHOUT_PASSWORD')
