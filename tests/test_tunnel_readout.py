"""Rates must not double-count ports, bridge gaps, or bridge worker sessions."""
import importlib.util
import plistlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('tunnel_readout', Path(__file__).parents[1] / 'mac-services/tunnel_readout.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
IDENTITY = '12345678-1234-1234-1234-123456789ABC'


class TunnelReadoutTests(unittest.TestCase):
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
            state = {'profiles': {IDENTITY: {'log': old + ' old event\n' + stamp + ' token=secret Bearer hidden'}}}
            (support / 'EngineState.plist').write_bytes(plistlib.dumps(state))
            result = module.readout(IDENTITY, 1, support, now)
            self.assertNotIn('old event', result['log'])
            self.assertNotIn('secret', result['log'])
            self.assertNotIn('hidden', result['log'])
            self.assertEqual(result['series'], [])

    def test_invalid_identity_or_period_rejected(self):
        with self.assertRaises(ValueError):
            module.readout('../bad', 1)
        with self.assertRaises(ValueError):
            module.readout(IDENTITY, 999)
