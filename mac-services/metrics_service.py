"""Private read-only metrics service. One warm interpreter, one sampling clock.

Mutating backup/restore operations remain explicit CLI jobs. This socket never
accepts paths, executable names, credentials or privileged control commands.
"""
import fcntl
import os
from pathlib import Path
import plistlib
import select
import signal
import socket
import stat
import sys
import struct
import time

REQUEST_LIMIT=32768
REPLY_LIMIT=2_000_000

def receive(connection):
    def exact(n):
        data=bytearray()
        while len(data)<n:
            part=connection.recv(n-len(data))
            if not part:raise ValueError('Incomplete request')
            data.extend(part)
        return bytes(data)
    size=struct.unpack('!I',exact(4))[0]
    if not 0<size<=REQUEST_LIMIT:raise ValueError('Request too large')
    request=plistlib.loads(exact(size))
    if not isinstance(request,dict):raise ValueError('Invalid request')
    return request

def dispatch(request,maintenance):
    action=request.get('action');params=request.get('params',{})
    if not isinstance(params,dict):raise ValueError('Invalid parameters')
    if action=='status':return maintenance.read_state()
    if action=='tunnel-readout':
        import tunnel_readout
        return tunnel_readout.readout(request.get('label',''),params.get('hours',24),port_filter=params.get('port'))
    actions={'overview':maintenance.overview,'logs':maintenance.logs,'backups':maintenance.backup_result}
    if action not in actions:raise ValueError('Read-only operation required')
    label=request.get('label')
    if not isinstance(label,str):raise ValueError('Invalid service')
    result=actions[action](maintenance.data.metadata(label),params)
    result['ok']=True
    return result

def handle(connection,maintenance):
    with connection:
        connection.settimeout(3)
        try:result=dispatch(receive(connection),maintenance)
        except Exception:result={'ok':False,'error':'Не удалось прочитать состояние службы.'}
        raw=plistlib.dumps(result,fmt=plistlib.FMT_BINARY)
        if len(raw)>REPLY_LIMIT:raw=plistlib.dumps({'ok':False,'error':'Слишком большой ответ.'})
        try:connection.sendall(struct.pack('!I',len(raw))+raw)
        except OSError:pass

def serve(maintenance):
    os.umask(0o077)
    base=maintenance.data.SUPPORT
    st=base.lstat()
    if not stat.S_ISDIR(st.st_mode)or st.st_uid!=os.getuid()or st.st_mode&0o077:raise ValueError('Unsafe service directory')
    fd=os.open(base/'Metrics.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=base/'Metrics.sock'
        try:
            st=path.lstat()
            if not stat.S_ISSOCK(st.st_mode)or st.st_uid!=os.getuid():raise ValueError('Unsafe service socket')
            path.unlink()
        except FileNotFoundError:pass
        def stop(signum,frame):raise SystemExit(0)
        signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)as server:
            server.bind(str(path));os.chmod(path,0o600);server.listen(4)
            next_sample=0.;failed=False
            try:
                while True:
                    now=time.monotonic()
                    if now>=next_sample:
                        try:maintenance.read_state(sample=True)
                        except Exception:
                            if not failed:print('RESOURCE_SAMPLING_FAILED',file=sys.stderr,flush=True)
                            failed=True
                        else:
                            if failed:print('RESOURCE_SAMPLING_RESUMED',file=sys.stderr,flush=True)
                            failed=False
                        next_sample=time.monotonic()+30
                    ready,_,_=select.select([server],[],[],max(0,next_sample-time.monotonic()))
                    if ready:handle(server.accept()[0],maintenance)
            finally:path.unlink(missing_ok=True)
