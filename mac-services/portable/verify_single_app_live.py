#!/opt/local/bin/python3.12
"""Optional Mac restore check: copies ONLY Task Tracker to a temporary directory.
Verifies its independent manifest, disables automatic agent imports in the
TEMPORARY database, starts loopback HTTPS on 18788, checks health, removes temp.
Does not install jobs, publish a tunnel, or modify the ready snapshot.
"""
from pathlib import Path
import tempfile,shutil,subprocess,sqlite3,json,ssl,socket,http.client,time
h=Path.home();source=h/'Серверы для переноса/Готовая копия/Список дел'
with tempfile.TemporaryDirectory(prefix='single-app-restore-',dir=h/'Servers/Tools')as tmp:
 app=Path(tmp)/'Список дел';shutil.copytree(source,app)
 subprocess.run(['/opt/local/bin/python3.12',str(app/'Проверить копию.py'),'verify',str(app)],check=True)
 with sqlite3.connect(app/'Данные/spisok.sqlite3')as db:db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',('agent',json.dumps({'automatic':False})))
 p=subprocess.Popen(['/opt/local/bin/python3.12',str(app/'Запустить локально.py'),'--port','18788'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 try:
  for _ in range(60):
   try:
    ctx=ssl.create_default_context(cafile=str(app/'Настройки/server.crt'));s=socket.create_connection(('127.0.0.1',18788),timeout=2);conn=http.client.HTTPSConnection('127.0.0.1',18788,context=ctx);conn.sock=ctx.wrap_socket(s,server_hostname='spisok-del.lan');conn.request('GET','/health');r=conn.getresponse();assert r.status==200;r.read();conn.close();break
   except OSError:
    if p.poll()is not None:raise RuntimeError('restored app did not start')
    time.sleep(.2)
  else:raise RuntimeError('health timeout')
 finally:
  p.terminate()
  try:p.wait(timeout=5)
  except subprocess.TimeoutExpired:p.kill();p.wait()
 print(json.dumps({'task_copied_alone':True,'independent_manifest_valid':True,'restored_https_health':200,'external_journal_folder_required_for_startup':False},indent=2));print('SINGLE_APP_OFFLINE_RESTORE_OK')
