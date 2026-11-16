#!/opt/local/bin/python3.12 -I
"""Remove only the marked ArtemLab baseline. Does not flush firewall/restart SSH."""
from pathlib import Path
import os,re,subprocess,tempfile
assert os.geteuid()==0,'root required'
plist='/Library/LaunchDaemons/home.artemlab.fail2ban.plist'
subprocess.run(['/bin/launchctl','unload',plist],check=True)
Path(plist).unlink()  # Prevent a later boot from loading the removed baseline.
subprocess.run(['/usr/local/libexec/artemlab/ipfw_ban.py','clear'],check=True)
ssh=Path('/etc/sshd_config');text=ssh.read_text()
text,count=re.subn(r'^# BEGIN ARTEMLAB SSH BASELINE\n.*?^# END ARTEMLAB SSH BASELINE\n','',text,flags=re.M|re.S)
assert count==1,'SSH marker not found or ambiguous'
p=ssh.with_name('sshd_config.artemlab-rollback');p.write_text(text);p.chmod(0o600)
subprocess.run(['/usr/sbin/sshd','-t','-f',str(p)],check=True);os.replace(p,ssh)
fw=Path('/etc/ipfilter/ipfw.conf');text=fw.read_text()
for label in ['LAN ADMIN GUARD','FAIL2BAN SSH']:
 text=re.sub(r'^# BEGIN ARTEMLAB '+label+r'\n.*?^# END ARTEMLAB '+label+r'\n','',text,flags=re.M|re.S)
p=fw.with_name('ipfw.conf.artemlab-rollback');p.write_text(text);p.chmod(0o644);os.replace(p,fw)
lines=subprocess.check_output(['/sbin/ipfw','-S','list'],text=True).splitlines()
owned=[x for x in lines if x.startswith('11980 ')]
expected='11980 set 0 deny tcp from not 192.168.0.0/24,192.168.6.0/24,127.0.0.0/8 to me dst-port 22,311,625 in ipver 4'
if owned:
 assert owned==[expected],'rule 11980 changed; refusing deletion'
 subprocess.run(['/sbin/ipfw','delete','11980'],check=True)
Path('/etc/newsyslog.d/artemlab-fail2ban.conf').unlink(missing_ok=True)
print('Marked baseline removed. Existing SSH sessions, application services and keys preserved.')
