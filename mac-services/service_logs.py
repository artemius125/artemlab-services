"""Private bounded stdout/stderr logging for managed services."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import selectors
import stat
import sys

MAX_BYTES = 2 * 1024 * 1024
GENERATIONS = 2
LINE_LIMIT = 64 * 1024
NAMES = ('stdout.log', 'stderr.log')
AUTH = re.compile(r'(?i)\b(Basic|Bearer)\s+[^\s,;]+')
STRUCTURED = re.compile(
    r'''(?ix)((?:password|passwd|api[_-]?key|access[_-]?token|token|secret)
    ["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;]+)'''
)
URL = re.compile(r'(?i)(https?://)[^/\s@]+@')
KEY_BOUNDARY = re.compile(r'-----\s*(BEGIN|END)\s+[A-Z0-9 ]*PRIVATE KEY-----')


class Redactor:
    def __init__(self):
        self.private_key = False

    def line(self, source):
        boundary = KEY_BOUNDARY.search(source)
        if boundary:
            self.private_key = boundary.group(1) == 'BEGIN'
            return '[скрыт закрытый ключ]'
        if self.private_key:
            return '[скрыт закрытый ключ]'
        source = AUTH.sub(r'\1 [скрыто]', source)
        source = STRUCTURED.sub(r'\1[скрыто]', source)
        return URL.sub(r'\1[скрыто]@', source)


def safe_stat(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077 or info.st_nlink != 1):
        raise ValueError('Unsafe service log')
    return info


def append(path, line, max_bytes=MAX_BYTES):
    raw = line.encode('utf-8', errors='replace')
    try:
        size = safe_stat(path).st_size
    except FileNotFoundError:
        size = 0
    if size and size + len(raw) > max_bytes:
        for index in range(GENERATIONS, 0, -1):
            source = path if index == 1 else path.with_name(f'{path.name}.{index-1}')
            target = path.with_name(f'{path.name}.{index}')
            try:
                safe_stat(source)
            except FileNotFoundError:
                continue
            if target.exists() or target.is_symlink():
                safe_stat(target)
            source.rename(target)
    fd = os.open(path, os.O_APPEND | os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, 'ab') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
            raise ValueError('Unsafe service log')
        stream.write(raw)


class LogStream:
    def __init__(self, path):
        self.path = path
        self.redactor = Redactor()
        self.buffer = bytearray()
        self.discard = False
        self.writable = True

    def emit(self, raw):
        timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        message = self.redactor.line(raw.decode('utf-8', 'replace').rstrip('\r'))
        if self.writable:
            try:
                append(self.path, f'{timestamp} {message}\n')
            except (OSError, ValueError):
                self.writable = False

    def receive(self, chunk):
        parts = chunk.split(b'\n')
        for part in parts[:-1]:
            self.collect(part)
            if not self.discard:
                self.emit(self.buffer)
            self.buffer.clear()
            self.discard = False
        self.collect(parts[-1])

    def collect(self, part):
        if self.discard:
            return
        if len(part) + len(self.buffer) > LINE_LIMIT:
            self.emit('[строка превышает лимит]'.encode())
            self.buffer.clear()
            self.discard = True
        else:
            self.buffer.extend(part)

    def finish(self):
        if self.buffer and not self.discard:
            self.emit(self.buffer)


def drain(readers, directory):
    unfinished = dict(zip(readers, (LogStream(directory/name) for name in NAMES)))
    with selectors.SelectSelector() as selector:
        for fd, stream in unfinished.items():
            selector.register(fd, selectors.EVENT_READ, stream)
        while selector.get_map():
            for key, _ in selector.select():
                raw = os.read(key.fd, 16384)
                if not raw:
                    key.data.finish()
                    selector.unregister(key.fd)
                    os.close(key.fd)
                else:
                    key.data.receive(raw)


def redirect(directory):
    directory = Path(directory)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Журналы службы должны храниться в закрытой папке владельца.')
    pairs = [os.pipe(), os.pipe()]
    child = os.fork()
    if not child:
        for _, write in pairs:
            os.close(write)
        try:
            drain([read for read, _ in pairs], directory)
        except (OSError, ValueError):
            os._exit(74)
        os._exit(0)
    for index, (read, write) in enumerate(pairs, 1):
        os.close(read)
        os.dup2(write, index)
        os.close(write)


def wrapped_job(job, directory, tools):
    """Keep launchd as supervisor and use the original program in the same PID."""
    result = dict(job)
    env = dict(job.get('EnvironmentVariables', {}))
    if env.get('ARTEMLAB_LOG_DIRECTORY'):
        return result
    args = job.get('ProgramArguments', [])
    program = job.get('Program') or (args[0] if args else '')
    if not args or not Path(program).is_absolute():
        raise ValueError('Для ротации нужен абсолютный путь программы службы.')
    if job.get('Program'):
        args = [program, *args[1:]]
    for key, setting in (('StandardOutPath', 'ARTEMLAB_PREVIOUS_STDOUT'),
                         ('StandardErrorPath', 'ARTEMLAB_PREVIOUS_STDERR')):
        previous = job.get(key)
        if previous and previous != '/dev/null':
            env[setting] = previous
        result[key] = '/dev/null'
    result.pop('Program', None)
    env['ARTEMLAB_LOG_DIRECTORY'] = str(directory)
    result['EnvironmentVariables'] = env
    result['ProgramArguments'] = [
        '/opt/local/bin/python3.12', '-I', '-B', str(tools/'service_logs.py'), *args,
    ]
    return result


if __name__ == '__main__':
    if not os.getuid() or len(sys.argv) < 2:
        raise SystemExit(77)
    command = sys.argv[1:]
    redirect(os.environ['ARTEMLAB_LOG_DIRECTORY'])
    os.execve(command[0], command, os.environ)
