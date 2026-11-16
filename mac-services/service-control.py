#!/opt/local/bin/python3.12 -I
"""Root-owned launchd control for existing home.artemlab jobs only.
Only the exact read-only 'status' invocation is authorized without a password.
Mutation is invoked through macOS administrator authorization by the UI.
"""
import os,sys,re,stat,plistlib,subprocess,urllib.request,pwd,uuid,shutil,time
from pathlib import Path
BASE=Path('/Library/LaunchDaemons')
BOOT_POLICY=Path('/var/db/artemlab-services/boot-policy.plist')
USER='artem'
HOME=Path('/Users/artem')
PENDING=HOME/'Library/Application Support/ArtemLab ServiceDesk/Pending'
def read_jobs():
    jobs={}
    for p in sorted(BASE.glob('home.artemlab.*.plist')):
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb')as f:
            st=os.fstat(f.fileno())
            if st.st_uid!=0 or st.st_mode&0o022 or not stat.S_ISREG(st.st_mode):continue
            d=plistlib.load(f)
        label=d.get('Label','')
        if label!=p.stem or not re.fullmatch(r'home\.artemlab\.[a-z0-9.-]{1,80}',label):continue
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
def status(jobs):
    results=[]
    overrides={}
    try:overrides=plistlib.loads(Path('/var/db/launchd.db/com.apple.launchd/overrides.plist').read_bytes())
    except (OSError,ValueError):pass
    for label,(p,d) in jobs.items():
        r=launch('list',label);m=re.search(r'"PID"\s*=\s*(\d+)',r.stdout)
        pid=int(m[1])if m else 0
        row={'label':label,'loaded':r.returncode==0,'pid':pid,'scheduled':'StartCalendarInterval'in d or'StartInterval'in d,'enabled':bool(d.get('RunAtLoad')or d.get('KeepAlive')or d.get('StartCalendarInterval')or d.get('StartInterval')),'rss_kib':0,'cpu':'0','uptime':'','keepalive_policy':bool(boot_policies().get(label,d.get('KeepAlive',False))),'last_exit':re.search(r'"LastExitStatus"\s*=\s*(-?\d+)',r.stdout).group(1)if re.search(r'"LastExitStatus"\s*=\s*(-?\d+)',r.stdout)else'','removable':label not in('home.artemlab.cooling','home.artemlab.fail2ban','home.artemlab.personal-apps-backup')}
        if pid:
            fields=call('/bin/ps','-p',str(pid),'-o','rss=,%cpu=,etime=').stdout.split()
            if len(fields)==3:row.update(rss_kib=int(fields[0]),cpu=fields[1],uptime=fields[2])
        if label.startswith('home.artemlab.user.'):
            row.update(custom=True,display_name=d.get('Comment',label),directory=str(HOME/'Servers/Custom'/label[len('home.artemlab.user.'):]),working_dir=d.get('WorkingDirectory',''),local_port=int(d.get('EnvironmentVariables',{}).get('ARTEMLAB_SERVICE_PORT',0)))
        results.append(row)
    sys.stdout.buffer.write(plistlib.dumps({'services':results}))
def validate_request(data):
    if not isinstance(data,dict):raise ValueError('dictionary required')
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
    command=([program]if runtime=='executable'else['/opt/local/bin/python3.12','-B','-u',program]if runtime=='python'else['/bin/bash',program])+args
    return name.strip(),command,cwd,port,data.get('autostart',False)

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
    name,command,cwd,port,auto=validate_request(plistlib.loads(raw))
    path=BASE/(label+'.plist');exists=path.exists()
    if exists!=update:raise ValueError('service existence mismatch')
    was_running=False
    if update:
        jobs=read_jobs()
        if label not in jobs or jobs[label][1].get('UserName')!=USER:raise ValueError('not a managed user service')
        was_running=bool(re.search(r'"PID"\s*=',launch('list',label).stdout))
        backup=Path('/var/root/artemlab-security-backups');backup.mkdir(exist_ok=True)
        shutil.copy2(path,backup/('user-service-'+identity+'-'+str(time.time_ns())+'.plist'))
        if launch('list',label).returncode==0:
            if launch('unload',str(path)).returncode:raise RuntimeError('unable to unload service')
    base=HOME/'Servers/Custom'/identity
    if not base.is_dir()or base.is_symlink()or base.stat().st_uid!=user.pw_uid:raise ValueError('private service folder required')
    logs=Path('/var/log/artemlab-services')/identity
    for directory in[logs.parent,logs]:
        directory.mkdir(exist_ok=True)
        st=directory.lstat()
        if not stat.S_ISDIR(st.st_mode)or st.st_uid!=0 or st.st_mode&0o022:raise ValueError('unsafe log directory')
        os.chmod(directory,0o755)
    for namepart in['stdout.log','stderr.log']:
        fd=os.open(logs/namepart,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode)or st.st_nlink!=1:os.close(fd);raise ValueError('unsafe log file')
        os.fchown(fd,user.pw_uid,user.pw_gid);os.fchmod(fd,0o600);os.close(fd)
    env={'HOME':str(HOME),'PATH':'/opt/local/bin:/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1','ARTEMLAB_SERVICE_DATA':str(base/'Data'),'ARTEMLAB_SERVICE_PORT':str(port)}
    job={'Label':label,'Comment':name,'UserName':USER,'GroupName':'staff','ProgramArguments':command,'WorkingDirectory':cwd,'RunAtLoad':auto,'KeepAlive':auto and bool(plistlib.loads(raw).get('keepalive',True)),'ThrottleInterval':10,'Umask':63,'EnvironmentVariables':env,'StandardOutPath':str(logs/'stdout.log'),'StandardErrorPath':str(logs/'stderr.log')}
    remember_keepalive(label,plistlib.loads(raw).get('keepalive',True))
    pending=BASE/('.'+label+'.pending')
    fd=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
    try:
        with os.fdopen(fd,'wb')as f:plistlib.dump(job,f)
        os.chown(pending,0,0);os.chmod(pending,0o644);os.replace(pending,path)
    finally:
        if pending.exists():pending.unlink()
    if (not update or was_running)and launch('load',str(path)).returncode:raise RuntimeError('unable to load service')
    if (not update or was_running) and launch('start',label).returncode:raise RuntimeError('unable to start service')
    print('USER_SERVICE_SAVED')

