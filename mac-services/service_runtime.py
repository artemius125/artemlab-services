#!/opt/local/bin/python3.12 -I
"""User-level launch preparation. No shell evaluation, root runtime or secret output."""
import json
import os
from pathlib import Path
import plistlib
import re
import socket
import stat
import subprocess
import sys
import time

ENV_KEY = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,127}\Z')
SENSITIVE_SETTING = re.compile(r'(?:^|[-_])(?:password|passwd|token|secret|credential|api[-_]?key|private[-_]?key)(?:[-_]|$)', re.I)
LABEL = re.compile(r'home\.artemlab\.[a-z0-9.-]{1,80}\Z')
RESERVED = {'HOME', 'PATH', 'USER', 'LOGNAME', 'SHELL', 'ARTEMLAB_SERVICE_DATA', 'ARTEMLAB_SERVICE_PORT', 'ARTEMLAB_LOG_DIRECTORY', 'ARTEMLAB_RUNTIME_OWNER_UID', 'ARTEMLAB_RUNTIME_STATE_DIRECTORY', 'ARTEMLAB_MANAGED_OWNER'}

def private_plist(path, *, owner=None):
    owner = os.getuid() if owner is None else owner
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != owner or st.st_mode & 0o077 or st.st_size > 131072:
            raise ValueError('Настройки должны принадлежать пользователю и иметь права 600.')
        return plistlib.load(stream)

def environment(text):
    if not isinstance(text, str) or len(text) > 16384:
        raise ValueError('Слишком большой список переменных окружения.')
    result = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, separator, value = line.partition('=')
        if not separator or not ENV_KEY.fullmatch(key) or key in RESERVED or key.startswith(('DYLD_', 'LD_', 'PYTHON')) or '\0' in value or key in result:
            raise ValueError('Переменные: ИМЯ=значение, без повторов и системных имён.')
        # Values are literal. No source/eval, expansion, unquoting or secret logging.
        result[key] = value
    return result

def validate_credential_references(data):
    for key, value in environment(data.get('environment', '')).items():
        if key.endswith('_FILE') and SENSITIVE_SETTING.search(key):
            path = Path(value)
            if not path.is_absolute():
                raise ValueError('Для секретной переменной укажите абсолютный путь к закрытому файлу.')
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                    raise ValueError('Файл секрета должен принадлежать владельцу и быть закрыт для остальных.')
        elif SENSITIVE_SETTING.search(key):
            raise ValueError('Секретные значения указываются через переменные *_FILE.')
    for argument in data.get('arguments', ()):
        key = argument.split('=', 1)[0]
        if key.startswith('-') and SENSITIVE_SETTING.search(key) and not key.lower().endswith(('-file', '_file')):
            raise ValueError('В аргументах используйте путь к файлу секрета.')


def configuration(data):
    env = environment(data.get('environment', ''))
    dependencies = data.get('dependencies', [])
    if not isinstance(dependencies, list) or len(dependencies) > 32 or any(not isinstance(x, str) or not LABEL.fullmatch(x) for x in dependencies):
        raise ValueError('Некорректный список зависимых служб.')
    probes = data.get('connections', [])
    if not isinstance(probes, list) or len(probes) > 32:
        raise ValueError('Не более 32 проверок соединений.')
    for probe in probes:
        if not isinstance(probe, str) or not re.fullmatch(r'[a-zA-Z0-9._-]{1,253}:[0-9]{1,5}', probe):
            raise ValueError('Соединения: хост:порт, одна строка — одно соединение.')
        if not 1 <= int(probe.rsplit(':', 1)[1]) <= 65535:
            raise ValueError('Некорректный порт соединения.')
    interpreter = data.get('interpreter', '/opt/local/bin/python3.12')
    if not isinstance(interpreter, str) or not Path(interpreter).is_absolute() or ('interpreter' in data and not os.access(interpreter, os.X_OK)):
        raise ValueError('Выберите существующий исполняемый интерпретатор.')
    if data.get('origin_protocol','http')not in('http','https'):raise ValueError('Выберите HTTP или HTTPS.')
    ca=data.get('origin_ca','')
    if not isinstance(ca,str)or(ca and(not Path(ca).is_absolute()or not Path(ca).is_file())):raise ValueError('Выберите существующий PEM-сертификат локального сервера.')
    directory=data.get('data_directory','')
    if not isinstance(directory,str)or(directory and(not Path(directory).is_absolute()or not Path(directory).is_dir())):raise ValueError('Выберите существующую папку данных.')
    requirements = data.get('requirements', '')
    if not isinstance(requirements, str) or (requirements and (not Path(requirements).is_absolute() or not Path(requirements).is_file())):
        raise ValueError('Выберите существующий requirements.txt.')
    return env, dependencies, probes, interpreter, requirements

