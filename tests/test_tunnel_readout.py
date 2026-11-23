"""Rates must not double-count ports, bridge gaps, or bridge worker sessions."""
import importlib.util
import plistlib
import runpy
import sqlite3
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).parents[1] / "mac-services"))
spec = importlib.util.spec_from_file_location('tunnel_readout', Path(__file__).parents[1] / 'mac-services/tunnel_readout.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
IDENTITY = '12345678-1234-1234-1234-123456789ABC'


class TunnelReadoutTests(unittest.TestCase):
    def test_archived_wal_survives_upgrade_and_graph_reads_leave_no_sidecars(self):
        installer = Path(__file__).parents[1] / 'mac-services/configure-system-tunnels.py'
        migrate = runpy.run_path(str(installer))['ARCHIVE_HISTORY']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'History.sqlite3'
            command = [sys.executable, '-IB', '-c', migrate, str(path)]
            subprocess.run(command, check=True)
            self.assertFalse(path.exists())
            # Simulate a prior worker exiting with committed rows still in the WAL.
            writer = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA journal_mode=WAL')
db.execute('CREATE TABLE samples(profile,t,session,port,connections,bytes_in,bytes_out)')
db.execute('INSERT INTO samples VALUES(?,100,1,8787,3,400,800)', (sys.argv[2],))
db.commit()
os._exit(0)
"""
            subprocess.run([sys.executable, '-IB', '-c', writer, str(path), IDENTITY], check=True)
            self.assertGreater(Path(str(path)+'-wal').stat().st_size, 0)
            subprocess.run(command, check=True)
            modified = path.stat().st_mtime_ns
            subprocess.run(command, check=True)
            self.assertEqual(list(module.sqlite_rows(path, IDENTITY, None, 0, 1000)),
                             [(100, 1, 8787, 3, 400, 800)])
            self.assertEqual(path.stat().st_mtime_ns, modified)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_routes_sum_and_reset_or_gap_do_not_count(self):
        with tempfile.TemporaryDirectory() as temporary:
            support = Path(temporary)
            (support / 'Statistics').mkdir()
            with sqlite3.connect(support / 'Statistics/History.sqlite3') as db:
                db.execute('CREATE TABLE samples(profile TEXT,t REAL,session REAL,port INT,connections INT,bytes_in INT,bytes_out INT,active INT)')
                db.executemany('INSERT INTO samples VALUES(?,?,?,?,?,?,?,0)', [
                    (IDENTITY, 100, 1, 8787, 2, 100, 200),
                    (IDENTITY, 100, 1, 8788, 5, 200, 400),
                    (IDENTITY, 130, 1, 8787, 3, 400, 800),
                    (IDENTITY, 130, 1, 8788, 7, 800, 1600),
                    (IDENTITY, 160, 2, 8787, 9, 9999, 9999),
                    (IDENTITY, 1000, 1, 8788, 99, 9999, 9999),
                ])
            result = module.readout(IDENTITY, 1, support, now=1100)
            self.assertEqual(result['totals'], dict(connections=3, bytes_in=900, bytes_out=1800))
            self.assertEqual(len(result['series']), 1)
            self.assertEqual(result['series'][0]['in'], 30)
            self.assertEqual(result['series'][0]['out'], 60)
            own = module.readout(IDENTITY, 1, support, now=1100, port_filter=8787)
            self.assertEqual(own['totals'], dict(connections=1, bytes_in=300, bytes_out=600))
            self.assertEqual(own['series'][0]['in'], 10)

    def test_period_filters_events_and_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as temporary:
            support = Path(temporary)
            now = 1700000000
            from datetime import datetime
            stamp = datetime.fromtimestamp(now-10).strftime('%Y-%m-%d %H:%M:%S')
            old = datetime.fromtimestamp(now-4000).strftime('%Y-%m-%d %H:%M:%S')
            (support / 'Events').mkdir()
            (support / 'Events' / (IDENTITY+'.log')).write_text(old + ' old event\n' + stamp + ' current token=secret Bearer hidden')
            result = module.readout(IDENTITY, 1, support, now)
            self.assertNotIn('old event', result['log'])
            self.assertIn('current', result['log'])
            self.assertNotIn('secret', result['log'])
            self.assertNotIn('hidden', result['log'])
            self.assertEqual(result['series'], [])

    def test_invalid_identity_or_period_rejected(self):
        with self.assertRaises(ValueError):
            module.readout('../bad', 1)
        with self.assertRaises(ValueError):
            module.readout(IDENTITY, 999)
