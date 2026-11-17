"""Small private atomic counters; no request URLs, headers, tokens, or bodies."""
import os,stat,time,plistlib,tempfile,uuid,json
_LAST_HISTORY={}
_LAST_SNAPSHOT={}
from pathlib import Path
FIELDS=('connections','bytes_in','bytes_out')
def routes(connector):
    if hasattr(connector,'routes'):return {k:v for k,v in connector.routes.items()}
    return {'default':connector}
def snapshot(connector):
    return {key:dict(child.metrics,active=len(child.channels),local_port=child.port,connected=child.guid is not None)for key,child in routes(connector).items()}
def save(profile_id,rows,since):
    uuid.UUID(profile_id)
    base=Path.home()/'Library/Application Support/CloudPub Desk/Statistics'
    base.mkdir(parents=True,exist_ok=True,mode=0o700)
    st=base.lstat()
    if not stat.S_ISDIR(st.st_mode)or st.st_uid!=os.getuid()or st.st_mode&0o077:raise ValueError('unsafe statistics directory')
    # The heartbeat remains bounded (30 s) for liveness and history; an unchanged
    # report within that window does not create a temporary file or touch the DB.
    signature=plistlib.dumps({'since':since,'routes':rows},sort_keys=True)
    key=str(base/profile_id);now=time.time();old=_LAST_SNAPSHOT.get(key)
    if old and old[0]==signature and 0<=now-old[1]<29:return
    data=plistlib.dumps({'worker_pid':os.getpid(),'since':since,'updated':time.time(),'routes':rows})
    fd,name=tempfile.mkstemp(prefix='.pending-',dir=base)
    try:
        with os.fdopen(fd,'wb')as f:f.write(data)
        os.replace(name,base/(profile_id+'.plist'))
    finally:
        if os.path.exists(name):os.unlink(name)
    _LAST_SNAPSHOT[key]=(signature,now)
    if rows and now-_LAST_HISTORY.get(profile_id,0)>=30:
        import sqlite3
        history=base/'History.sqlite3'
        fd=os.open(history,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode)or st.st_uid!=os.getuid()or st.st_mode&0o077 or st.st_nlink!=1:raise ValueError('unsafe history database')
        finally:os.close(fd)
        with sqlite3.connect(history,timeout=2)as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS samples(profile TEXT,t REAL,session REAL,port INTEGER,connections INTEGER,bytes_in INTEGER,bytes_out INTEGER,active INTEGER,PRIMARY KEY(profile,t,port))')
            db.execute('CREATE INDEX IF NOT EXISTS samples_time ON samples(t)')
            for row in rows.values():
                db.execute('INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?,?,?)',(profile_id,now,since,row['local_port'],row['connections'],row['bytes_in'],row['bytes_out'],row['active']))
            if now-_LAST_HISTORY.get('_prune',0)>3600:
                db.execute('DELETE FROM samples WHERE t<?',(now-30*86400,));_LAST_HISTORY['_prune']=now
        _LAST_HISTORY[profile_id]=now
