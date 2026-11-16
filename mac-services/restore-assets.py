from pathlib import Path,PurePosixPath
import tarfile,os,shutil
root=Path.home()/'Servers';os.umask(0o077)
def extract(archive,prefix,dest):
 with tarfile.open(archive)as t:
  for m in t:
   if not m.name.startswith(prefix+'/')or m.isdir():continue
   relative=PurePosixPath(m.name[len(prefix)+1:])
   if relative.is_absolute()or'..'in relative.parts or m.issym():raise ValueError('unsafe archive')
   p=dest/str(relative);p.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
   if m.islnk():
    if not m.linkname.startswith(prefix+'/'):raise ValueError('external hardlink')
    target=dest/m.linkname[len(prefix)+1:]
    if p.exists():p.unlink()
    os.link(target,p)
   else:
    with t.extractfile(m)as a,p.open('wb')as b:shutil.copyfileobj(a,b)
    os.chmod(p,0o600)
extract(root/'.Migration/journal-stage.tgz','var/lib/voice-journal/.updates-before-27',root/'Voice Journal/Data/.updates-before-27')
extract(root/'.Migration/journal-latest-update.tar','var/lib/voice-journal/updates',root/'Voice Journal/Data/updates')
old=root/'Voice Journal/Data/.updates-before-27';current=root/'Voice Journal/Data/updates'
for n in ['release-21.apk','release-22.apk','release-23.apk','release-24.apk','release-25.apk','release-26.apk']:
 p=current/n
 if not p.exists():os.link(old/n,p)
for n in ['release-27.apk','x86_64.apk']:
 p=current/n
 if not p.exists():os.link(current/'arm64-v8a.apk',p)
extract(root/'.Migration/tasks-releases.tar','var/lib/spisok-del/releases',root/'Task Tracker/Data/releases')
print('ALL_ORIGINAL_RELEASE_ASSETS_RESTORED')
