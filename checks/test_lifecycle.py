import argparse
import asyncio
from contextlib import suppress
import fcntl
import importlib.util
from pathlib import Path
import shutil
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
from whatsapp_control_lifecycle_test import cli, runtime, service
from whatsapp_control_lifecycle_test.settings import read_json, write_json


class FakeBridge:
    def __init__(self, root, on_event):
        self.on_event = on_event

    async def start(self):
        self.reader = asyncio.create_task(asyncio.Event().wait())

    async def call(self, action, account, args=None):
        if action == "ping":
            return {}
        if action in {"connect", "pair"}:
            if action == "pair":
                self.on_event({"event": "qr", "account": account, "terminal": "Synthetic QR"})
            connection = {"identity": {"id": "15550100123@s.whatsapp.net"}, "status": "connected"}
            self.on_event({"event": "connection", "account": account, **connection})
            return connection
        raise AssertionError(action)

    async def close(self):
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)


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
        stock = self.root.parent / "platforms" / "whatsapp" / "session" / "creds.json"
        stock.parent.mkdir(parents=True)
        stock.write_bytes(b"synthetic stock session")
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
        self.assertEqual(stock.read_bytes(), b"synthetic stock session")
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

    def test_shared_plugin_data_parent_cannot_change_another_profiles_setup_or_purge_its_files(self):
        first = self.root.parent / "first"
        second = self.root.parent / "second"
        root = runtime.runtime_path(first)
        root.mkdir(parents=True)
        second.mkdir()
        alias = runtime.runtime_path(second)
        alias.parent.symlink_to(root.parent, target_is_directory=True)
        original = {"owner": "15550100111"}
        parser = argparse.ArgumentParser()
        cli.add_arguments(parser)
        constants = SimpleNamespace(get_hermes_home=lambda: second)
        for args in (["setup", "--owner", "15550100222"], ["cleanup", "--purge"]):
            with self.subTest(args=args):
                write_json(root / "setup.json", original)
                with patch.dict(sys.modules, {"hermes_constants": constants}), \
                        patch.object(cli, "prepare"), patch("sys.stderr"), self.assertRaises(SystemExit):
                    cli.run(None, "", parser.parse_args(args))
                self.assertEqual(read_json(root / "setup.json"), original)

    def test_profile_alias_keeps_the_same_worker_address(self):
        first = self.root.parent / "first"
        second = self.root.parent / "alias"
        real = runtime.runtime_path(first)
        real.mkdir(parents=True)
        write_json(real / "setup.json", {})
        second.symlink_to(first, target_is_directory=True)
        self.assertEqual(runtime.socket_dir(real), runtime.socket_dir(runtime.runtime_path(second)))
        self.assertTrue(cli.control_configured(runtime.runtime_path(second)))

    def test_status_reports_retained_accounts_after_interrupted_worker(self):
        self.root.mkdir()
        (self.root / "accounts.json").write_text('{"shop": {}}', encoding="utf-8")
        (self.root / "setup.json").write_text('{}', encoding="utf-8")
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

    def test_live_status_reports_the_connection_code_and_clears_it_after_recovery(self):
        self.root.mkdir()
        write_json(self.root / "accounts.json", {"shop": {}})
        worker = service.Service(self.root, None, lambda: True)
        self.addCleanup(worker.ledger.close)
        self.addCleanup(worker.bot.close)
        event = {"event": "connection", "account": "shop"}
        worker.on_event({**event, "status": "reconnecting", "code": 500})
        account = asyncio.run(worker.status())["accounts"]["shop"]
        self.assertEqual((account["status"], account.get("code")), ("reconnecting", 500))
        worker.on_event({**event, "status": "connected", "code": None})
        self.assertNotIn("code", asyncio.run(worker.status())["accounts"]["shop"])

    def test_setup_can_pair_in_one_terminal_without_a_running_gateway(self):
        self.run_pairing(["setup", "--owner", "15550100111", "--account", "shop"])
        self.assertEqual(read_json(self.root / "setup.json")["owner"], "15550100111")

    def test_setup_can_pair_without_a_gateway_or_an_owner_phone(self):
        self.run_pairing(["setup", "--account", "shop"])
        self.assertNotIn("owner", read_json(self.root / "setup.json"))

    def test_setup_keeps_explicit_owner_when_only_pairing_a_new_account(self):
        self.root.mkdir()
        owner = {"owner": "15550100111", "owner_chat": "777001@lid", "default_account": "old"}
        write_json(self.root / "setup.json", owner)
        self.run_pairing(["setup", "--account", "shop"])
        self.assertEqual(read_json(self.root / "setup.json"), owner)

    def test_direct_pair_on_a_fresh_profile_can_reconnect_without_owner_setup(self):
        self.run_pairing(["pair", "shop"])
        self.assertFalse((self.root / "setup.json").exists())

        async def reconnect():
            _, shutdown = await service.start_worker(self.root, None, lambda: True)
            try:
                result = await runtime.request_worker(self.root, "status")
                self.assertEqual(result["accounts"]["shop"]["status"], "connected")
            finally:
                await shutdown()

        with patch.object(runtime, "socket_dir", return_value=self.directory), \
                patch.object(service, "socket_dir", return_value=self.directory), \
                patch.object(service, "Bridge", FakeBridge):
            asyncio.run(reconnect())

    def run_pairing(self, options):
        parser = argparse.ArgumentParser()
        cli.add_arguments(parser)
        args = parser.parse_args(options)
        constants = SimpleNamespace(get_hermes_home=lambda: self.root.parent)
        with patch.dict(sys.modules, {"hermes_constants": constants}), \
                patch.object(cli, "runtime_path", return_value=self.root), \
                patch.object(runtime, "socket_dir", return_value=self.directory), \
                patch.object(service, "socket_dir", return_value=self.directory), \
                patch.object(service, "Bridge", FakeBridge), \
                patch.object(cli, "active_install", return_value=True), \
                patch.object(cli, "prepare"), patch("sys.stdout.isatty", return_value=True), \
                patch("builtins.print") as output:
            cli.run(SimpleNamespace(llm=None, plugin_id="hermes-whatsapp-control"), str(ROOT / "__init__.py"), args)

        output.assert_any_call("Synthetic QR", flush=True)
        self.assertIn("shop", read_json(self.root / "accounts.json"))
        self.assertFalse((self.directory / "rpc").exists())


