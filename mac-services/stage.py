"""Install exported files without changing a byte of either application's source."""
from pathlib import Path,PurePosixPath
import os,tarfile,shutil,hashlib,json
ROOT=Path.home()/'Servers'
os.umask(0o077)
for slug,folder,source,config,data in [('journal','Voice Journal','opt/voice-journal','etc/voice-journal','var/lib/voice-journal'),('tasks','Task Tracker','opt/spisok-del','etc/spisok-del','var/lib/spisok-del')]:
 base=ROOT/folder
 for name in ['Source','Config','Data','Backups','Logs']:(base/name).mkdir(parents=True,exist_ok=True,mode=0o700)
 count=0
 archive_path=ROOT/'.Migration'/(slug+'-stage.tgz')
 if slug=='journal'and(ROOT/'.Migration/journal-small.tgz').exists():archive_path=ROOT/'.Migration/journal-small.tgz'
 with tarfile.open(archive_path) as archive:
  for item in archive:
   if item.isdir() or (archive_path.name=="journal-small.tgz"and"/.updates-before-27/"in item.name):continue
   name=PurePosixPath(item.name)
   if name.is_absolute()or'..'in name.parts or item.issym():raise RuntimeError('unsafe archive member')
   for prefix,destination in [(source,'Source'),(config,'Config'),(data,'Data')]:
    if item.name.startswith(prefix+'/'):
     target=base/destination/item.name[len(prefix)+1:];target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
     with archive.extractfile(item)as a,open(target,'wb')as b:shutil.copyfileobj(a,b)
     os.chmod(target,0o600);count+=1;break
 print('STAGED',slug,count)
print('STAGING_COMPLETE')
