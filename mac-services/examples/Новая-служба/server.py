"""Small local-only example, no external packages or application-specific adapters."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sqlite3

folder=Path(os.environ['ARTEMLAB_SERVICE_DATA'])
folder.mkdir(parents=True,exist_ok=True)
with sqlite3.connect(folder/'example.sqlite3')as db:
    db.execute('CREATE TABLE IF NOT EXISTS visits(t TEXT)')
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        with sqlite3.connect(folder/'example.sqlite3')as db:
            db.execute("INSERT INTO visits VALUES(datetime('now'))")
            count=db.execute('SELECT count(*) FROM visits').fetchone()[0]
        body=json.dumps({'title':os.environ.get('APP_TITLE','Service'),'visits':count},ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*args):pass
HTTPServer(('127.0.0.1',int(os.environ['ARTEMLAB_SERVICE_PORT'])),Handler).serve_forever()
