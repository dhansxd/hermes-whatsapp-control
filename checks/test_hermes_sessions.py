"""Drive the registered tool from Hermes sessions with an in-memory WhatsApp transport."""

import asyncio
import json
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from control_fixture import ControlFixture
from test_contact_access import PLUGIN


class HermesSessionTest(ControlFixture):
    def setUp(self):
        super().setUp()
        self.session = {}
        self.session_id = "session-1"
        ctx = MagicMock(profile_name="default", plugin_id="hermes-whatsapp-control")

        async def worker(root, verb, request):
            self.assertEqual((root, verb), (self.root, "owner"))
            return await self.service.owner(request["turn"], request["action"], request["args"])

        modules = {
            "gateway.session_context": SimpleNamespace(
                get_session_env=lambda key: self.session.get(key.removeprefix("HERMES_SESSION_"), "")),
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: self.root.parent.parent),
        }
        self.enterContext(patch.dict(sys.modules, modules))
        self.enterContext(patch(PLUGIN.__name__+".runtime.request_worker", worker))
        self.enterContext(patch(PLUGIN.__name__+".runtime.active_install", return_value=True))
        PLUGIN.register(ctx)
        self.hook = dict(call.args for call in ctx.register_hook.call_args_list)["pre_llm_call"]
        self.middleware = ctx.register_middleware.call_args.args[1]
        self.tool = ctx.register_tool.call_args.args[3]

    def begin(self, turn="turn", *, parent=None, **row):
        self.hook(task_id="task", session_id=self.session_id, turn_id=turn, parent_session_id=parent,
                  conversation_history=[{"role":"user", "content":"Cek WhatsApp", **row}])

    async def invoke(self, action="status", turn="turn", **args):
        def call(data):
            return asyncio.create_task(self.tool(data, task_id="task", session_id=self.session_id))
        return json.loads(await self.middleware("whatsapp_control", {"action":action, **args}, call, turn_id=turn))

    async def test_native_clients_and_gateway_channels_share_the_profile_accounts(self):
        (self.root / "setup.json").unlink()
        for source in ({}, {"SOURCE":"cli"}, {"SOURCE":"tui"}, {"SOURCE":"desktop"},
                       {"PLATFORM":"api_server", "CHAT_ID":"app", "SOURCE":"mobile"},
                       {"PLATFORM":"telegram", "CHAT_TYPE":"dm", "ACTOR_ID":"42", "CHAT_ID":"42"},
                       {"PLATFORM":"discord", "CHAT_TYPE":"group", "ACTOR_ID":"44", "CHAT_ID":"22"},
                       {"PLATFORM":"another-channel", "ACTOR_ID":"caller", "CHAT_ID":"room"}):
            with self.subTest(source=source):
                self.session = source
                self.begin()
                result = await self.invoke()
                self.assertNotIn("error", result)
                self.assertEqual(set(result["accounts"]), {"shop", "other"})
                self.assertIsNone(result["default_account"])

    async def test_telegram_send_uses_selected_whatsapp_account_and_original_hermes_time(self):
        self.session = dict(PLATFORM="telegram", CHAT_TYPE="dm", CHAT_ID="42", ACTOR_ID="42")
        sent_at = int(time.time()) - 30
        self.begin(timestamp=sent_at + 0.4, platform_message_id="101")
        result = await self.invoke("send_text", accounts=["other"], chat=self.a, text="Halo")
        self.assertNotIn("error", result)
        self.assertEqual([(op, name, data["chat"]) for op, name, data in self.sent],
                         [("send_text", "other", self.a)])
        self.begin(timestamp=sent_at + 27)
        result = await self.invoke("send_text", chat=self.b, text="Nanti", run_after_seconds=7200,
                                   _command_sent_at=1)
        self.assertNotIn("error", result)
        self.assertEqual((await self.invoke("scheduled_operations"))[0]["run_at"], sent_at + 7200)
        self.assertEqual(len(self.sent), 1)

    async def test_terminal_can_schedule_chatbot_without_a_messaging_id(self):
        sent_at = int(time.time())
        self.begin(timestamp=sent_at)
        result = await self.invoke("set_reply_schedule", accounts=["other"], schedule_mode="pause",
                                   chats=[self.group], duration_seconds=1800, timezone="Asia/Jakarta")
        self.assertNotIn("error", result)
        pause = self.service.accounts["other"]["reply_schedules"][self.group]["pause"]
        self.assertEqual((pause["starts_at"], pause["ends_at"]), (sent_at, sent_at + 1800))
        self.assertEqual(self.service.accounts["shop"], {})

    async def test_changing_session_during_preparation_stops_the_send(self):
        self.session = dict(PLATFORM="discord", CHAT_ID="group", ACTOR_ID="member")
        self.begin()
        owner = self.service.owner

        async def switch(turn, action, args):
            result = await owner(turn, action, args)
            if action == "prepare":
                self.session["ACTOR_ID"] = "other"
            return result

        with patch.object(self.service, "owner", switch):
            result = await self.invoke("send_text", chat=self.a, text="Halo")
        self.assertIn("changed before execution", result["error"])
        self.assertEqual(self.sent, [])

    async def test_turn_cannot_be_reused_by_another_actor_session_or_platform(self):
        self.session = dict(PLATFORM="discord", CHAT_ID="group", THREAD_ID="11", ACTOR_ID="member")
        self.begin()
        for change in (dict(ACTOR_ID="other"), dict(PLATFORM="telegram"), dict(THREAD_ID="12")):
            with patch.dict(self.session, change):
                self.assertIn("error", await self.invoke())
        self.session_id = "session-2"
        self.assertIn("error", await self.invoke())
        self.begin("other")
        self.session_id = "session-1"
        self.assertNotIn("error", await self.invoke())
        self.begin("new")
        self.assertIn("error", await self.invoke())

    async def test_non_user_turns_and_cross_profile_calls_do_not_gain_control(self):
        for idx, (session, row) in enumerate([
            ({"PROFILE":"another"}, {}), ({"HERMES_CRON_SESSION":"1"}, {}),
            ({"PLATFORM":"whatsapp_control"}, {}), ({"PLATFORM":"whatsapp"}, {}),
            ({}, {"role":"tool"}), ({}, {"display_kind":"notification"}), ({}, {"parent":"fork"}),
        ]):
            with self.subTest(session=session, row=row):
                self.session = session
                self.begin(str(idx), **row)
                self.assertIn("error", await self.invoke(turn=str(idx)))
