"""Drive the registered tool from Hermes sessions with an in-memory WhatsApp transport."""

import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from control_fixture import ControlFixture
from test_contact_access import PLUGIN, write_json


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


class NativeRoutingTest(ControlFixture):
    shop = "15550100109@s.whatsapp.net"
    other = "15550100108@s.whatsapp.net"

    def setUp(self):
        super().setUp()
        self.home = self.root.parent.parent
        self.native = self.home / "platforms" / "whatsapp" / "session"
        self.native.mkdir(parents=True)
        write_json(self.native / "creds.json", {"me": {"id":"15550100109:2@s.whatsapp.net", "lid":"991@lid"}})
        self.enterContext(patch.dict(os.environ, {
            "HERMES_HOME":str(self.home), "WHATSAPP_MODE":"bot", "WHATSAPP_ENABLED":"true", "WHATSAPP_DM_POLICY":"allowlist",
            "WHATSAPP_ALLOWED_USERS":f"{self.owner},+15550100101", "WHATSAPP_GROUP_POLICY":"disabled",
        }, clear=True))
        self.service.accounts["shop"].update(_identity={"id":self.shop}, dm_mode="all", group_mode="all")
        self.service.accounts["other"].update(_identity={"id":self.other}, dm_mode="all")
        self.service.save_accounts()

    async def test_only_matched_account_defers_all_hermes_dms_before_inbox_model_and_sales(self):
        await self.call("set_inbox", inbox_scope="dm")
        await self.call("set_sales", sales_scope="dm", product_ids=["*"])
        refresh = self.service.customers.refresh = AsyncMock()
        for index, chat in enumerate((self.owner + "@s.whatsapp.net", self.a, self.lid)):
            await self.receive(str(index), "Beli dua", chat)
        self.assertEqual((self.model.await_count, refresh.await_count, self.sent), (0, 0, []))
        self.assertEqual(await self.call("search_inbox"), [])
        await self.receive("guest", "Halo", self.b)
        await self.receive("other", "Halo", self.a, account="other")
        await self.receive("group", "Halo", self.group, mentions=[self.shop])
        self.assertEqual([(acc, data["chat"]) for _,acc,data in self.sent],
                         [("shop",self.b), ("other",self.a), ("shop",self.group)])

    async def test_change_during_answer_revoke_restart_and_no_replay(self):
        async def grant(**kwargs):
            os.environ["WHATSAPP_ALLOWED_USERS"] = self.b
            return self.model.return_value
        self.model.side_effect = grant
        await self.receive("waiting", "Halo", self.b)
        self.assertEqual(len(self.sent), 0)
        self.model.side_effect = None
        self.start()
        await self.receive("reserved", "Private", self.b)
        os.environ.pop("WHATSAPP_ALLOWED_USERS")
        await self.receive("reserved", "Replay", self.b)
        await self.receive("fresh", "Terima kasih", self.b)
        self.assertEqual((len(self.sent),self.model.await_count), (1,2))
        self.assertNotIn("Private", str(self.model.await_args_list))

    async def test_gateway_disabled_or_different_profile_has_no_claim(self):
        os.environ["WHATSAPP_ENABLED"] = "false"
        await self.receive("disabled", "Halo")
        os.environ["WHATSAPP_ENABLED"] = "true"
        os.environ["HERMES_HOME"] = str(self.home/"foreign")
        await self.receive("foreign", "Halo")
        self.assertEqual(len(self.sent), 2)

    async def test_native_pairing_grant_is_dynamic_without_authorizing_every_dm(self):
        os.environ.update(WHATSAPP_DM_POLICY="pairing", WHATSAPP_ALLOWED_USERS="")
        approved = self.home / "platforms" / "pairing" / "whatsapp-approved.json"
        approved.parent.mkdir()
        write_json(approved, {"15550100101":{}})
        await self.receive("approved", "Hello")
        await self.receive("other", "Hi", self.b)
        write_json(approved, {})
        await self.receive("revoked", "Hi")
        self.assertEqual([data["chat"] for _,_,data in self.sent], [self.b, self.a])
        self.assertIn("pair", (await self.service.status())["accounts"]["shop"]["hermes_warning"])

    async def test_authoritative_empty_config_group_admission_and_sender_grant(self):
        os.environ.pop("WHATSAPP_GROUP_POLICY")
        config = self.home / "gateway.json"
        write_json(config, {"platforms":{"whatsapp":{"enabled":True,"extra":{
            "allow_from":[], "group_policy":"allowlist", "group_allow_from":[self.group]}}}})
        await self.receive("empty-dm-list", "Hi")
        for sender in (self.a,self.b):
            await self.receive(sender,"Hi",self.group,mentions=[self.shop],sender=sender)
        await self.receive("other-group","Hi","103@g.us",mentions=[self.shop])
        self.assertEqual([data["chat"] for _,_,data in self.sent], [self.a,self.group,"103@g.us"])

    async def test_profile_mapping_available_before_first_lid_and_open_opt_in(self):
        write_json(self.native / "lid-mapping-4321_reverse.json", "15550100101")
        await self.receive("native-alias", "Halo", "4321@lid")
        await self.receive("unknown-lid", "Hi", "4322@lid")
        os.environ.update(WHATSAPP_DM_POLICY="open", WHATSAPP_ALLOW_ALL_USERS="true", WHATSAPP_ALLOWED_USERS="*")
        await self.receive("open", "Hi", self.b)
        self.assertEqual([data["chat"] for _,_,data in self.sent], ["4322@lid"])
        self.assertIn("hermes_warning", (await self.service.status())["accounts"]["shop"])

    async def test_live_adapter_changes_are_visible_before_file_refresh(self):
        os.environ.pop("WHATSAPP_ALLOWED_USERS")
        extra = {"dm_policy":"allowlist", "allow_from":[self.a]}
        self.service.native.adapter_config = lambda: SimpleNamespace(enabled=True, extra=extra)
        await self.receive("first", "Hermes")
        extra["allow_from"] = [self.b]
        await self.receive("second", "Revoked")
        await self.receive("third", "New grant", self.b)
        self.assertEqual([data["chat"] for _,_,data in self.sent], [self.a])

    async def test_current_phone_beats_stale_native_lid_mapping(self):
        write_json(self.native / "lid-mapping-4021_reverse.json", "15550100101")
        await self.receive("first", "Hermes", self.lid, sender_alt=self.a)
        await self.receive("moved", "Buyer", self.lid, sender_alt=self.b)
        self.assertEqual([data["chat"] for _,_,data in self.sent], [self.lid])
        self.assertNotIn("Hermes", str(self.model.await_args.kwargs["input"]))

    async def test_profile_mapping_also_resolves_control_exclusions(self):
        write_json(self.native / "lid-mapping-4321_reverse.json", "15550100102")
        await self.call("set_dm_reply", chat=self.b, enabled=False)
        await self.receive("mapped", "Hi", "4321@lid")
        self.assertFalse(self.sent)

    async def test_native_disabled_policy_env_precedes_gateway_config_policy(self):
        write_json(self.home / "gateway.json", {"platforms":{"whatsapp":{"enabled":True,
                   "extra":{"dm_policy":"allowlist", "allow_from":[self.a]}}}})
        os.environ["WHATSAPP_DM_POLICY"] = "disabled"
        await self.receive("disabled", "Halo")
        self.assertEqual(len(self.sent), 1)

    async def test_reserved_command_does_not_rebind_buyer_orders(self):
        shop = self.service.customers.shop
        with patch.object(shop.orders, "bind_phone", wraps=shop.orders.bind_phone) as bind:
            await self.receive("reserved", "Private", self.lid, sender_alt=self.a)
            bind.assert_not_called()

    async def test_reserved_message_cannot_become_a_buyer_record_after_revocation(self):
        await self.call("set_inbox", inbox_scope="dm")
        await self.receive("reserved", "Private")
        os.environ.pop("WHATSAPP_ALLOWED_USERS")
        await self.receive("reserved", "Private")
        self.assertEqual(await self.call("search_inbox"), [])

    async def test_self_chat_mode_never_claims_an_inbound_guest(self):
        os.environ["WHATSAPP_MODE"] = "self-chat"
        await self.receive("self","hello")
        self.assertEqual(len(self.sent),1)
        self.assertNotIn("hermes_warning",(await self.service.status())["accounts"]["shop"])

    async def test_native_bridge_open_still_respects_actual_sender_list(self):
        os.environ.update(WHATSAPP_DM_POLICY="open",WHATSAPP_ALLOW_ALL_USERS="true")
        await self.receive("unmatched","hello",self.b)
        self.assertEqual(len(self.sent),1)
        os.environ["WHATSAPP_ALLOWED_USERS"]="*"
        await self.receive("native","hello",self.b)
        self.assertEqual(len(self.sent),1)

    async def test_native_bridge_allows_bare_lid_without_phone(self):
        os.environ["WHATSAPP_ALLOWED_USERS"]="9351"
        await self.receive("bare","hello","9351@lid")
        self.model.assert_not_called()
