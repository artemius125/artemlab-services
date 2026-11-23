import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mac-services'))
import maintenance
from metrics_service import SamplingClock


class HistoryPolicyTests(unittest.TestCase):
    def test_policy_is_durable_and_switches_the_sampling_clock(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(maintenance.data, 'SUPPORT', Path(tmp)), \
                patch.dict('os.environ', {'ARTEMLAB_PERSIST_RESOURCE_HISTORY': '0'}), \
                patch.object(maintenance, 'PERSIST_HISTORY', False):
            clock = SamplingClock(maintenance)
            sampled = threading.Event()
            with patch.object(maintenance, 'read_state', side_effect=lambda sample: sampled.set()), \
                    patch.object(maintenance.data, 'live_snapshot', side_effect=lambda *a, **kw: {'enabled': clock.reload_policy()}):
                thread = threading.Thread(target=clock.run)
                thread.start()
                try:
                    self.assertFalse(sampled.wait(.05))
                    maintenance.save_history_policy('home.artemlab.resource-sampler', {'enabled': True})
                    self.assertTrue(sampled.wait(2))
                    self.assertTrue(maintenance.history_policy())
                    maintenance.save_history_policy('home.artemlab.resource-sampler', {'enabled': False})
                    self.assertFalse(maintenance.PERSIST_HISTORY)
                    policy = Path(tmp) / 'History-policy.plist'
                    inode = policy.stat().st_ino
                    maintenance.save_history_policy('home.artemlab.resource-sampler', {'enabled': False})
                    self.assertEqual(inode, policy.stat().st_ino)
                finally:
                    clock.close()
                    thread.join(2)
            self.assertFalse(thread.is_alive())

    def test_only_the_history_service_accepts_a_boolean(self):
        with self.assertRaises(ValueError):
            maintenance.save_history_policy('home.artemlab.voice-journal', {'enabled': True})
        with self.assertRaises(ValueError):
            maintenance.save_history_policy('home.artemlab.resource-sampler', {'enabled': 'false'})
