"""Private read-only metrics service. One warm interpreter, one sampling clock.

Mutating backup/restore operations remain explicit CLI jobs. This socket never
accepts paths, executable names, credentials or privileged control commands.
"""
import fcntl
import os
import plistlib
import signal
import socket
import stat
import sys
import struct
import time
import threading

REQUEST_LIMIT=32768
REPLY_LIMIT=2_000_000
_HISTORY_QUERIES=threading.BoundedSemaphore(2)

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
    if request.get('action') in ('overview','tunnel-readout'):
        if not _HISTORY_QUERIES.acquire(blocking=False):
            raise ValueError('History readers busy')
        try:return _dispatch(request,maintenance)
        finally:_HISTORY_QUERIES.release()
    return _dispatch(request,maintenance)


def _dispatch(request,maintenance):
    action=request.get('action');params=request.get('params',{})
    if not isinstance(params,dict):raise ValueError('Invalid parameters')
    if action=='status':
        snapshot=maintenance._LAST_STATUS
        explicit=params.get('refresh') is True
        if explicit or not snapshot or time.time()-snapshot['updated']>25:
            return maintenance.read_state(force=explicit)
        return snapshot
    if action=='tunnel-readout':
        import tunnel_readout
        result=tunnel_readout.readout(request.get('label',''),params.get('hours',24),port_filter=params.get('port'))
        snapshot=maintenance._LAST_STATUS
        if not snapshot or time.time()-snapshot['updated']>25:
            snapshot=maintenance.read_state()
        result['tunnel_resources']=snapshot.get('tunnel_resources',{})
        return result
    actions={'overview':maintenance.overview,'logs':maintenance.logs,'backups':maintenance.backup_result}
    if action not in actions or (action == 'backups' and {'save_policy', 'policy'} & params.keys()):
        raise ValueError('Read-only operation required')
    label=request.get('label')
    if not isinstance(label,str):raise ValueError('Invalid service')
    result=actions[action](maintenance.data.metadata(label),params)
    result['ok']=True
    return result

def handle(connection,maintenance,reload_policy=None):
    with connection:
        connection.settimeout(3)
        try:
            request = receive(connection)
            if request.get('action') == 'history-policy' and reload_policy is not None:
                result = {'ok': True, 'enabled': reload_policy()}
            else:
                result = dispatch(request, maintenance)
                if request.get('action') == 'overview':
                    result['history_enabled'] = maintenance.PERSIST_HISTORY
        except Exception:result={'ok':False,'error':'Не удалось прочитать состояние службы.'}
        raw=plistlib.dumps(result,fmt=plistlib.FMT_BINARY)
        if len(raw)>REPLY_LIMIT:raw=plistlib.dumps({'ok':False,'error':'Слишком большой ответ.'})
        try:connection.sendall(struct.pack('!I',len(raw))+raw)
        except OSError:pass

class SamplingClock:
    def __init__(self, maintenance):
        self.maintenance = maintenance
        self.condition = threading.Condition()
        self.closed = False
        self.generation = 0

    def reload_policy(self):
        with self.condition:
            enabled = self.maintenance.history_policy()
            if self.maintenance.PERSIST_HISTORY != enabled:
                self.maintenance.apply_history_policy(enabled)
                self.generation += 1
                self.condition.notify_all()
            return enabled

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()

    def run(self):
        failed = False
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.maintenance.PERSIST_HISTORY)
                if self.closed:
                    return
                generation = self.generation
            try:
                self.maintenance.read_state(sample=True)
            except Exception:
                if not failed:
                    print('RESOURCE_SAMPLING_FAILED', file=sys.stderr, flush=True)
                failed = True
            else:
                if failed:
                    print('RESOURCE_SAMPLING_RESUMED', file=sys.stderr, flush=True)
                failed = False
            with self.condition:
                self.condition.wait_for(lambda: self.closed or generation != self.generation, timeout=30)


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
            clock=SamplingClock(maintenance)
            clock.reload_policy()
            slots=threading.BoundedSemaphore(4)
            def handle_client(connection):
                try:handle(connection,maintenance,clock.reload_policy)
                finally:slots.release()
            sampler=threading.Thread(target=clock.run,daemon=True)
            sampler.start()
            try:
                while True:
                    connection,_=server.accept()
                    if slots.acquire(blocking=False):
                        threading.Thread(target=handle_client,args=(connection,),daemon=True).start()
                    else:connection.close()
            finally:
                clock.close()
                path.unlink(missing_ok=True)