def inspect(data, command, check_dependencies=True):
    env, dependencies, probes, interpreter, requirements = configuration(data)
    cwd = Path(data['working_dir'])
    program = Path(data['program'])
    if not cwd.is_absolute() or not cwd.is_dir() or not program.is_absolute() or not program.is_file():
        raise ValueError('Рабочая папка или программа больше не существует.')
    if data['runtime'] not in ('python', 'shell', 'executable'):
        raise ValueError('Неизвестный тип запуска.')
    if data['runtime'] == 'executable' and not os.access(program, os.X_OK):
        raise ValueError('Файл программы не имеет разрешения на выполнение.')
    if data['runtime'] in ('python', 'shell') and not os.access(program, os.R_OK):
        raise ValueError('Файл скрипта недоступен для чтения.')
    if check_dependencies:
        if dependencies:
            result = subprocess.run(['/usr/bin/sudo', '-n', '/usr/local/libexec/artemlab-services', 'status'], capture_output=True, timeout=15)
            rows = plistlib.loads(result.stdout).get('services', []) if result.returncode == 0 else []
            by_label = {row.get('label'): row for row in rows}
            for label in dependencies:
                service = by_label.get(label, {})
                if service.get('pid', 0) <= 0:
                    raise ValueError('Не запущена зависимая служба: ' + label)
                port = service.get('local_port')
                if port:
                    try:
                        with socket.create_connection(('127.0.0.1', port), timeout=2):
                            pass
                    except OSError:
                        raise ValueError('Зависимая служба ещё не принимает соединения: ' + label) from None
        for connection in probes:
            host, port = connection.rsplit(':', 1)
            try:
                with socket.create_connection((host, int(port)), timeout=2):
                    pass
            except OSError:
                raise ValueError('Не отвечает соединение: ' + connection) from None
    if data['runtime'] == 'python':
        command = [interpreter, '-B', '-u', data['program'], *data.get('arguments', [])]
    return command, env

def prepare(data):
    _, _, _, interpreter, requirements = configuration(data)
    if data['runtime'] != 'python' or not requirements:
        raise ValueError('Укажите Python и файл requirements.txt.')
    venv = Path(data['working_dir']) / '.venv-artemlab'
    if venv.is_symlink():
        raise ValueError('Папка окружения не должна быть ссылкой.')
    subprocess.run([interpreter, '-m', 'venv', str(venv)], check=True, timeout=180)
    python = venv / 'bin/python'
    subprocess.run([str(python), '-m', 'pip', 'install', '-r', requirements], check=True, timeout=900,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return str(python)

def write_state(path, message, *, ready=False):
    import tempfile
    diagnostic = os.environ.get('ARTEMLAB_RUNTIME_STATE_DIRECTORY')
    target = (Path(diagnostic) if diagnostic else Path(path).parent)/'Runtime-state.plist'
    fd,pending=tempfile.mkstemp(prefix='.runtime-state-',dir=target.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            plistlib.dump(dict(message=message,updated=time.time(),ready=ready),stream)
        os.replace(pending,target)
    finally:
        if os.path.exists(pending):os.unlink(pending)

def main():
    if os.geteuid() == 0:
        raise ValueError('Программа службы запускается только от обычного пользователя.')
    action, path = sys.argv[1:3]
    owner = os.environ.get('ARTEMLAB_RUNTIME_OWNER_UID')
    data = private_plist(path, owner=int(owner) if owner else None)
    if action == 'prepare':
        print(prepare(data))
        return
    command = data['command']
    if action == 'check':
        inspect(data, command)
        print('Готово: файлы, окружение, службы и соединения проверены. Проверка порта не проверяет пароль базы данных.')
        return
    if action != 'run':
        raise ValueError('Неизвестное действие.')
    # Dependencies may come up later during boot. Bounded retry, then launchd backoff.
    deadline = time.monotonic() + 30
    while True:
        try:
            command, extra = inspect(data, command)
            break
        except ValueError as error:
            write_state(path,str(error))
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)
    os.chdir(data['working_dir'])
    log_directory = os.environ.get('ARTEMLAB_LOG_DIRECTORY')
    if log_directory:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from service_logs import redirect
        redirect(log_directory)
    env = dict(os.environ)
    env.update(extra)
    write_state(path,'Подготовка завершена; передаём управление программе службы.', ready=True)
    os.execve(command[0], command, env)

if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        message=str(error) if isinstance(error,ValueError) else 'Подготовка не выполнена: проверьте файлы, интерпретатор и совместимость зависимостей.'
        print(message,file=sys.stderr)
        sys.exit(78)
