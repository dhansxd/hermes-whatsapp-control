import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "whatsapp_control_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
from whatsapp_control_test.service import Service


class OwnerTest(unittest.TestCase):
    owner = "15550100100"
    sender = owner + "@s.whatsapp.net"

    def check(self, changes=None, *, fixed_chat=None):
        values = {
            "PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": self.sender,
            "USER_ID": self.sender, "ACTOR_ID": self.sender,
            "PROFILE": "default", "MESSAGE_ID": "test-message",
        }
        values.update(changes or {})
        return PLUGIN.owner_turn({"owner": self.owner, "owner_chat": fixed_chat},
                                 lambda key: values.get(key.removeprefix("HERMES_SESSION_"), ""),
                                 "default")

    def test_live_owner_dm_and_lid_route(self):
        self.assertEqual(self.check(), "test-message")
        lid = "20404100@lid"
        self.assertEqual(self.check({"CHAT_ID": lid, "PROFILE": ""}, fixed_chat=lid), "test-message")
        self.assertEqual(self.check({"CHAT_ID": lid}, fixed_chat=self.sender), "")

    def test_missing_untrusted_or_wrong_origin(self):
        for changes in (
            {"ACTOR_ID": ""}, {"ACTOR_ID": "15550100199@s.whatsapp.net"},
            {"PLATFORM": "api_server"}, {"CHAT_TYPE": "group"},
            {"MESSAGE_ID": ""}, {"PROFILE": "other"},
            {"CHAT_ID": "15550100199@s.whatsapp.net"}, {"CHAT_ID": ""},
            {"USER_ID": "15550100199@s.whatsapp.net"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.check(changes), "")
        with patch.dict(os.environ, {"HERMES_SESSION_ACTOR_ID": self.sender}):
            self.assertEqual(self.check(), "")


class ServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_multi_account_send_retry_and_unlink(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            calls = []

            async def call(op, account, args=None):
                calls.append((op, account, args))
                if op == "contacts":
                    return [{"id": "15550100101@s.whatsapp.net"}, {"id": "15550100102@s.whatsapp.net"}]
                if op == "logout":
                    return {"unlink_requested": True, "remote_unlink_confirmed": False}
                return {"message_id": f"message-{len(calls)}"}

            service.bridge.call = call
            service.accounts = {"first": {}, "second": {}}
            service.ready = {name: {"status": "connected"} for name in service.accounts}
            args = {"accounts": ["*"], "chats": ["*"], "text": "Synthetic message", "idempotency_key": "run-1"}
            first = await service.owner("turn-1", "send_text", args)
            self.assertEqual(list(first), ["first", "second"])
            self.assertEqual(len([op for op, _, _ in calls if op == "send_text"]), 4)
            self.assertEqual(await service.owner("turn-1", "send_text", args), first)
            self.assertEqual(len([op for op, _, _ in calls if op == "send_text"]), 4)
            result = await service.unlink("first")
            self.assertTrue(result["unlink_requested"])
            self.assertFalse(result["remote_unlinked"])
            self.assertEqual(list(service.accounts), ["second"])
            self.assertEqual(service.db.execute("SELECT DISTINCT account FROM operations").fetchall(), [("second",)])
