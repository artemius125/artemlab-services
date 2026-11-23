"""Durable transaction state for application and launchd updates."""
import errno
import os
from pathlib import Path
import plistlib
import shutil
import stat
import tempfile


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as error:
        if error.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(fd)


def atomic_write(path, data, mode=0o600):
    fd, pending = tempfile.mkstemp(prefix='.artemlab-write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            os.fchmod(fd, mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
        sync_directory(path.parent)
    finally:
        Path(pending).unlink(missing_ok=True)


def root_directory(path, *, private=True, owner=0):
    info = path.lstat()
    allowed = 0o077 if private else 0o022
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != owner or info.st_mode & allowed:
        raise ValueError('Unsafe update recovery directory')
    return path


class InstallJournal:
    def __init__(self, location, rollback_root, applications, *, owner=0):
        self.location = location
        self.rollback_root = rollback_root
        self.applications = applications
        self.owner = owner

    def read(self):
        fd = os.open(self.location, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != self.owner or info.st_mode & 0o077 or info.st_size > 8192:
                raise ValueError('Unsafe update recovery record')
            value = plistlib.load(stream)
        self.rollback(value)
        self.staging(value)
        return value

    def write(self, value):
        atomic_write(self.location, plistlib.dumps(value))

    def rollback(self, value):
        folder = self.rollback_root / value['rollback']
        if folder.parent != self.rollback_root or not folder.name.startswith('unified-'):
            raise ValueError('Invalid update recovery snapshot')
        return root_directory(folder, owner=self.owner)

    def staging(self, value):
        folder = self.applications / value['stage']
        if folder.parent != self.applications or not folder.name.startswith('.artemlab-update-'):
            raise ValueError('Invalid update staging path')
        return folder

    def activation(self, value, snapshot):
        folder = self.rollback_root / snapshot
        if folder.parent != self.rollback_root or not folder.name.startswith('system-tunnels-'):
            raise ValueError('Invalid launchd recovery snapshot')
        return root_directory(folder, owner=self.owner)

    def finish(self, value):
        stage = self.staging(value)
        if stage.exists() or stage.is_symlink():
            shutil.rmtree(root_directory(stage, private=False, owner=self.owner))
        self.location.unlink()
        sync_directory(self.location.parent)


def restore_application(app, rollback, had_app):
    previous = rollback/app.name
    if previous.exists():
        # Leave the original snapshot available if recovery itself is interrupted.
        staged = rollback/'restore-app'
        if staged.exists():
            shutil.rmtree(staged)
        shutil.copytree(previous, staged, symlinks=True)
        if app.exists():
            failed = rollback/'failed-app'
            if failed.exists():
                shutil.rmtree(failed)
            app.rename(failed)
        staged.rename(app)
        sync_directory(app.parent)
    elif not had_app and app.exists():
        shutil.rmtree(app)
        sync_directory(app.parent)
