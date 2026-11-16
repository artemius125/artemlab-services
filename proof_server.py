"""Loopback-only synthetic HTTP target; never serves files from disk."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib

BLOB = bytes(range(256)) * 4096

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def reply(self, body):
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(BLOB if self.path == '/blob' else b'Snow Leopard CloudPub compatibility proof\n')

    def do_POST(self):
        n = int(self.headers.get('Content-Length', '0'))
        if not 0 <= n <= 2**20:
            self.send_error(413)
            return
        self.reply(hashlib.sha256(self.rfile.read(n)).hexdigest().encode())

    def log_message(self, *_):
        pass

if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 18096), Handler).serve_forever()
