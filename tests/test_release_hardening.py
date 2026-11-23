import importlib.util
from pathlib import Path
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'mac-services'
sys.path.insert(0, str(SOURCE))
import backup
import generic_backup

spec = importlib.util.spec_from_file_location('verified_install', SOURCE/'install-verified.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class RemovalSafety(unittest.TestCase):
    def test_offline_backup_blocks_purge_and_connected_disk_preserves_foreign_files(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            root = home/'Servers'
            tools = root/'Tools'
            tools.mkdir(parents=True)
            identity = '12345678-1234-4234-8234-123456789abc'
            key = 'custom-'+identity
            label = 'home.artemlab.user.'+identity
            base = root/'Custom'/identity
            base.mkdir(parents=True)
            project = home/'Project'
            project.mkdir()
            readme = project/'README.md'
            readme.write_text('unrelated')
            (base/'Runtime.plist').write_bytes(plistlib.dumps({'data_directory': str(project)}))
            history = tools/'Backup-destinations.plist'
            disk = home/'External'
            history.write_bytes(plistlib.dumps({key: [str(disk)]}))
            jobs = home/'Jobs'
            jobs.mkdir()
            registration = jobs/(label+'.plist')
            registration.touch()
            with patch.object(backup, 'ROOT', root), patch.object(backup, 'JOBS', jobs), \
                 patch.object(backup.os, 'geteuid', return_value=501), \
                 patch.object(backup, 'APPS', backup.BUILTINS.copy()):
                with self.assertRaisesRegex(ValueError, 'хранилище'):
                    backup.purge(label, preflight=True)
                self.assertTrue(registration.exists())
                self.assertTrue(history.exists())
                self.assertTrue(base.exists())
                disk.mkdir()
                for i, owner in enumerate((key, 'journal')):
                    snapshot = disk/f'20261123T110000-00000{i}Z'
                    snapshot.mkdir()
                    (snapshot/'COMPLETE.plist').write_bytes(
                        plistlib.dumps({'application': owner, 'verified': True}))
                unrelated = disk/'external.txt'
                unrelated.touch()
                backup.purge(label, preflight=True)
                registration.unlink()
                backup.purge(label)
                self.assertFalse(base.exists())
                self.assertEqual(readme.read_text(), 'unrelated')
                self.assertEqual(sorted(x.name for x in disk.iterdir()),
                                 ['20261123T110000-000001Z', 'external.txt'])


class BackupCredentials(unittest.TestCase):
    def test_snapshot_excludes_test_credentials_and_restore_preserves_live_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            live = base/'data'
            live.mkdir()
            backup_dir = base/'backup'
            backup_dir.mkdir()
            token = live/'api-token'
            token.write_text('test-only-token')
            (live/'notes').write_text('sample')
            (live/'tls.key').write_text('test-only-key')
            generic_backup.snapshot(live, backup_dir)
            self.assertEqual([p.name for p in (backup_dir/'Данные').iterdir()], ['notes'])
            token.write_text('new-test-only-token')
            (live/'notes').write_text('new')
            generic_backup.restore(backup_dir, live)
            self.assertEqual(token.read_text(), 'new-test-only-token')
            self.assertEqual((live/'notes').read_text(), 'sample')


@unittest.skipUnless(shutil.which('openssl'), 'OpenSSL required for signing test')
class SignedPayload(unittest.TestCase):
    def test_modified_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            private, public, archive, signature = (root/n for n in ('private', 'public', 'payload', 'signature'))
            archive.write_bytes(b'release test data')
            env = dict(os.environ)
            subprocess.run(['/usr/bin/openssl', 'genrsa', '-out', str(private), '2048'], env=env,
                           check=True, capture_output=True)
            subprocess.run(['/usr/bin/openssl', 'rsa', '-in', str(private), '-pubout', '-out', str(public)],
                           check=True, capture_output=True)
            subprocess.run(['/usr/bin/openssl', 'dgst', '-sha256', '-sign', str(private),
                            '-out', str(signature), str(archive)], check=True)
            installer.verify_payload(archive, signature, public)
            archive.write_bytes(b'modified test data')
            with self.assertRaisesRegex(ValueError, 'Подпись'):
                installer.verify_payload(archive, signature, public)

    def test_payload_paths_are_validated_before_extraction(self):
        for path in ('../outside', 'unexpected'):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                archive = root/'payload.tar.gz'
                with tarfile.open(archive, 'w:gz') as payload:
                    payload.addfile(tarfile.TarInfo(path))
                with self.assertRaisesRegex(ValueError, 'Недопустимый'):
                    installer.unpack(archive, root)
