from pathlib import Path
import plistlib
root=Path('/Users/artem/Servers');output=Path(__file__).parent/'jobs';output.mkdir(exist_ok=True)
jobs={
'voice-journal':('Voice Journal',['/opt/local/bin/python3.12','-I','-B','-u',str(root/'Voice Journal/Source/journal_server.py'),'--host','127.0.0.1','--port','8787','--data',str(root/'Voice Journal/Data'),'--cert',str(root/'Voice Journal/Config/server.crt'),'--key',str(root/'Voice Journal/Config/server.key')]),
'task-tracker':('Task Tracker',['/opt/local/bin/python3.12','-I','-B','-u',str(root/'Tools/run-task-tls.py'),'--host','127.0.0.1','--port','8788','--data',str(root/'Task Tracker/Data'),'--token-file',str(root/'Task Tracker/Config/token')]),
}
for name,(folder,args) in jobs.items():
 job={'Label':'home.artemlab.'+name,'UserName':'artem','GroupName':'staff','ProgramArguments':args,'WorkingDirectory':str(root/folder/'Source'),'RunAtLoad':True,'KeepAlive':True,'ThrottleInterval':10,'Umask':63,'StandardOutPath':str(root/folder/'Logs/stdout.log'),'StandardErrorPath':str(root/folder/'Logs/stderr.log'),'SoftResourceLimits':{'NumberOfFiles':256},'EnvironmentVariables':{'HOME':'/Users/artem','PATH':'/opt/local/bin:/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1','SSL_CERT_FILE':'/opt/local/share/curl/curl-ca-bundle.crt','TZ':'Europe/Moscow'}}
 (output/('home.artemlab.'+name+'.plist')).write_bytes(plistlib.dumps(job))
job={'Label':'home.artemlab.personal-apps-backup','UserName':'artem','GroupName':'staff','ProgramArguments':['/opt/local/bin/python3.12','-I','-B',str(root/'Tools/backup.py'),'--if-due'],'RunAtLoad':True,'StartInterval':3600,'EnvironmentVariables':{'HOME':'/Users/artem','PATH':'/opt/local/bin:/usr/bin:/bin','TZ':'Europe/Moscow'},'Umask':63,'StandardOutPath':str(root/'Logs/backup.log'),'StandardErrorPath':str(root/'Logs/backup-errors.log')}
(output/'home.artemlab.personal-apps-backup.plist').write_bytes(plistlib.dumps(job))
