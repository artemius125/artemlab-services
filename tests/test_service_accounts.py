from itertools import islice
import os
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / 'mac-services'
sys.path.insert(0, str(SOURCE))
import service_accounts

isolation = runpy.run_path(str(SOURCE / 'isolate-installed.py'))
module = isolation['move_ownership'].__globals__


class ServiceAccountIDs(unittest.TestCase):
    def test_allocation_checks_both_local_and_search_path_users_and_groups(self):
        users = SimpleNamespace(stdout='admin 501\nlocal-service 600\n')
        groups = SimpleNamespace(stdout='local-group 601\n')
        with patch.object(service_accounts, 'directory_call', Mock(side_effect=[users, groups])):
            with patch.object(module['pwd'], 'getpwuid', side_effect=lambda uid: self.lookup(uid, 602)):
                with patch.object(module['grp'], 'getgrgid', side_effect=lambda gid: self.lookup(gid, 603)):
                    self.assertEqual(list(islice(module['account_numbers'](), 2)), [604, 605])

    @staticmethod
    def lookup(number, occupied):
        if number != occupied:
            raise KeyError(number)
        return object()

    def test_registry_accepts_legacy_and_reallocated_but_checks_actual_numbers(self):
        for uid, valid in ((409, True), (500, False), (602, True)):
            with self.subTest(uid=uid):
                entry = dict(operator='artem', account='_altest', uid=uid, gid=uid)
                user = SimpleNamespace(pw_uid=uid, pw_gid=uid)
                with patch.object(service_accounts, 'registrations', return_value={'job': entry}):
                    with patch.object(service_accounts.pwd, 'getpwnam', return_value=user):
                        if valid:
                            self.assertIs(service_accounts.runtime_account('job', 'artem'), user)
                            user.pw_gid += 1
                        with self.assertRaises(ValueError):
                            service_accounts.runtime_account('job', 'artem')

    def test_owner_change_stays_inside_tree_and_does_not_follow_links(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            managed = directory / 'managed'
            managed.mkdir()
            unrelated = directory / 'unrelated'
            unrelated.mkdir()
            (unrelated / 'keep').touch()
            alias = managed / 'alias'
            alias.symlink_to(unrelated, target_is_directory=True)
            uid = managed.stat().st_uid
            original = unrelated.stat()
            with patch.object(os, 'lchown') as move:
                self.assertEqual(module['move_ownership']([managed], {uid: uid + 1000}), 2)
            self.assertEqual({args[0] for args, _ in move.call_args_list}, {managed, alias})
            after = unrelated.stat()
            self.assertEqual((after.st_uid, after.st_gid), (original.st_uid, original.st_gid))

    def test_preflight_refuses_existing_destination_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(os, 'lchown') as move:
                with self.assertRaises(ValueError):
                    module['move_ownership']([Path(temp).resolve()], {}, (os.getuid(),))
            move.assert_not_called()
