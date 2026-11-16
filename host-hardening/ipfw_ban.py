#!/opt/local/bin/python3.12 -I
"""Root-only Fail2ban SSH action for Apple's ipfw; never bans trusted LANs."""
import fcntl
import ipaddress
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

CONF=Path('/etc/ipfilter/ipfw.conf')
BEGIN='# BEGIN ARTEMLAB FAIL2BAN SSH'
END='# END ARTEMLAB FAIL2BAN SSH'
TRUSTED=[ipaddress.ip_network(n) for n in ['127.0.0.0/8','192.168.0.0/24','192.168.6.0/24']]
PAT=re.compile(r'add (11[0-8][0-9][0-9]|11900) set 17 deny tcp from ([0-9.]+) to me dst-port 22 in\Z')

def run(*args):
    return subprocess.check_output(['/sbin/ipfw',*map(str,args)],text=True)

def save(text):
    info=CONF.stat()
    fd,name=tempfile.mkstemp(prefix='.artemlab-ipfw-',dir=str(CONF.parent))
    try:
        os.fchmod(fd,stat.S_IMODE(info.st_mode));os.fchown(fd,0,0)
        with os.fdopen(fd,'w') as stream:stream.write(text);stream.flush();os.fsync(stream.fileno())
        os.replace(name,CONF)
    finally:
        if os.path.exists(name):os.unlink(name)

def main():
    if os.geteuid()!=0:raise PermissionError('root required')
    fd=os.open('/var/run/artemlab-f2b-action.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'a') as lock:
        info=os.fstat(lock.fileno())
        if info.st_uid!=0 or not stat.S_ISREG(info.st_mode):raise PermissionError('unsafe lock')
        fcntl.flock(lock,fcntl.LOCK_EX)
        text=CONF.read_text()
        if BEGIN in text:
            if text.count(BEGIN)!=1 or text.count(END)!=1:raise ValueError('invalid managed section')
            before,rest=text.split(BEGIN);middle,after=rest.split(END)
        else:before,middle,after=text.rstrip()+'\n\n','', '\n'
        entries={}
        for line in middle.splitlines():
            if not line.strip():continue
            m=PAT.fullmatch(line)
            if not m:raise ValueError('unknown managed rule')
            entries[m[2]]=int(m[1])
        command=sys.argv[1]
        current=run('-S','list')
        lines=current.splitlines()
        if command in ('ban','unban'):
            ip=ipaddress.ip_address(sys.argv[2])
            if ip.version!=4 or any(ip in n for n in TRUSTED):raise ValueError('trusted LAN/loopback/IPv6 is protected')
            address=str(ip)
        if command=='ban':
            number=entries.get(address)
            if number is None:
                used={int(line.split()[0]) for line in lines if line.split()}
                used.update(entries.values())
                number=next(n for n in range(11000,11901) if n not in used)
                entries[address]=number
            # Persist first: Server Admin also loads these rules on native reload.
            section='\n'+''.join(f'add {n} set 17 deny tcp from {ip} to me dst-port 22 in\n' for ip,n in sorted(entries.items()))
            save(before+BEGIN+section+END+after)
            prefix=f'{number:05d} set 17 deny tcp from {address} to me dst-port 22 in'
            if not any(line==prefix for line in lines):
                if any(int(line.split()[0])==number for line in lines):raise ValueError('rule collision')
                run('add',number,'set',17,'deny','tcp','from',address,'to','me','dst-port',22,'in')
        elif command in ('unban','clear'):
            targets=dict(entries) if command=='clear' else ({address:entries[address]} if address in entries else {})
            for ip,number in targets.items():
                same=[line for line in lines if int(line.split()[0])==number]
                expected=f'{number:05d} set 17 deny tcp from {ip} to me dst-port 22 in'
                if same and same!=[expected]:raise ValueError('refusing unrelated rule deletion')
                if same:run('delete',number)
                entries.pop(ip,None)
            section='\n'+''.join(f'add {n} set 17 deny tcp from {ip} to me dst-port 22 in\n' for ip,n in sorted(entries.items()))
            save(before+BEGIN+section+END+after)
        elif command!='check':raise ValueError('unknown operation')

if __name__=='__main__':main()
