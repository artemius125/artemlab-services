#!/opt/local/bin/python3.12 -I
"""Trusted local entry point for a signed ArtemLab update payload."""

import argparse
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile

TRUST = Path('/usr/local/etc/artemlab/Release-public.pem')
PYTHON = '/opt/local/bin/python3.12'
MAX_PAYLOAD = 96 * 1024 * 1024


def trust_key(path):
    for parent in path.parents:
        st = parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise ValueError('Папка доверия должна принадлежать администратору.')
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
        raise ValueError('Открытый ключ выпуска должен принадлежать администратору.')
    return path


def copy_input(source, target, maximum):
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as src:
        st = os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= maximum:
            raise ValueError('Недопустимый файл выпуска.')
        remaining = st.st_size
        with target.open('xb') as dst:
            while remaining:
                block = src.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError('Файл выпуска изменился.')
                dst.write(block)
                remaining -= len(block)
            if src.read(1):
                raise ValueError('Файл выпуска изменился.')


def verify_payload(archive, signature, public_key):
    result = subprocess.run(
        ['/usr/bin/openssl', 'dgst', '-sha256', '-verify', str(public_key),
         '-signature', str(signature), str(archive)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=20,
    )
    if result.returncode:
        raise ValueError('Подпись выпуска не совпадает с доверенным ключом ArtemLab.')


def unpack(archive, destination):
    with tarfile.open(archive, 'r:gz') as payload:
        paths = set()
        total = 0
        for member in payload.getmembers():
            path = Path(member.name)
            total += member.size
            if (path.is_absolute() or '..' in path.parts or path in paths or
                not path.parts or path.parts[0] not in ('build', 'mac-services') or
                not (member.isreg() or member.isdir() or member.issym()) or total > MAX_PAYLOAD):
                raise ValueError('Недопустимый элемент выпуска.')
            paths.add(path)
        payload.extractall(destination, filter='data')
        # The private staging root remains 0700. The verified bundle's
        # directories must be traversable when copied to /Applications.
        for member in payload.getmembers():
            if member.isdir():
                (destination/member.name).chmod(0o755)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('check', 'install'))
    parser.add_argument('image', type=Path)
    parser.add_argument('user', nargs='?')
    parser.add_argument('--keychain-interactive', action='store_true')
    args = parser.parse_args()
    install = args.operation == 'install'
    if install and (os.geteuid() != 0 or not args.user or not re.fullmatch(r'[A-Za-z0-9_-]+', args.user)):
        parser.error('Для установки нужны права администратора и локальный пользователь.')
    public_key = trust_key(TRUST)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix='artemlab-verified-', dir='/private/tmp') as tmp:
        root = Path(tmp)
        archive = root/'payload.tar.gz'
        signature = root/'payload.sha256.sig'
        copy_input(args.image/'payload.tar.gz', archive, MAX_PAYLOAD)
        copy_input(args.image/'payload.sha256.sig', signature, 16384)
        verify_payload(archive, signature, public_key)
        if install:
            unpack(archive, root)
            subprocess.run(
                [PYTHON, '-I', '-B', str(root/'mac-services/install-unified.py'),
                 '--source', str(root), '--build', str(root/'build'), '--user', args.user,
                 '--activate', *(['--keychain-interactive'] if args.keychain_interactive else [])],
                cwd='/private/tmp',
                env={'PATH': '/opt/local/bin:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': '/var/root'},
                check=True,
            )
        else:
            print('Подпись выпуска проверена.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
