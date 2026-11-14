import fcntl
import importlib.util
from pathlib import Path
import socket
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "whatsapp_control_lifecycle_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
from whatsapp_control_lifecycle_test import cli


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = workspace / "plugin-data"
        self.directory = workspace / "worker"
        self.enterContext(patch.object(cli, "socket_dir", return_value=self.directory))
        self.show = self.enterContext(patch.object(cli, "show"))

    def test_cold_purge_uses_lock_and_reports_unconfirmed_unlink(self):
        self.root.mkdir()
        (self.root / "accounts.json").write_text('{"shop": {}}', encoding="utf-8")
        original_flock = fcntl.flock

        def acquire(lock, flags):
            self.assertTrue(self.root.exists())
            self.assertEqual(Path(lock.name), self.directory / "lock")
            return original_flock(lock, flags)

        with patch.object(cli.fcntl, "flock", side_effect=acquire) as lock:
            cli.cleanup(self.root, purge=True)
        lock.assert_called_once()
        self.assertFalse(self.root.exists())
        self.assertFalse(self.directory.exists())
        self.assertEqual(self.show.call_args.args[0]["accounts"], [
            {"account": "shop", "local_removed": True, "remote_unlinked": False},
        ])

    def test_worker_that_wins_cold_purge_race_keeps_its_data(self):
        self.root.mkdir()
        accounts = self.root / "accounts.json"
        accounts.write_text('{"shop": {}}', encoding="utf-8")
        original_flock = fcntl.flock

        def acquire(lock, flags):
            with (self.directory / "lock").open("a", encoding="utf-8") as worker:
                original_flock(worker, flags)
                return original_flock(lock, flags)

        with patch.object(cli.fcntl, "flock", side_effect=acquire), \
                patch.object(cli.time, "monotonic", side_effect=[0, 13]):
            with self.assertRaisesRegex(RuntimeError, "worker has not exited"):
                cli.cleanup(self.root, purge=True)
        self.assertTrue(accounts.is_file())
        self.assertTrue((self.directory / "lock").is_file())
        self.show.assert_not_called()

    def test_empty_profile_purge_leaves_no_artifacts(self):
        cli.cleanup(self.root, purge=True)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.directory.exists())
        self.assertEqual(self.show.call_args.args[0]["accounts"], [])

    def test_status_reports_retained_accounts_after_interrupted_worker(self):
        self.root.mkdir()
        (self.root / "accounts.json").write_text('{"shop": {}}', encoding="utf-8")
        (self.root / "setup.json").write_text('{"default_account": "shop"}', encoding="utf-8")
        self.directory.mkdir()
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(self.directory / "rpc"))
        constants = SimpleNamespace(get_hermes_home=lambda: self.root.parent)
        with patch.dict(sys.modules, {"hermes_constants": constants}), \
                patch.object(cli, "runtime_path", return_value=self.root), \
                patch("whatsapp_control_lifecycle_test.runtime.socket_dir", return_value=self.directory):
            cli.run(None, "", SimpleNamespace(action="status"))
        self.assertEqual(self.show.call_args.args[0], {
            "running": False, "default_account": "shop", "accounts": {"shop": {"status": "offline"}},
        })
