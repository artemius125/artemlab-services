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


class InterruptedUpdate(unittest.TestCase):
    def test_sigkill_leaves_recoverable_states(self):
        import install_state
        from types import SimpleNamespace

        spec = importlib.util.spec_from_file_location('unified_install', SOURCE/'install-unified.py')
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        child = """
import os, plistlib, signal, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from install_state import InstallJournal, atomic_write
root, phase = Path(sys.argv[2]), sys.argv[3]
apps, snapshots = root/'Applications', root/'Snapshots'
app, rollback = apps/'ArtemLab.app', snapshots/'unified-test'
stage = apps/'.artemlab-update-test'
journal = InstallJournal(root/'state.plist', snapshots, apps, owner=os.getuid())
state = {'user': 'synthetic', 'stage': stage.name, 'rollback': rollback.name, 'had_app': True}
journal.write(state)
target = root/'tool.py'
saved = rollback/str(target).lstrip('/')
saved.parent.mkdir(parents=True)
atomic_write(saved, target.read_bytes())
atomic_write(rollback/'Installed-files.plist', plistlib.dumps([
    {'path': str(target), 'mode': 0o600, 'existed': True, 'user_file': False}
]))
atomic_write(target, b'new tool')
if phase != 'file':
    app.rename(rollback/app.name)
if phase in ('swap', 'committed'):
    (stage/'ArtemLab.app').rename(app)
if phase == 'committed':
    journal.write(dict(state, committed=True))
os.kill(os.getpid(), signal.SIGKILL)
"""
        for phase in ('file', 'move', 'swap', 'committed'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                app = root/'Applications/ArtemLab.app'
                app.mkdir(parents=True)
                (app/'program').write_text('old program')
                rollback = root/'Snapshots/unified-test'
                rollback.mkdir(parents=True, mode=0o700)
                stage = app.parent/'.artemlab-update-test'
                new_app = stage/app.name
                stage.mkdir(mode=0o755)
                new_app.mkdir()
                (new_app/'program').write_text('new program')
                (root/'tool.py').write_text('old tool')

                proc = subprocess.run([sys.executable, '-c', child, str(SOURCE), str(root), phase])
                self.assertEqual(proc.returncode, -9)
                journal = install_state.InstallJournal(root/'state.plist', rollback.parent,
                                                       app.parent, owner=os.getuid())
                with patch.object(update, 'APPLICATION', app), \
                     patch.object(update.pwd, 'getpwnam', return_value=SimpleNamespace()):
                    self.assertTrue(update.recover(journal, SOURCE))
                    self.assertFalse(update.recover(journal, SOURCE))
                expected = 'new' if phase == 'committed' else 'old'
                self.assertEqual((app/'program').read_text(), expected+' program')
                self.assertEqual((root/'tool.py').read_text(), expected+' tool')
                self.assertFalse(stage.exists())
                self.assertFalse(journal.location.exists())


class LegacySnapshotRemediation(unittest.TestCase):
    def test_portable_redaction_preserves_verified_user_data(self):
        import backup_remediation as remediation
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            snapshot = root/'Готовая копия'
            app = snapshot/'Хранилище репозиториев'
            target = app/'Данные и настройки'
            target.mkdir(parents=True)
            (target/'github-token').write_text('synthetic credential')
            (target/'report.txt').write_text('user archive')
            exporter = remediation.exporter_module()
            import json

            for base in (app, snapshot):
                (base/'Состав копии.json').write_text(json.dumps({'format': 1, 'files': exporter.manifest(base)}))
            self.assertEqual(remediation.portable_snapshots(root, False)['credential_files'], 1)
            self.assertTrue((target/'github-token').is_file())
            self.assertEqual(remediation.portable_snapshots(root, True)['credential_files'], 1)
            self.assertFalse((target/'github-token').exists())
            self.assertEqual((target/'report.txt').read_text(), 'user archive')
            self.assertTrue(exporter.verify(snapshot)['verified'])
            self.assertEqual(remediation.portable_snapshots(root, False)['credential_files'], 0)


class BoundedServiceLogs(unittest.TestCase):
    def test_rotation_keeps_only_two_private_generations(self):
        import service_logs
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'stdout.log'
            for entry in ('first', 'second', 'third', 'fourth'):
                service_logs.append(path, entry+'\n', max_bytes=8)
            self.assertEqual(path.read_text(), 'fourth\n')
            self.assertEqual(path.with_suffix('.log.1').read_text(), 'third\n')
            self.assertEqual(path.with_suffix('.log.2').read_text(), 'second\n')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_redacts_before_the_bytes_reach_disk(self):
        import service_logs
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'stdout.log'
            stream = service_logs.LogStream(path)
            for chunk in (b'Authorization: Basic example-test', b'-credential\n',
                          b'password="another test credential"\nnormal message\n'):
                stream.receive(chunk)
            output = path.read_text()
            self.assertNotIn('example-test-credential', output)
            self.assertNotIn('another test credential', output)
            self.assertIn('normal message', output)

    def test_builtin_wrapper_keeps_original_arguments_and_log_history(self):
        import service_logs
        original = {
            'ProgramArguments': ['/bin/bash', '/home/test/app.sh', '--name', 'Demo Value'],
            'StandardErrorPath': '/home/test/old-stderr.log',
            'StandardOutPath': '/dev/null',
            'EnvironmentVariables': {'TZ': 'UTC'},
        }
        updated = service_logs.wrapped_job(original, Path('/home/test/logs'), Path('/home/test/tools'))
        self.assertEqual(updated['ProgramArguments'][-4:], original['ProgramArguments'])
        self.assertEqual(updated['EnvironmentVariables']['TZ'], 'UTC')
        self.assertEqual(updated['EnvironmentVariables']['ARTEMLAB_PREVIOUS_STDERR'], '/home/test/old-stderr.log')
        self.assertEqual(updated['StandardErrorPath'], '/dev/null')
        self.assertEqual(service_logs.wrapped_job(updated, Path('/elsewhere'), Path('/elsewhere')), updated)


class ManagedServiceAccounts(unittest.TestCase):
    def test_only_registered_account_can_own_managed_job(self):
        import service_accounts as accounts
        from types import SimpleNamespace
        label = 'home.artemlab.voice-journal'
        row = {'account':'_aljournal', 'operator':'synthetic', 'uid':403, 'gid':403}
        role = SimpleNamespace(pw_name='_aljournal', pw_uid=403, pw_gid=403)
        with patch.object(accounts, 'registrations', return_value={label:row}), \
             patch.object(accounts.pwd, 'getpwnam', return_value=role):
            self.assertTrue(accounts.owned_job(label, {'UserName':'_aljournal'}, 'synthetic'))
            self.assertFalse(accounts.owned_job(label, {'UserName':'synthetic'}, 'synthetic'))
            with self.assertRaises(ValueError):
                accounts.owned_job(label, {'UserName':'_aljournal'}, 'another-user')
        with patch.object(accounts, 'registrations', return_value={}):
            self.assertTrue(accounts.owned_job(label, {'UserName':'synthetic'}, 'synthetic'))
            self.assertFalse(accounts.owned_job(label, {'UserName':'_aljournal'}, 'synthetic'))
