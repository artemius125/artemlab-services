#!/opt/local/bin/python3.12
"""Stage the reviewed unified app. Does not stop services or start a second agent."""
from pathlib import Path
import os,sys,shutil,subprocess,time
assert os.geteuid()==0
source=Path(sys.argv[1]).resolve();new=source/'unified-release/Сервисы ArtemLab.app';installed=Path('/Applications/Сервисы ArtemLab.app')
agent=new/'Contents/Helpers/ArtemLab Tunnel Agent.app'
for app in(new,agent):subprocess.run(['/usr/bin/codesign','-v',str(app)],check=True)
backup=Path('/var/root/artemlab-security-backups')/('unified-4-'+time.strftime('%Y%m%d-%H%M%S',time.gmtime()));backup.mkdir(mode=0o700)
for app in(installed,Path('/Applications/CloudPub Desk.app')):
 if app.exists():shutil.copytree(app,backup/app.name)
tools=Path('/Users/artem/Servers/Tools');saved=backup/'Tools';saved.mkdir()
for name in('backup.py','maintenance.py','desk_data.py'):
 if(tools/name).exists():shutil.copy2(tools/name,saved/name)
launch=Path('/Users/artem/Library/LaunchAgents');saved_agents=backup/'LaunchAgents';saved_agents.mkdir()
for name in('home.artemlab.cloudpubdesk.plist','home.artemlab.tunnel-agent.plist','home.artemlab.resource-sampler.plist'):
 if(launch/name).exists():shutil.copy2(launch/name,saved_agents/name)
dock=Path('/Users/artem/Library/Preferences/com.apple.dock.plist')
if dock.exists():shutil.copy2(dock,backup/'dock.plist')
staging=installed.with_name(installed.name+'.unified-pending');shutil.copytree(new,staging)
for p in[staging,*staging.rglob('*')]:os.chown(p,0,0)
old=backup/'pre-rename.app';installed.rename(old)
try:staging.rename(installed)
except BaseException:old.rename(installed);raise
shutil.rmtree(old)
for name in('backup.py','maintenance.py','desk_data.py'):
 pending=tools/(name+'.unified-pending');shutil.copy2(source/'mac-services'/name,pending);os.chown(pending,501,20);os.chmod(pending,0o700);os.replace(pending,tools/name)
for app in(installed,installed/'Contents/Helpers/ArtemLab Tunnel Agent.app'):subprocess.run(['/usr/bin/codesign','-v',str(app)],check=True)
print('UNIFIED_APP_STAGED_WITHOUT_NETWORK_CUTOVER');print('ROLLBACK',backup)