class GatewayLifecycleTest(unittest.IsolatedAsyncioTestCase):
    async def test_background_failure_logs_only_class_and_http_status(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        worker = service.Service(home, None, lambda: True)
        self.addCleanup(worker.ledger.close)
        self.addCleanup(worker.bot.close)

        class ModelRequestError(RuntimeError):
            status_code = 429

        async def fail():
            raise ModelRequestError("private prompt, response and token")

        failed = asyncio.create_task(fail())
        cancelled = asyncio.create_task(asyncio.Event().wait())
        cancelled.cancel()
        await asyncio.gather(failed, cancelled, return_exceptions=True)

        with self.assertLogs(service.logger, level="WARNING") as logs:
            worker.job_done(failed)
            worker.job_done(cancelled)

        self.assertEqual(len(logs.output), 1)
        self.assertIn("ModelRequestError", logs.output[0])
        self.assertIn("429", logs.output[0])
        self.assertNotIn("private prompt, response and token", logs.output[0])

    async def test_purge_via_another_profiles_symlink_leaves_the_worker_running(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = runtime.runtime_path(home / "first")
        root.mkdir(parents=True)
        write_json(root / "setup.json", {"owner": "15550100111"})
        alias = runtime.runtime_path(home / "second")
        alias.parent.mkdir(parents=True)
        alias.symlink_to(root, target_is_directory=True)
        aliased_parent = runtime.runtime_path(home / "third")
        aliased_parent.parent.parent.mkdir()
        aliased_parent.parent.symlink_to(root.parent, target_is_directory=True)
        with patch.object(service, "Bridge", FakeBridge):
            _, shutdown = await service.start_worker(root, None, lambda: True)
            self.addCleanup(shutil.rmtree, runtime.socket_dir(root), True)
            try:
                for location in (alias, aliased_parent):
                    with self.subTest(location=location), self.assertRaises(ValueError):
                        await asyncio.to_thread(cli.cleanup, location, True)
                    self.assertTrue((await runtime.request_worker(root, "status"))["running"])
            finally:
                await shutdown()

    async def test_gateway_owns_worker_lifetime_and_preserves_pairing(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = runtime.runtime_path(home)
        root.mkdir(parents=True)
        write_json(root / "setup.json", {"owner": "15550100111"})
        write_json(root / "accounts.json", {"shop": {"instructions": "Synthetic policy"}})
        directory = home / "worker"
        platforms = {}
        enabled_plugins = ["hermes-whatsapp-control"]
        recovery_requests = asyncio.Queue()
        ctx = SimpleNamespace(
            plugin_id="hermes-whatsapp-control", llm=None,
            register_hook=lambda *args: None, register_middleware=lambda *args: None,
            register_tool=lambda *args, **kwargs: None, register_cli_command=lambda *args: None,
            register_platform=lambda **kwargs: platforms.update(kwargs),
            register_skill=lambda *args, **kwargs: None,
            register_auxiliary_task=lambda *args, **kwargs: None,
        )

        class Base:
            def __init__(self, config, platform):
                self.platform = platform

            def _mark_connected(self):
                self.connected = True

            def _mark_disconnected(self):
                self.connected = False

            def _set_fatal_error(self, code, message, *, retryable):
                self.connected = False
                self.fatal_error = (code, retryable)

            async def _notify_fatal_error(self):
                await self.disconnect()
                recovery_requests.put_nowait(self.fatal_error)

        modules = {
            "gateway.config": SimpleNamespace(Platform=str),
            "gateway.platforms.base": SimpleNamespace(BasePlatformAdapter=Base, SendResult=SimpleNamespace),
            "gateway.session_context": SimpleNamespace(get_session_env=lambda key: None),
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: home),
            "hermes_cli.config": SimpleNamespace(load_config_readonly=lambda: {
                "plugins": {"enabled": enabled_plugins},
            }),
        }
        loop = asyncio.get_running_loop()
        with patch.dict(sys.modules, modules), patch.object(runtime, "socket_dir", return_value=directory), \
                patch.object(service, "socket_dir", return_value=directory), \
                patch.object(service, "Bridge", FakeBridge), \
                patch.object(loop, "add_signal_handler") as add_signal, \
                patch.object(loop, "remove_signal_handler") as remove_signal:
            PLUGIN.register(ctx)
            self.assertEqual(platforms.get("name"), "whatsapp_control")
            adapter = platforms["adapter_factory"](None)
            self.addAsyncCleanup(adapter.disconnect)
            self.assertTrue(await adapter.connect())
            self.assertTrue(await adapter.connect())
            status = await runtime.request_worker(root, "status")
            self.assertTrue(status["running"])
            shutting_down = asyncio.Event()
            finish_shutdown = asyncio.Event()
            bridge_closed = asyncio.Event()

            async def close_bridge(bridge):
                shutting_down.set()
                await finish_shutdown.wait()
                await FakeBridge.close(bridge)
                bridge_closed.set()

            with patch.object(service, "Bridge", type("SlowBridge", (FakeBridge,), {"close": close_bridge})):
                await adapter.disconnect()
                self.assertTrue(await adapter.connect())
                await runtime.request_worker(root, "stop")
                await asyncio.wait_for(shutting_down.wait(), timeout=1)
                closing = asyncio.create_task(adapter.disconnect())
                await asyncio.sleep(0)
                try:
                    self.assertFalse(closing.done())
                    finish_shutdown.set()
                    await asyncio.wait_for(closing, timeout=1)
                finally:
                    finish_shutdown.set()
                    with suppress(asyncio.CancelledError):
                        await closing
            self.assertTrue(bridge_closed.is_set())
            self.assertFalse((directory / "rpc").exists())
            self.assertTrue(await adapter.connect())
            self.assertTrue((await runtime.request_worker(root, "status"))["running"])
            reader, writer = await asyncio.open_unix_connection(directory / "rpc")
            try:
                await asyncio.wait_for(adapter.disconnect(), timeout=1)
                self.assertEqual(await reader.read(), b"")
            finally:
                writer.close()
                await writer.wait_closed()
            self.assertTrue(recovery_requests.empty())

            bridge_eof = asyncio.Event()

            class EndingBridge(FakeBridge):
                async def start(self):
                    self.reader = asyncio.create_task(bridge_eof.wait())

            with patch.object(service, "Bridge", EndingBridge):
                self.assertTrue(await adapter.connect())
                self.assertTrue((await runtime.request_worker(root, "status"))["running"])
                bridge_eof.set()
                request = await asyncio.wait_for(recovery_requests.get(), timeout=1)
                self.assertEqual(request, ("whatsapp_control_transport_stopped", True))
            self.assertFalse((directory / "rpc").exists())

            replacement = platforms["adapter_factory"](None)
            self.addAsyncCleanup(replacement.disconnect)
            self.assertTrue(await replacement.connect())
            self.assertTrue((await runtime.request_worker(root, "status"))["running"])
            enabled_plugins.clear()
            await asyncio.wait_for(replacement.worker, timeout=1)
            self.assertFalse(replacement.connected)
            self.assertTrue(recovery_requests.empty())
            add_signal.assert_not_called()
            remove_signal.assert_not_called()

        self.assertEqual(read_json(root / "accounts.json")["shop"]["instructions"], "Synthetic policy")
