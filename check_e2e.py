"""Validate the synthetic target from a separate machine, with TLS verification."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import sys
import time
import subprocess
import tempfile

url = sys.argv[1].rstrip('/')
blob = bytes(range(256)) * 4096


def request(path='/', data=None):
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / 'body'
        command = ['curl', '--silent', '--show-error', '--fail', '--max-time', '40',
                   '--output', str(output), '--write-out', '%{http_code}']
        if len(sys.argv) > 3:
            command += ['--interface', sys.argv[3]]
        if data is not None:
            command += ['--data-binary', '@-']
        status = int(subprocess.check_output(command + [url + path], input=data))
        body = output.read_bytes()
    expected = (hashlib.sha256(data).hexdigest().encode() if data is not None else
                blob if path == '/blob' else b'Snow Leopard CloudPub compatibility proof\n')
    assert body == expected, (len(body), body[:100])
    return {'path': path, 'method': 'POST' if data is not None else 'GET',
            'status': status, 'bytes': len(body),
            'seconds': round(time.monotonic() - started, 3),
            'sha256': hashlib.sha256(body).hexdigest()}


results = []
for path, data in [('/', None), ('/blob', None), ('/', blob)]:
    results.append(request(path, data))
    print(json.dumps(results[-1]), flush=True)
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    for result in pool.map(lambda _: request('/blob'), range(4)):
        results.append(result)
        print(json.dumps(result), flush=True)
Path(sys.argv[2]).write_text(json.dumps(results, indent=2) + '\n')