def main():
    if os.geteuid()!=0:raise SystemExit(77)
    if len(sys.argv)==3 and sys.argv[1]in('create','update'):
        create_service(sys.argv[2],sys.argv[1]=='update');return
    if len(sys.argv)==4 and sys.argv[1]=='restore':
        app,copy=sys.argv[2:]
        if app not in('journal','tasks')or not re.fullmatch(r'\d{8}T\d{6}-\d{6}Z',copy):raise SystemExit(64)
        label='home.artemlab.'+('voice-journal'if app=='journal'else'task-tracker')
        path,job=read_jobs()[label]
        if job.get('UserName')!=USER:raise SystemExit(64)
        loaded=launch('list',label).returncode==0
        if loaded and launch('unload',str(path)).returncode:raise SystemExit(1)
        try:
            result=subprocess.run(['/usr/bin/sudo','-u',USER,'-H','/opt/local/bin/python3.12','-I','-B',str(HOME/'Servers/Tools/desk_data.py'),'restore-data',label],input=plistlib.dumps({'snapshot':copy}),capture_output=True,timeout=120)
            success=plistlib.loads(result.stdout).get('ok')is True and result.returncode==0
        finally:
            if loaded and launch('load',str(path)).returncode:raise SystemExit(1)
        if not success:raise SystemExit(1)
        print('RESTORE_COMPLETE_SAFETY_BACKUP_RETAINED');return
    jobs=read_jobs()
    if sys.argv[1:]==['status']:status(jobs);return
    if len(sys.argv)!=3 or sys.argv[1]not in('start','stop','restart','remove','autostart-on','autostart-off')or sys.argv[2]not in jobs:raise SystemExit(64)
    action,label=sys.argv[1:];path,_=jobs[label]
    if action.startswith('autostart-'):
        if label in('home.artemlab.cooling','home.artemlab.fail2ban','home.artemlab.personal-apps-backup'):raise SystemExit(64)
        job=jobs[label][1];on=action=='autostart-on'
        policies=boot_policies();wanted=policies.get(label,job.get('KeepAlive',False));remember_keepalive(label,wanted);job['RunAtLoad']=on;job['KeepAlive']=wanted if on else False
        pending=path.with_suffix('.pending')
        with pending.open('wb')as f:plistlib.dump(job,f)
        os.chown(pending,0,0);os.chmod(pending,0o644);os.replace(pending,path)
        print('AUTOSTART_SAVED_FOR_NEXT_BOOT');return
    if action=='remove':
        if label in('home.artemlab.cooling','home.artemlab.fail2ban','home.artemlab.personal-apps-backup')or jobs[label][1].get('UserName')!=USER:raise SystemExit(64)
        if launch('list',label).returncode==0 and launch('unload',str(path)).returncode:raise SystemExit(1)
        backup=Path('/var/root/artemlab-security-backups');backup.mkdir(exist_ok=True)
        shutil.move(str(path),str(backup/('removed-'+label+'-'+str(time.time_ns())+'.plist')))
        print('USER_SERVICE_REMOVED_DATA_RETAINED');return
    if action in('stop','restart'):

        cmd=['/bin/launchctl','unload',str(path)]
        r=launch(*cmd[1:])
        if r.returncode and launch('list',label).returncode==0:raise SystemExit(1)
    if action in('start','restart'):
        if launch('list',label).returncode:
            r=launch('load','-w',str(path))
            if r.returncode:raise SystemExit(1)
        d=jobs[label][1]
        if not d.get('StartCalendarInterval')and not d.get('StartInterval'):launch('start',label)
    print('SERVICE_ACTION_OK')
if __name__=='__main__':main()
