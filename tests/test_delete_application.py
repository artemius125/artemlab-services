import io
import json
import plistlib
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mac-services'))
import backup


class DeleteApplication(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / 'Servers'
        self.tools = self.root / 'Tools'
        self.tools.mkdir(parents=True)
        self.jobs = self.home / 'LaunchDaemons'
        self.jobs.mkdir()
        self.base = self.root / 'Task Tracker'
        (self.base / 'Data').mkdir(parents=True)
        (self.base / 'Data/spisok.sqlite3').write_bytes(b'tasks')
        self.label = backup.LABELS['tasks']
        for module, name, value in (
            (backup, 'ROOT', self.root), (backup, 'JOBS', self.jobs),
            (backup, 'APPS', backup.BUILTINS.copy()), (backup.os, 'geteuid', lambda: 501),
        ):
            active = patch.object(module, name, value)
            active.start()
            self.addCleanup(active.stop)

    def test_removes_only_selected_application_and_its_copies(self):
        external = self.home / 'Snapshots'
        owned = external / '20261101T010000-000000Z'
        neighbor = external / '20261101T010001-000000Z'
        for folder, key in ((owned, 'tasks'), (neighbor, 'journal')):
            folder.mkdir(parents=True)
            (folder / 'COMPLETE.plist').write_bytes(
                plistlib.dumps({'application': key, 'verified': True}))
        backup.atomic_plist(self.tools / 'Backup-destinations.plist',
                            {'tasks': [str(external)], 'journal': [str(external)]})
        portable = self.home / 'Серверы для переноса/Готовая копия'
        (portable / 'Список дел').mkdir(parents=True)
        marker = portable / 'Состав копии.json'
        marker.write_text(json.dumps({'format': 1, 'files': {
            'Список дел/данные': {}, 'Бортовой журнал/данные': {},
        }}))
        migration = self.root / '.Migration'
        migration.mkdir()
        archive = migration / 'final-data.tgz'
        with tarfile.open(archive, 'w:gz') as stream:
            for key in ('tasks', 'journal'):
                member = tarfile.TarInfo(f'final/{key}/database')
                member.size = 1
                stream.addfile(member, io.BytesIO(b'x'))
        (self.root / 'Task Tracker.webloc').touch()

        backup.purge(self.label)
        backup.purge(self.label)

        self.assertFalse(self.base.exists())
        self.assertFalse((self.root / 'Task Tracker.webloc').exists())
        self.assertFalse(owned.exists())
        self.assertTrue(neighbor.exists())
        self.assertFalse((portable / 'Список дел').exists())
        self.assertEqual(list(json.loads(marker.read_text())['files']), ['Бортовой журнал/данные'])
        with tarfile.open(archive) as stream:
            self.assertEqual(stream.getnames(), ['final/journal/database'])

    def test_refuses_registered_service_or_redirected_application(self):
        job = self.jobs / (self.label + '.plist')
        job.touch()
        with self.assertRaises(ValueError):
            backup.purge(self.label)
        job.unlink()
        other = self.root / 'Elsewhere'
        self.base.rename(other)
        self.base.symlink_to(other)
        with self.assertRaises(ValueError):
            backup.purge(self.label)
        self.assertTrue((other / 'Data/spisok.sqlite3').is_file())
