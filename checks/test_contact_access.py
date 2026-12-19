import asyncio
from contextvars import ContextVar
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "wa_contact_access_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
from wa_contact_access_test.service import Service
from wa_contact_access_test.runtime import BridgeError
from wa_contact_access_test.settings import read_json, write_json


class ContactAccessTest(unittest.IsolatedAsyncioTestCase):
    owner_number = "15550100100"
    owner = owner_number + "@s.whatsapp.net"
    a = "15550100101@s.whatsapp.net"
    a_lid = "4021@lid"
    b = "15550100102@s.whatsapp.net"
    group = "102@g.us"
    self_phone = "15550100103@s.whatsapp.net"

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.root = self.home / "plugin-data" / "hermes-whatsapp-control"
        self.root.mkdir(parents=True)
        write_json(self.root / "setup.json", {"owner": self.owner_number, "default_account": "shop"})
        self.sends = []
        self.llm = SimpleNamespace(acomplete_structured=self.chat_reply)
        self.service = Service(self.root, self.llm, lambda: True)
        self.addCleanup(self.service.ledger.close)
        self.addCleanup(self.service.bot.close)
        self.service.accounts = {"shop": {}, "personal": {"dm_mode": "all"}}
        self.service.ready = {"shop": {"status": "connected"}, "personal": {"status": "connected"}}
        self.service.ready["shop"]["identity"] = {"id": self.self_phone}
        self.contact_records = [
            {"id": self.a_lid, "phone": self.a, "lid": self.a_lid, "name": "A"},
            {"id": self.b, "name": "B"},
        ]
        self.service.bridge.call = self.bridge

    async def chat_reply(self, **kwargs):
        return SimpleNamespace(parsed={"action": "reply", "text": "Fixture reply"})

    async def bridge(self, action, account, payload=None):
        if action == "contacts":
            return self.contact_records
        if action == "group_list":
            return [{"id": self.group, "subject": "Toko"}]
        self.assertEqual(action, "send_text")
        self.sends.append((account, payload["chat"], payload["text"]))
        return {"status": "accepted", "message_id": payload["message_id"]}

    async def message(self, identifier, sender, *, account="shop", group=None, alternative=None, mentions=()):
        await self.service.bot.handle_event({
            "event": "message", "account": account, "chat": group or sender,
            "chat_type": "group" if group else "dm", "sender": sender, "sender_alt": alternative,
            "live": True, "id": identifier, "text": "Fixture", "mentions": mentions,
        })

    async def change(self, turn, chat, enabled):
        plan = await self.service.prepare_operation(turn, {
            "action": "set_dm_reply", "chat": chat, "enabled": enabled,
        })
        result = await self.service.execute_operation(turn, plan["operation_id"], retry=False)
        self.assertEqual(result["results"][0]["state"], "done")
        return result

    async def persona(self, turn, instructions=None, **selection):
        action = "set_persona" if instructions is not None or "source_chat" in selection else "clear_persona"
        if instructions is not None:
            selection["instructions"] = instructions
        plan = await self.service.owner(turn, "prepare", {"action": action, **selection})
        result = await self.service.owner(turn, "execute", {"operation_id": plan["operation_id"]})
        self.assertEqual(result["results"][0]["state"], "done", result)

    async def test_handoff_settings_follow_dm_alias_and_do_not_enable_replies(self):
        self.assertTrue({"set_handoff", "clear_handoff"} <= PLUGIN.OWNER_ACTIONS)
        self.service.bot._now = lambda: 1000
        self.service.accounts["shop"].update(dm_mode="off", handoff_seconds=0)
        await self.apply_schedule("all", {"action": "set_handoff", "handoff_scope": "dm", "seconds": 60})
        await self.apply_schedule("pair", {"action": "set_handoff", "chats": [self.a_lid, self.b],
                                          "until_resumed": True, "manual_until_resumed": True})
        await self.apply_schedule("remove", {"action": "clear_handoff", "chat": self.b})
        policy = (await self.service.owner("read", "policy", {}))["shop"]
        self.assertEqual(set(policy["handoffs"]), {"dm", self.a, self.a_lid})
        self.assertEqual(policy["handoff_seconds"], 0)
        self.assertEqual(policy["dm_mode"], "off")
        self.assertNotIn("handoffs", self.service.accounts["personal"])
        await self.message("off", self.a)
        self.assertFalse(self.sends)
        self.service.accounts["shop"].update(dm_mode="all", group_mode="all", require_mention=False)
        self.llm.acomplete_structured = AsyncMock(return_value=SimpleNamespace(
            parsed={"action": "handoff", "text": "Saya jeda dulu."}))
        await self.message("one", self.a, alternative=self.a_lid)
        await self.message("two", self.b)
        await self.message("group", self.a, group=self.group, mentions=[self.self_phone])
        self.assertEqual([chat for _, chat, _ in self.sends], [self.a, self.b])
        pauses = (await self.service.owner("view", "pauses", {}))["shop"]
        self.assertEqual(pauses, {self.a: "until_resumed", self.b: 1060})
        await self.apply_schedule("resume", {"action": "resume", "chat": self.a_lid})
        self.assertFalse(self.service.bot.paused_until("shop", self.a))
        self.service.on_event({"event": "message", "account": "shop", "chat": self.a_lid,
                               "id": "manual", "manual_outbound": True, "from_me": True,
                               "sender": self.a_lid, "chat_type": "dm", "live": True, "timestamp": 1000})
        pause = await self.service.owner("check", "pauses", {"chat": self.a})
        self.assertEqual(pause["shop"]["paused_until"], "until_resumed")
        await self.apply_schedule("clear", {"action": "clear_handoff", "chat": self.a})
        self.assertEqual(set(read_json(self.root / "accounts.json")["shop"]["handoffs"]), {"dm"})

    async def test_handoff_directory_only_alias_cannot_receive_a_second_closing(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        self.llm.acomplete_structured = AsyncMock(return_value=SimpleNamespace(
            parsed={"action": "handoff", "text": "Saya jeda."}))
        await self.apply_schedule("handoff", {"action": "set_handoff", "chat": self.a, "until_resumed": True})
        await self.message("request", self.a_lid)
        await self.message("follow-up", self.a)
        self.assertEqual(self.sends, [("shop", self.a_lid, "Saya jeda.")])
        self.contact_records[:] = [{"id": self.a_lid, "phone": self.b}]
        await self.message("new-contact", self.a_lid, alternative=self.b)
        self.assertEqual(len(self.sends), 1)
        self.assertTrue(self.service.bot.paused_until("shop", self.a))
        self.assertFalse(self.service.bot.paused_until("shop", self.b))

    async def test_handoff_until_resumed_extends_existing_pause(self):
        self.service.bot._now = lambda: 1000
        await self.apply_schedule("pause", {"action": "pause", "chat": self.a, "seconds": 60})
        await self.apply_schedule("hold", {"action": "extend_pause", "chat": self.a, "until_resumed": True})
        await self.apply_schedule("hold-b", {"action": "pause", "chat": self.b, "until_resumed": True})
        self.service.bot._now = lambda: 9000
        await self.apply_schedule("resume", {"action": "resume", "chat": self.a})
        self.assertEqual((await self.service.owner("view", "pauses", {}))["shop"], {self.b: "until_resumed"})

    async def test_handoff_one_persona_closing_alerts_only_the_setup_owner(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        await self.persona("persona", "Jawa ngoko.", chat=self.a)
        await self.apply_schedule("all", {"action": "set_handoff", "handoff_scope": "dm", "seconds": 90,
                                         "notify_owner": True})
        self.llm.acomplete_structured = AsyncMock(return_value=SimpleNamespace(
            parsed={"action": "handoff", "text": "Tak mandheg dhisik."}))
        await self.message("handoff", self.a_lid, alternative=self.a)
        await self.message("handoff", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_count, 1)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Jawa ngoko.")
        self.assertEqual(self.sends[0], ("shop", self.a_lid, "Tak mandheg dhisik."))
        self.assertEqual([chat for _, chat, _ in self.sends], [self.a_lid, self.owner])
        self.assertIn(self.a, self.sends[1][2])
        self.assertIn("Fixture", self.sends[1][2])
        self.assertIn("90", self.sends[1][2])
        write_json(self.root / "setup.json", {"owner_chat": self.a_lid})
        await self.message("unverified", self.b)
        self.assertEqual([chat for _, chat, _ in self.sends], [self.a_lid, self.owner, self.b])

    async def test_persona_scopes_apply_to_the_actual_model_call(self):
        self.service.accounts["shop"].update(dm_mode="all", group_mode="all", require_mention=False)
        self.llm.acomplete_structured = AsyncMock(side_effect=self.chat_reply)
        other = "103@g.us"
        await self.persona("all", "Short.", persona_scope="all")
        await self.persona("dms", "Indonesian.", persona_scope="dm")
        await self.persona("groups", "Professional.", persona_scope="group")
        await self.persona("pair", "Friends.", chats=[self.a, self.b])
        await self.persona("shops", "Admin.", chats=[self.group, other])
        before = await self.service.owner("view", "get_persona", {"chats": [self.a, self.b, self.group, other]})
        for target in [self.a, self.b, self.group, other]:
            style = "Admin." if target.endswith("@g.us") else "Friends."
            self.assertTrue(before["shop"][target]["system_prompt"].endswith(style))
        await self.persona("rina", "Jawa ngoko.", chat="15550100101")
        await self.persona("shop", "Formal.", chat=self.group)
        await self.persona("mixed", "Sales.", chats=[other, self.b])
        for chat, expected in (
            (self.a, "Short.\n\nIndonesian.\n\nJawa ngoko."),
            (self.a_lid, "Short.\n\nIndonesian.\n\nJawa ngoko."),
            (self.group, "Short.\n\nProfessional.\n\nFormal."),
            (self.b, "Short.\n\nIndonesian.\n\nSales."),
            (other, "Short.\n\nProfessional.\n\nSales."),
            ("15550100999@s.whatsapp.net", "Short.\n\nIndonesian."),
            ("104@g.us", "Short.\n\nProfessional."),
        ):
            with self.subTest(chat=chat):
                group = chat if chat.endswith("@g.us") else None
                await self.message("msg-" + chat, self.a if group else chat, group=group, mentions=[self.self_phone])
                call = self.llm.acomplete_structured.await_args.kwargs
                self.assertEqual(call["system_prompt"], expected)
                self.assertIn("unless", call["instructions"])
                effective = await self.service.owner("read", "get_persona", {"chat": chat})
                self.assertEqual(effective["shop"][chat]["system_prompt"], expected)
        self.assertEqual(self.llm.acomplete_structured.await_count, 7)
        await self.message("separate", self.a, account="personal")
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"],
                         "You are a helpful WhatsApp chatbot.")

    async def test_persona_edit_snapshot_and_clear_after_restart(self):
        self.service.configure(["shop"], {"instructions": "Global."}, local=False)
        await self.persona("kind", "DM.", persona_scope="dm")
        await self.persona("first", "Ngoko.", chat=self.a_lid)
        for _ in range(2):
            await self.persona("add", "No emoji.", chats=[self.a, self.a_lid], persona_mode="append")
        before = await self.service.owner("view", "get_persona", {"chat": self.a})
        rule = before["shop"][self.a]
        self.assertEqual(rule["sources"], ["all", "dm", self.a])
        self.assertEqual(rule["system_prompt"], "Global.\n\nDM.\n\nNgoko.\n\nNo emoji.")
        await self.persona("snapshot", source_chat=self.a, chats=[self.b, self.group])
        await self.persona("replace", "Jawa.", persona_mode="only", chat=self.a)
        await self.persona("append", "Singkat.", persona_mode="append", chat=self.a)
        await self.persona("global", "Updated.", persona_scope="all")
        self.assertEqual(self.service.accounts["shop"]["instructions"], "Updated.")
        self.contact_records.clear()
        restored = Service(self.root, self.llm, lambda: True)
        self.addCleanup(restored.ledger.close)
        self.addCleanup(restored.bot.close)
        restored.bridge.call = self.bridge
        self.service = restored
        output = await restored.owner("read", "get_persona", {"chats": [self.a_lid, self.b, self.group]})
        self.assertEqual(output["shop"][self.a_lid]["system_prompt"], "Jawa.\n\nSingkat.")
        for target in (self.b, self.group):
            self.assertEqual(output["shop"][target]["system_prompt"], rule["system_prompt"])
        await self.persona("remove", chat=self.a_lid)
        output = await restored.owner("read", "get_persona", {"chat": self.a})
        self.assertEqual(output["shop"][self.a]["system_prompt"], "Updated.\n\nDM.")
        await self.persona("remove-kind", persona_scope="dm")
        await self.persona("remove-all", persona_scope="all")
        output = await restored.owner("read", "get_persona", {"chat": self.a})
        self.assertEqual(output["shop"][self.a]["system_prompt"], "You are a helpful WhatsApp chatbot.")
        self.assertEqual(set((await restored.owner("list", "get_persona", {}))["shop"]), {self.b, self.group})
        self.assertEqual(self.sends, [])

    async def test_persona_never_opens_access_or_cancels_a_pause(self):
        await self.persona("off", "Hi.", chats=[self.a, self.group])
        await self.message("off", self.a)
        self.service.configure(["shop"], {"dm_mode": "all", "group_mode": "all"}, local=False)
        self.service.bot.handle_manual_reply({
            "event": "message", "id": "manual", "chat": self.a, "chat_type": "dm", "account": "shop",
            "live": True, "from_me": True, "manual_outbound": True, "timestamp": time.time(),
        })
        await self.apply_schedule("closed", {"action": "set_reply_schedule", "schedule_mode": "active",
                                  "chat": self.b, "starts_at_local": "2099-01-01T00:00+00:00"})
        await self.persona("while-closed", "Bye.", chats=[self.a, self.group, self.b])
        await self.message("paused", self.a)
        await self.message("closed", self.b)
        await self.message("mention", self.a, group=self.group)
        self.assertEqual(self.sends, [])

    async def test_persona_lid_only_rule_does_not_follow_a_reassigned_lid(self):
        self.contact_records.clear()
        self.service.accounts["shop"]["dm_mode"] = "all"
        self.llm.acomplete_structured = AsyncMock(side_effect=self.chat_reply)
        await self.persona("lid", "Private.", chat=self.a_lid)
        await self.message("one", self.a_lid, alternative=self.a)
        await self.message("two", self.a)
        await self.message("three", self.a_lid, alternative=self.b)
        self.assertEqual([c.kwargs["system_prompt"] for c in self.llm.acomplete_structured.await_args_list],
                         ["Private.", "Private.", "You are a helpful WhatsApp chatbot."])
        await self.message("original", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Private.")
        await self.persona("new-owner", "Public.", chat=self.b, persona_mode="append")
        await self.message("four", self.b)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Public.")
        await self.message("after-edit", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Private.")

    async def test_persona_directory_sync_with_a_new_phone_and_no_alternate_in_message(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        self.llm.acomplete_structured = AsyncMock(side_effect=self.chat_reply)
        self.contact_records.clear()
        await self.persona("unknown-phone", "Private.", chat=self.a_lid)
        self.contact_records.append({"id": self.a_lid, "phone": self.a, "name": "A"})
        await self.message("phone-only", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Private.")
        output = await self.service.owner("view", "get_persona", {"chat": self.a})
        self.assertEqual(output["shop"][self.a]["system_prompt"], "Private.")
        self.contact_records[:] = [{"id": self.b, "lid": self.a_lid, "name": "B"}]
        await self.message("moved", self.a_lid)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"],
                         "You are a helpful WhatsApp chatbot.")

    async def test_persona_moved_lid_does_not_reuse_stale_directory_entry(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        self.llm.acomplete_structured = AsyncMock(side_effect=self.chat_reply)
        await self.persona("original", "Private.", chat=self.a)
        self.contact_records[:] = [{"id": self.a, "lid": "4100@lid", "name": "A"},
                                   {"id": self.b, "lid": self.a_lid, "name": "B"}]
        output = await self.service.owner("view", "get_persona", {"chat": self.a_lid})
        self.assertEqual(output["shop"][self.a_lid]["sources"], ["default"])
        await self.message("lid-only", self.a_lid)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"],
                         output["shop"][self.a_lid]["system_prompt"])

    async def test_persona_retains_old_phone_rule_when_an_alias_moves(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        await self.persona("phone", "First.", chat=self.a)
        await self.message("learn", self.a_lid, alternative=self.a)
        await self.message("move", self.a_lid, alternative=self.b)
        self.contact_records[:] = [{"id": self.a_lid, "phone": self.b}]
        await self.persona("other", "Second.", chat=self.a_lid, persona_mode="append")
        output = await self.service.owner("read", "get_persona", {"chats": [self.a, self.b, self.a_lid]})
        self.assertEqual(output["shop"][self.a]["system_prompt"], "First.")
        for target in [self.b, self.a_lid]:
            self.assertEqual(output["shop"][target]["system_prompt"], "Second.")

    async def test_persona_legacy_settings_survive_upgrade_without_rewriting(self):
        legacy = {"shop": {"instructions": "Short.", "dm_mode": "all", "history_limit": 0}}
        write_json(self.root / "accounts.json", legacy)
        restored = Service(self.root, self.llm, lambda: True)
        self.addCleanup(restored.ledger.close)
        self.addCleanup(restored.bot.close)
        restored.bridge.call = self.bridge
        self.service = restored
        self.llm.acomplete_structured = AsyncMock(side_effect=self.chat_reply)
        await self.message("legacy", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Short.")
        self.assertEqual(read_json(self.root / "accounts.json"), legacy)
        await self.persona("upgrade", "Friendly.", chat=self.a)
        await self.message("updated", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Short.\n\nFriendly.")
        await self.persona("clear", chat=self.a)
        await self.message("old-style", self.a)
        self.assertEqual(self.llm.acomplete_structured.await_args.kwargs["system_prompt"], "Short.")
        self.assertEqual(restored.accounts["shop"]["history_limit"], 0)

    async def test_persona_owner_tool_applies_in_one_turn_without_a_reviewer(self):
        session = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": self.owner,
                   "USER_ID": self.owner, "ACTOR_ID": self.owner, "MESSAGE_ID": "request"}
        modules = {
            "gateway.session_context": SimpleNamespace(
                get_session_env=lambda key: session.get(key.removeprefix("HERMES_SESSION_"), "")),
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: self.home),
        }
        self.service.accounts = {"shop": {}}
        write_json(self.root / "setup.json", {"owner": self.owner_number})
        ctx = MagicMock(profile_name="default", plugin_id="hermes-whatsapp-control")
        ctx.llm.acomplete_structured = AsyncMock(side_effect=AssertionError("Unexpected model call"))

        async def worker(root, verb, request):
            self.assertEqual(verb, "owner")
            return await self.service.owner(**request)

        with patch.dict(sys.modules, modules), patch("wa_contact_access_test.runtime.request_worker", worker), \
                patch("wa_contact_access_test.runtime.active_install", return_value=True):
            PLUGIN.register(ctx)
            _, _, schema, handler = ctx.register_tool.call_args.args
            properties = schema["parameters"]["properties"]
            self.assertTrue({"get_persona", "set_persona", "clear_persona"} <= set(properties["action"]["enum"]))
            self.assertTrue({"persona_scope", "instructions", "persona_mode"} <= properties.keys())
            hooks = dict(call.args for call in ctx.register_hook.call_args_list)
            hooks["pre_llm_call"](task_id="owner", turn_id="turn", conversation_history=[
                {"platform_message_id": "request", "role": "user", "content": "Pakai ngoko untuk Rina."}])
            middleware = ctx.register_middleware.call_args.args[1]

            async def dispatch(action, **fields):
                args = {"action": action, "chat": self.a, **fields}
                return json.loads(await middleware("whatsapp_control", args,
                    lambda data: asyncio.create_task(handler(data, task_id="owner")), turn_id="turn"))

            self.assertEqual((await dispatch("set_persona", instructions="Ngoko."))["results"][0]["state"], "done")
            self.assertEqual((await dispatch("get_persona"))["shop"][self.a]["system_prompt"], "Ngoko.")
            self.assertEqual((await dispatch("clear_persona"))["results"][0]["state"], "done")
            self.assertEqual((await dispatch("get_persona"))["shop"][self.a]["sources"], ["default"])
            ctx.llm.acomplete_structured.assert_not_awaited()
            self.assertEqual(self.sends, [])

    async def test_background_dm_model_uses_its_hermes_profile_scope(self):
        scope = ContextVar("fixture_profile_model_scope", default=None)
        profile_mapping = {"FIXTURE_PROVIDER_KEY": "synthetic"}
        built = []

        def build(profile_home):
            built.append(profile_home)
            return profile_mapping

        def bind(mapping, *, profile_home):
            self.assertEqual(profile_home, str(self.home))
            return scope.set(mapping)

        async def reply(**kwargs):
            self.assertEqual(kwargs["task"], "whatsapp_control_chatbot")
            await asyncio.sleep(0)
            self.assertIs(scope.get(), profile_mapping)
            return await self.chat_reply(**kwargs)

        scoped_secrets = SimpleNamespace(
            is_multiplex_active=lambda: True, current_secret_scope=scope.get,
            build_profile_secret_scope=build, set_secret_scope=bind, reset_secret_scope=scope.reset,
        )
        await self.change("enable-contact", self.a, True)
        self.llm.acomplete_structured = reply
        with patch.dict(sys.modules, {"agent": SimpleNamespace(secret_scope=scoped_secrets),
                                     "agent.secret_scope": scoped_secrets}):
            await self.message("from-background-worker", self.a)
            self.assertIsNone(scope.get())
            token = scope.set(profile_mapping)
            try:
                await self.message("from-routed-worker", self.a)
                self.assertIs(scope.get(), profile_mapping)
            finally:
                scope.reset(token)
        self.assertEqual(built, [self.home])
        self.assertEqual([chat for _, chat, _ in self.sends], [self.a, self.a])

    async def test_group_exclusion_policy_resolves_group_names(self):
        other_group = "103@g.us"
        settings = self.service.accounts["shop"]
        settings.update(group_mode="allowlist", group_allowlist=[self.group])

        async def groups(action, account):
            self.assertEqual((action, account), ("group_list", "shop"))
            return [{"id": group, "subject": "Grup Proyek"} for group in (self.group, other_group)]

        self.service.bridge.call = groups
        policy = {"add_exclude_chats": [self.group]}
        proposed = await self.service.prepare_operation("owner-turn", {"action": "configure", "policy": policy})
        self.assertEqual(proposed["accounts"], {"shop": [{"policy": policy}]})
        self.assertEqual(proposed["lookup"], {"shop": {
            "targets": {self.group: "Grup Proyek"}, "ambiguous_names": {self.group: [other_group]},
        }})

    async def test_schedule_keeps_a_group_window_and_pause_with_the_original_deadline(self):
        self.service.accounts["shop"].update(group_mode="all", require_mention={self.group: False})
        self.service.bridge.call = AsyncMock(return_value=[])
        args = {"action": "set_reply_schedule", "chats": [self.group], "schedule_mode": "active",
                "duration_seconds": 7200, "_command_sent_at": 1000}
        plan = await self.service.prepare_operation("group-window", args)
        result = await self.service.execute_operation("group-window", plan["operation_id"], retry=False)
        self.assertEqual(result["results"][0]["state"], "done")
        active = {"starts_at": 1000, "ends_at": 8200}
        pause = {"starts_at": 1100, "ends_at": 1160}
        await self.apply_schedule("pause-window", {**args, "schedule_mode": "pause",
                                  "start_after_seconds": 100, "duration_seconds": 60})
        self.service.configure(["shop"], {"group_mode": "all"}, local=False)
        retried = await self.service.execute_operation("later", plan["operation_id"], retry=True)
        self.assertEqual(retried["results"][0]["state"], "done")
        stored = read_json(self.root / "accounts.json")
        schedules = {self.group: {"active": active, "pause": pause}}
        self.assertEqual(stored["shop"]["reply_schedules"], schedules)
        self.assertEqual((await self.service.account_read("shop", "policy", {}))["reply_schedules"], schedules)
        self.assertEqual(stored["personal"], {"dm_mode": "all"})
        self.service.configure(["shop"], {"group_mode": "off"}, local=False)
        self.assertEqual(self.service.accounts["shop"]["reply_schedules"], {self.group: {"pause": pause}})

    async def apply_schedule(self, turn, args):
        plan = await self.service.prepare_operation(turn, args)
        result = await self.service.execute_operation(turn, plan["operation_id"], retry=False)
        self.assertEqual(result["results"][0]["state"], "done")

    async def test_schedule_scope_for_all_and_selected_contacts(self):
        async def directory(action, account):
            if action == "contacts":
                return self.contact_records
            self.assertEqual(action, "group_list")
            return []

        self.service.bridge.call = directory
        mode = {"action": "set_reply_schedule", "schedule_mode": "active"}
        await self.apply_schedule("all", {**mode, "schedule_scope": "all", "weekdays": [1, 5],
                                         "start_time": "22:00", "end_time": "06:00", "timezone": "Asia/Jakarta"})
        await self.apply_schedule("mixed", {**mode, "schedule_mode": "pause", "chats": [self.group, self.a_lid],
                                           "starts_at_local": "2026-12-04T19:00", "ends_at_local": "2026-12-04T21:00",
                                           "timezone": "Asia/Jakarta"})
        rules = self.service.accounts["shop"]["reply_schedules"]
        self.assertEqual(set(rules), {"dm", "group", self.group, self.a, self.a_lid})
        self.assertEqual(rules["dm"], rules["group"])
        self.assertEqual(rules[self.a], rules[self.a_lid])
        self.assertEqual(rules[self.a]["contact"], self.a)
        self.assertEqual(rules[self.group]["pause"]["ends_at"] - rules[self.group]["pause"]["starts_at"], 7200)
        await self.apply_schedule("clear", {"action": "clear_reply_schedule", "chats": [self.a],
                                            "schedule_mode": "pause"})
        self.assertEqual(set(self.service.accounts["shop"]["reply_schedules"]), {"dm", "group", self.group})

    async def test_scheduled_send_waits_and_recovers_with_the_same_frozen_operation(self):
        async def bridge(action, account, payload=None):
            if action == "group_list":
                return [{"id": self.group, "subject": "Fixture group"}]
            return await self.bridge(action, account, payload)

        self.service.bridge.call = bridge
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            plan = await self.service.prepare_operation("scheduled-turn", {
                "action": "send_text", "chats": [self.a, self.group], "text": "Fixture",
                "run_after_seconds": 120, "_command_sent_at": 1000,
            })
            operation_id = plan["operation_id"]
            queued = await self.service.execute_operation("scheduled-turn", operation_id, retry=False)
            self.assertEqual(queued["schedule"]["state"], "queued")
            self.assertEqual(self.sends, [])
        # The new worker reads both the scheduled plan and the original recipients.
        restored = Service(self.root, self.llm, lambda: True)
        self.addCleanup(restored.bot.close)
        self.addCleanup(restored.ledger.close)
        restored.accounts = self.service.accounts
        restored.ready = self.service.ready
        restored.bridge.call = bridge
        await restored.dispatch_scheduled(1119)
        self.assertEqual(self.sends, [])
        await asyncio.gather(restored.dispatch_scheduled(1120), restored.dispatch_scheduled(1120))
        checked = await restored.operation_status(operation_id)
        self.assertEqual(checked["schedule"]["state"], "dispatched")
        self.assertEqual({chat for _, chat, _ in self.sends}, {self.a, self.group})
        self.assertEqual(len(self.sends), 2)

    async def test_cancelled_schedule_never_reaches_the_transport(self):
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            plan = await self.service.prepare_operation("owner", {
                "action": "send_text", "chat": self.a, "text": "Fixture",
                "run_after_seconds": 60, "_command_sent_at": 1000,
            })
            operation_id = plan["operation_id"]
            await self.service.execute_operation("owner", operation_id, retry=False)
            await self.service.cancel_scheduled(operation_id)
        await self.service.dispatch_scheduled(2000)
        self.assertEqual(self.sends, [])
        checked = await self.service.operation_status(operation_id)
        self.assertEqual(checked["schedule"]["state"], "cancelled")

    async def queue_fixture_send(self, turn, **args):
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            plan = await self.service.prepare_operation(turn, {
                "action": "send_text", "chat": self.a, "text": "Fixture",
                "run_after_seconds": 60, "_command_sent_at": 1000, **args,
            })
            operation_id = plan["operation_id"]
            await self.service.execute_operation(turn, operation_id, retry=False)
        return operation_id

    async def test_scheduled_send_waits_for_reconnect_and_runs_once(self):
        operation = await self.queue_fixture_send("owner")
        self.service.on_event({"event": "connection", "account": "shop", "status": "reconnecting", "code": 408})
        await self.service.dispatch_scheduled(1060)
        queued = await self.service.owner("inspect", "scheduled_operations", {})
        self.assertEqual([item["operation_id"] for item in queued], [operation])
        self.assertEqual(self.sends, [])

        self.service.on_event({"event": "connection", "account": "shop", "status": "connected"})
        await self.service.dispatch_scheduled(1061)
        await self.service.dispatch_scheduled(1062)
        result = await self.service.operation_status(operation)
        self.assertEqual(result["schedule"]["state"], "dispatched")
        self.assertEqual(result["results"][0]["state"], "done")
        self.assertEqual(len(self.sends), 1)

    async def test_connection_event_wakes_the_scheduler_for_a_waiting_send(self):
        operation = await self.queue_fixture_send("owner")
        self.service.ready["shop"] = {"status": "reconnecting"}
        await self.service.dispatch_scheduled(1060)
        sent = asyncio.Event()

        async def bridge(action, account, payload=None):
            result = await self.bridge(action, account, payload)
            if action == "send_text":
                sent.set()
            return result

        self.service.bridge.call = bridge
        with patch("wa_contact_access_test.service.time.time", return_value=1061):
            watcher = asyncio.create_task(self.service.watch_schedules())
            try:
                await asyncio.sleep(0)
                self.assertEqual(self.sends, [])
                self.assertEqual(self.service.schedule_status(operation)["state"], "queued")
                self.service.on_event({"event": "connection", "account": "shop", "status": "connected"})
                await asyncio.wait_for(sent.wait(), 2)
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.service.schedule_status(operation)["state"], "dispatched")

    async def test_scheduled_accounts_resume_independently_after_restart(self):
        operation = await self.queue_fixture_send("owner", accounts=["shop", "personal"])
        self.service.ready["personal"] = {"status": "reconnecting"}
        await self.service.dispatch_scheduled(1060)
        self.assertEqual([account for account, _, _ in self.sends], ["shop"])
        self.assertEqual(self.service.schedule_status(operation)["state"], "queued")
        self.service.save_accounts()

        restarted = Service(self.root, self.llm, lambda: True)
        self.addCleanup(restarted.bot.close)
        self.addCleanup(restarted.ledger.close)
        restarted.ready = {"personal": {"status": "connected"}, "shop": {"status": "reconnecting"}}
        restarted.bridge.call = self.bridge
        await restarted.dispatch_scheduled(1061)
        await restarted.dispatch_scheduled(1062)
        self.assertEqual([account for account, _, _ in self.sends], ["shop", "personal"])
        status = await restarted.operation_status(operation)
        self.assertEqual(status["schedule"]["state"], "dispatched")
        self.assertEqual([receipt["state"] for receipt in status["results"]], ["done", "done"])

    async def test_scheduled_send_retries_only_a_definite_offline_result(self):
        attempts = []

        async def bridge(action, account, payload=None):
            if action == "send_text":
                attempts.append(payload["message_id"])
                if len(attempts) == 1:
                    raise BridgeError("Socket closed before sending", "offline")
            return await self.bridge(action, account, payload)

        self.service.bridge.call = bridge
        operation = await self.queue_fixture_send("owner")
        await self.service.dispatch_scheduled(1060)
        self.assertEqual(self.service.schedule_status(operation)["state"], "queued")
        self.assertEqual(self.sends, [])

        self.service.on_event({"event": "connection", "account": "shop", "status": "connected"})
        await self.service.dispatch_scheduled(1061)
        await self.service.dispatch_scheduled(1062)
        self.assertEqual(len(attempts), 2)
        result = await self.service.operation_status(operation)
        self.assertEqual(result["schedule"]["state"], "dispatched")
        self.assertEqual(result["results"][0]["state"], "done")
        self.assertEqual(len(self.sends), 1)

    async def test_scheduled_send_after_explicit_logout_reports_unavailable(self):
        operation = await self.queue_fixture_send("owner")
        self.service.on_event({"event": "connection", "account": "shop", "status": "disconnected", "code": 401})
        await self.service.dispatch_scheduled(1060)
        result = await self.service.operation_status(operation)
        self.assertEqual(result["schedule"]["state"], "dispatched")
        self.assertEqual(result["results"][0]["state"], "unavailable")
        self.assertEqual(self.sends, [])

    async def test_reconnecting_account_does_not_retry_another_accounts_terminal_failure(self):
        operation = await self.queue_fixture_send("owner", accounts=["shop", "personal"])
        self.service.ready["shop"] = {"status": "reconnecting"}
        self.service.ready["personal"] = {"status": "disconnected", "code": 401}
        await self.service.dispatch_scheduled(1060)
        self.assertEqual(self.service.schedule_status(operation)["state"], "queued")
        self.assertEqual(self.sends, [])

        self.service.ready["shop"] = self.service.ready["personal"] = {"status": "connected"}
        await self.service.dispatch_scheduled(1061)
        result = await self.service.operation_status(operation)
        self.assertEqual(result["schedule"]["state"], "dispatched")
        self.assertEqual({item["account"]: item["state"] for item in result["results"]},
                         {"personal": "unavailable", "shop": "done"})
        self.assertEqual([account for account, _, _ in self.sends], ["shop"])

    async def test_reconnecting_account_does_not_resend_an_unconfirmed_delivery(self):
        receipts = []

        async def bridge(action, account, payload=None):
            if action == "send_result":
                receipts.append(payload["message_id"])
                return {"message_id": payload["message_id"], "status": "unknown"}
            result = await self.bridge(action, account, payload)
            if action == "send_text" and account == "shop":
                raise BridgeError("WhatsApp did not confirm the delivery", "unknown")
            return result

        self.service.bridge.call = bridge
        operation = await self.queue_fixture_send("owner", accounts=["shop", "personal"])
        self.service.ready["personal"] = {"status": "reconnecting"}
        await self.service.dispatch_scheduled(1060)
        self.assertEqual(self.service.schedule_status(operation)["state"], "queued")
        self.service.ready["personal"] = {"status": "connected"}
        await self.service.dispatch_scheduled(1061)
        await self.service.dispatch_scheduled(1062)
        self.assertEqual(len(receipts), 1)
        self.assertEqual([account for account, _, _ in self.sends], ["shop", "personal"])
        self.assertEqual({item["account"]: item["state"] for item in self.service.ledger.status(operation)},
                         {"personal": "done", "shop": "unconfirmed"})

    async def test_scheduled_send_reconciles_a_lost_receipt_without_sending_twice(self):
        async def bridge(action, account, payload=None):
            if action == "send_result":
                return {"status": "accepted", "message_id": payload["message_id"]}
            return await self.bridge(action, account, payload)

        self.service.bridge.call = bridge
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            plan = await self.service.prepare_operation("owner", {
                "action": "send_text", "chat": self.a, "text": "Fixture",
                "run_after_seconds": 60, "_command_sent_at": 1000,
            })
            operation_id = plan["operation_id"]
            await self.service.execute_operation("owner", operation_id, retry=False)
        with patch.object(self.service.ledger, "_record", side_effect=asyncio.CancelledError):
            await self.service.dispatch_scheduled(1060)
        self.assertEqual(self.service.schedule_status(operation_id)["state"], "queued")
        await self.service.dispatch_scheduled(1061)
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.service.ledger.status(operation_id)[0]["state"], "done")
        checked = await self.service.operation_status(operation_id)
        self.assertEqual(checked["results"][0]["state"], "done")

    async def test_distinct_schedules_to_one_chat_send_in_order_of_dispatch(self):
        first_send, release = asyncio.Event(), asyncio.Event()

        async def bridge(action, account, payload=None):
            if action == "send_text" and not first_send.is_set():
                first_send.set()
                await release.wait()
            return await self.bridge(action, account, payload)

        self.service.bridge.call = bridge
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            args = {"action": "send_text", "chat": self.a, "text": "Same fixture",
                    "run_after_seconds": 60, "_command_sent_at": 1000}
            for turn in ("first", "second"):
                plan = await self.service.prepare_operation(turn, args)
                await self.service.execute_operation(turn, plan["operation_id"], retry=False)
        worker = asyncio.create_task(self.service.dispatch_scheduled(1060))
        await first_send.wait()
        release.set()
        await worker
        self.assertEqual(len(self.sends), 2)

    async def test_scheduled_status_keeps_the_original_attachment(self):
        source = self.home / "fixture.jpg"
        source.write_bytes(b"original test image")
        wire = []

        async def bridge(action, account, payload=None):
            if action == "contacts":
                return self.contact_records
            self.assertEqual((action, account), ("post_status", "shop"))
            path = Path(payload["path"])
            wire.append(path)
            self.assertEqual(path.read_bytes(), b"original test image")
            self.assertEqual(path.name, source.name)
            return {"status": "accepted", "message_id": payload["message_id"]}

        self.service.bridge.call = bridge
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            args = {"action": "post_status", "type": "image", "audience": [self.a], "path": str(source),
                    "run_after_seconds": 120, "_command_sent_at": 1000}
            plan = await self.service.prepare_operation("status-turn", args)
            await self.service.execute_operation("status-turn", plan["operation_id"], retry=False)
        source.unlink()
        self.service.ready["shop"] = {"status": "reconnecting"}
        await self.service.dispatch_scheduled(1120)
        self.assertEqual(self.service.schedule_status(plan["operation_id"])["state"], "queued")
        self.assertEqual(wire, [])
        self.service.ready["shop"] = {"status": "connected"}
        await self.service.dispatch_scheduled(1121)
        self.assertEqual(len(wire), 1)
        self.assertFalse(wire[0].exists())

    async def test_schedule_freezes_synced_contacts_and_all_current_groups(self):
        groups = [{"id": self.group, "subject": "Fixture"}]

        async def bridge(action, account, payload=None):
            if action == "group_list":
                return groups
            if action == "contacts":
                self.assertEqual(payload, {"saved_only": True})
                return [{"id": self.a, "phone": self.a, "name": "A", "saved": True}]
            return await self.bridge(action, account, payload)

        self.service.bridge.call = bridge
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            args = {"action": "send_text", "destination_scope": "all_chats", "text": "Fixture",
                    "run_after_seconds": 120, "_command_sent_at": 1000}
            plan = await self.service.prepare_operation("global-send", args)
            await self.service.execute_operation("global-send", plan["operation_id"], retry=False)
        groups.clear()
        await self.service.dispatch_scheduled(1120)
        self.assertEqual({chat for _, chat, _ in self.sends}, {self.a, self.group})
        groups.append({"id": self.group, "subject": "Fixture"})
        with patch("wa_contact_access_test.service.time.time", return_value=1000):
            plan = await self.service.prepare_operation("group-send", {**args, "destination_scope": "groups"})
            self.assertFalse(plan["all_contacts"])
            self.assertEqual(plan["counts"], {"shop": 1})
            self.assertEqual(plan["accounts"]["shop"][0]["chat"], self.group)

    async def test_legacy_dm_modes_owner_exclusion_and_group_mentions(self):
        settings = self.service.accounts["shop"]
        await self.message("guest-off", self.a)
        self.assertEqual(self.sends, [])

        settings.update(dm_mode="allowlist", dm_allowlist=[self.a])
        await self.message("selected", self.a_lid, alternative=self.a)
        await self.message("unlisted", self.b)
        self.assertEqual(self.sends, [("shop", self.a_lid, "Fixture reply")])

        settings.update(dm_mode="all", exclude_chats=[self.a],
                        group_mode="allowlist", group_allowlist=[self.group])
        await self.message("legacy-excluded-dm", self.a_lid)
        await self.message("owner-all", self.owner)
        await self.message("legacy-excluded-group-member", self.a_lid, group=self.group, mentions=[self.self_phone])
        await self.message("mention-needed", self.b, group=self.group)
        await self.message("group-unlisted", self.b, group="103@g.us", mentions=[self.self_phone])
        await self.message("all-contact", self.b)
        await self.message("group-mention", self.b, group=self.group, mentions=[self.self_phone])
        self.assertEqual(self.sends, [
            ("shop", self.a_lid, "Fixture reply"),
            ("shop", self.b, "Fixture reply"),
            ("shop", self.group, "Fixture reply"),
        ])

    async def test_relative_permission_is_frozen_and_scoped_to_one_contact(self):
        args = {"action": "set_dm_reply", "chat": self.a_lid, "enabled": True, "_command_sent_at": 1000,
                "start_after_seconds": 2 * 86400, "duration_seconds": 5 * 86400}
        plan = await self.service.prepare_operation("grant", args)
        result = await self.service.execute_operation("grant", plan["operation_id"], retry=False)
        self.assertEqual(result["results"][0]["state"], "done")
        start = 1000 + 2 * 86400
        window = {"contact": self.a, "starts_at": start, "ends_at": start + 5 * 86400}
        stored = read_json(self.root / "accounts.json")
        self.assertEqual(stored["shop"]["dm_reply_windows"], {self.a: window, self.a_lid: window})
        self.assertEqual(stored["shop"].get("dm_mode", "off"), "off")
        self.assertEqual(stored["personal"], {"dm_mode": "all"})
        self.assertEqual((await self.service.prepare_operation("grant", args))["operation_id"], plan["operation_id"])
        await self.change("revoke", self.a, False)
        self.assertFalse(self.service.accounts["shop"].get("dm_reply_windows"))
        await self.service.execute_operation("later", plan["operation_id"], retry=True)
        self.assertFalse(self.service.accounts["shop"].get("dm_reply_windows"))

    async def test_window_replaced_by_explicit_configure_and_global_stop(self):
        async def grant(turn, target):
            args = {"action": "set_dm_reply", "chat": target, "enabled": True,
                    "duration_seconds": 10800, "_command_sent_at": 1000}
            plan = await self.service.prepare_operation(turn, args)
            await self.service.execute_operation(turn, plan["operation_id"], retry=False)

        await grant("grant-a", self.a_lid)
        await grant("grant-b", self.b)
        shop = self.service.accounts["shop"]
        self.service.configure(["shop"], {"instructions": "updated"}, local=True)
        self.assertEqual(set(shop["dm_reply_windows"]), {self.a, self.a_lid, self.b})
        self.service.configure(["shop"], {"dm_contact_replies": {self.a: False}}, local=True)
        self.assertEqual(set(shop["dm_reply_windows"]), {self.b})
        self.service.configure(["shop"], {"dm_mode": "off"}, local=True)
        self.assertFalse(shop.get("dm_reply_windows"))

    async def test_narrowing_account_policy_revokes_scheduled_contacts_on_all_aliases(self):
        async def grant(turn):
            request = {"action": "set_dm_reply", "chat": self.a, "enabled": True, "duration_seconds": 30,
                       "_command_sent_at": 1000}
            plan = await self.service.prepare_operation(turn, request)
            await self.service.execute_operation(turn, plan["operation_id"], retry=False)

        self.service.configure(["shop"], {"dm_mode": "all"}, local=True)
        await grant("grant")
        self.service.configure(["shop"], {"dm_contact_replies": {self.a: False}}, local=True)
        await self.message("lid-only-after-revoke", self.a_lid)
        self.assertFalse(self.sends)
        await grant("grant-again")
        self.service.configure(["shop"], {"dm_mode": "allowlist", "dm_allowlist": [self.b]}, local=True)
        self.assertFalse(self.service.accounts["shop"].get("dm_reply_windows"))

    async def test_invalid_countdown_cannot_become_a_permanent_grant(self):
        args = {"action": "set_dm_reply", "chat": self.a, "enabled": True, "_command_sent_at": 1000}
        for change in ({"duration_seconds": 0}, {"duration_seconds": False}, {"start_after_seconds": -1},
                       {"start_after_seconds": None}, {"enabled": False, "duration_seconds": 100},
                       {"duration_seconds": 3600, "_command_sent_at": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                await self.service.prepare_operation("invalid", {**args, **change})

    async def test_duration_only_and_delayed_start_without_an_end(self):
        for turn, timing, start, end in [
            ("three-hours", {"duration_seconds": 10800}, 1000, 11800),
            ("tomorrow", {"start_after_seconds": 86400}, 87400, None),
        ]:
            args = {"action": "set_dm_reply", "chat": self.b, "enabled": True,
                    "_command_sent_at": 1000, **timing}
            plan = await self.service.prepare_operation(turn, args)
            await self.service.execute_operation(turn, plan["operation_id"], retry=False)
            self.assertEqual(self.service.accounts["shop"]["dm_reply_windows"][self.b],
                             {"starts_at": start, "ends_at": end})

    async def test_owner_can_enable_only_the_selected_contact_without_an_llm_review(self):
        shop = self.service.accounts["shop"]
        shop.update(dm_mode="off", dm_allowlist=[self.b], instructions="Existing instructions.")
        registered, operations = {}, []
        review = AsyncMock(side_effect=AssertionError("Owner commands must execute without an LLM review"))

        context = SimpleNamespace(
            profile_name="default", plugin_id="hermes-whatsapp-control",
            llm=SimpleNamespace(acomplete_structured=review),
            register_tool=lambda name, toolset, schema, handler, **kw: registered.update(schema=schema, tool=handler),
            register_hook=lambda name, handler: registered.update(hook=handler),
            register_middleware=lambda name, handler: registered.update(middleware=handler),
            register_cli_command=lambda *args: None,
            register_platform=lambda **kwargs: None,
            register_skill=lambda *args, **kwargs: None,
            register_auxiliary_task=lambda *args, **kwargs: None,
        )
        session = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": self.owner,
                   "USER_ID": self.owner, "ACTOR_ID": self.owner, "MESSAGE_ID": "message"}

        async def rpc(root, action, request):
            result = await self.service.owner(request["turn"], request["action"], request["args"])
            if request["action"] == "prepare":
                operations.append(result)
            return result

        async def dispatch(turn_id="turn"):
            def call(args):
                return asyncio.create_task(registered["tool"](args, task_id="task"))
            return json.loads(await registered["middleware"](
                "whatsapp_control", {"action": "set_dm_reply", "chat": self.a_lid, "enabled": True}, call,
                turn_id=turn_id,
            ))

        modules = {
            "gateway.session_context": SimpleNamespace(
                get_session_env=lambda key: session.get(key.removeprefix("HERMES_SESSION_"), "")),
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: self.home),
        }
        with patch.dict(sys.modules, modules), patch("wa_contact_access_test.runtime.request_worker", rpc), \
                patch("wa_contact_access_test.runtime.active_install", return_value=True):
            PLUGIN.register(context)
            result = await dispatch()
            self.assertIn("authenticated owner", result["error"])
            request = "Aktifkan balasan otomatis WhatsApp untuk A"
            registered["hook"](user_message=request, task_id="task", turn_id="turn", conversation_history=[
                {"role": "user", "content": request, "platform_message_id": "message"},
            ])
            session["ACTOR_ID"] = self.b
            self.assertIn("verified WhatsApp owner DM", (await dispatch())["error"])
            session["ACTOR_ID"] = self.owner
            session.update(CHAT_ID=self.b, USER_ID=self.b, ACTOR_ID=self.b)
            self.assertIn("verified WhatsApp owner DM", (await dispatch())["error"])
            session.update(CHAT_ID=self.owner, USER_ID=self.owner, ACTOR_ID=self.owner)
            self.assertIn("authenticated owner", (await dispatch("unrecorded"))["error"])
            self.assertEqual(shop["dm_mode"], "off")
            self.assertEqual(operations, [])
            result = await dispatch()
            self.assertNotIn("error", result, result)
            self.assertEqual(result["results"][0]["state"], "done")
            self.assertIn("set_dm_reply", registered["schema"]["parameters"]["properties"]["action"]["enum"])

        review.assert_not_awaited()
        operation, = operations
        self.assertTrue(operation["uses_default"])
        self.assertEqual(set(operation["accounts"]), {"shop"})
        self.assertEqual(operation["lookup"]["shop"]["targets"][self.a_lid], "A")
        self.assertEqual(operation["accounts"]["shop"][0]["chat"], self.a_lid)
        self.assertIs(operation["accounts"]["shop"][0]["enabled"], True)

        self.assertEqual(shop["dm_mode"], "allowlist")
        self.assertEqual(shop["instructions"], "Existing instructions.")
        self.assertEqual(read_json(self.root / "accounts.json"), self.service.accounts)
        await self.message("newly-enabled-by-phone", self.a)
        await self.message("dormant-contact-stays-off", self.b)
        self.assertEqual(self.sends, [("shop", self.a, "Fixture reply")])

    async def test_dm_disable_isolated_from_groups_other_accounts_and_manual_reply(self):
        shop = self.service.accounts["shop"]
        shop.update(dm_mode="all", group_mode="all", require_mention=False)
        await self.change("disable-a", self.a, False)
        await self.message("disabled-a-lid", self.a_lid)
        await self.message("other-contact", self.b)
        await self.message("same-contact-group", self.a, group=self.group, mentions=[self.self_phone])
        await self.message("same-contact-other-account", self.a, account="personal")
        self.assertEqual(self.sends, [
            ("shop", self.b, "Fixture reply"),
            ("shop", self.group, "Fixture reply"),
            ("personal", self.a, "Fixture reply"),
        ])
        plan = await self.service.prepare_operation("manual-reply", {
            "action": "send_text", "chat": self.a_lid, "text": "Manual reply",
        })
        result = await self.service.execute_operation("manual-reply", plan["operation_id"], retry=False)
        self.assertEqual(result["results"][0]["state"], "done")
        self.assertEqual(self.sends[-1], ("shop", self.a_lid, "Manual reply"))
        await self.change("enable-a", self.a_lid, True)
        await self.message("enabled-a-phone", self.a)
        self.assertEqual(self.sends[-1], ("shop", self.a, "Fixture reply"))

    async def test_resuming_manual_handoff_keeps_contact_disabled_in_dm_only(self):
        self.service.accounts["shop"].update(dm_mode="all", group_mode="all", require_mention=False)
        self.service.bot._now = lambda: 1000
        self.service.on_event({"event": "message", "account": "shop", "chat": self.a_lid,
                               "id": "manual", "manual_outbound": True, "from_me": True,
                               "sender": self.a_lid, "sender_alt": self.a,
                               "chat_type": "dm", "live": True, "timestamp": 1000})
        self.assertEqual(self.service.bot.paused_until("shop", self.a), 2800)
        await self.change("disable-a", self.a, False)
        self.service.bot.resume("shop", self.a)
        await self.message("dm-stays-disabled", self.a_lid)
        await self.message("group-remains-active", self.a, group=self.group, mentions=[self.self_phone])
        self.assertEqual(self.sends, [("shop", self.group, "Fixture reply")])

    async def test_enable_overrides_legacy_exclusion_only_in_dm(self):
        shop = self.service.accounts["shop"]
        shop.update(dm_mode="allowlist", dm_allowlist=[self.b],
                    exclude_chats=[self.a, self.group], group_mode="all", require_mention=False)
        await self.change("enable-a", self.a_lid, True)
        await self.message("a-allowed-dm", self.a)
        await self.message("b-still-allowed-dm", self.b)
        await self.message("a-excluded-in-group", self.a, group="103@g.us", mentions=[self.self_phone])
        await self.message("b-excluded-group", self.b, group=self.group, mentions=[self.self_phone])
        self.assertEqual(shop["exclude_chats"], [self.a, self.group])
        self.assertEqual(self.sends, [("shop", self.a, "Fixture reply"), ("shop", self.b, "Fixture reply")])

    async def test_lookup_can_use_already_learned_account_local_aliases(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        await self.message("learn", self.a_lid, alternative=self.a)
        self.contact_records = [{"id": self.a, "name": "A"}]
        await self.change("disable-a", self.a_lid, False)
        await self.message("disabled-phone", self.a)
        await self.change("enable-a-by-phone", self.a, True)
        await self.message("enabled-lid", self.a_lid)
        self.assertEqual(self.sends, [("shop", self.a_lid, "Fixture reply")] * 2)

    async def test_independent_prepared_changes_merge_latest_policy(self):
        shop = self.service.accounts["shop"]
        shop.update(dm_mode="allowlist", dm_allowlist=[self.a, self.b])
        plans = [await self.service.prepare_operation(turn, {
            "action": "set_dm_reply", "chat": chat, "enabled": False,
        }) for turn, chat in (("disable-a", self.a), ("disable-b", self.b))]
        self.service.configure(["shop"], {"instructions": "Keep this policy edit"}, local=False)
        await asyncio.gather(*(self.service.execute_operation(turn, plan["operation_id"], retry=False)
                               for turn, plan in zip(("disable-a", "disable-b"), plans)))
        await self.message("disabled-a", self.a)
        await self.message("disabled-b", self.b)
        self.assertEqual(self.sends, [])
        self.assertEqual(shop["instructions"], "Keep this policy edit")

    async def test_owner_conversation_stays_silent_after_contact_enable(self):
        with self.assertRaisesRegex(ValueError, "owner command conversation"):
            await self.change("enable-owner", self.owner, True)
        self.assertNotIn("dm_mode", self.service.accounts["shop"])
        await self.message("owner-still-silent", self.owner)
        self.assertEqual(self.sends, [])

    async def test_legacy_command_account_is_an_ordinary_contact_on_another_link(self):
        setup = read_json(self.root / "setup.json")
        write_json(self.root / "setup.json", {**setup, "command_account": self.a.split("@")[0]})
        self.service.accounts["personal"]["exclude_chats"] = [self.a]
        await self.message("default-off", self.a)
        self.assertEqual(self.sends, [])
        await self.change("enable-selected-peer", self.a, True)
        await self.message("allowed-by-linked-account", self.a)
        await self.message("explicitly-excluded-on-other-account", self.a, account="personal")
        await self.message("owner-still-excluded", self.owner)
        self.assertEqual(self.sends, [("shop", self.a, "Fixture reply")])

    async def test_contact_action_requires_exact_dm_and_boolean(self):
        for chat, enabled, error in (
            (self.group, True, "WhatsApp chat ID or an international phone number"),
            ("*", True, "WhatsApp chat ID or an international phone number"),
            (self.a, "false", "Enable or disable"),
        ):
            with self.subTest(chat=chat, enabled=enabled):
                with self.assertRaisesRegex(ValueError, error):
                    await self.service.prepare_operation("invalid", {
                        "action": "set_dm_reply", "chat": chat, "enabled": enabled,
                    })

    async def test_explicit_enable_does_not_override_a_later_allowlist(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        await self.change("enable-a", self.a, True)
        self.service.configure(["shop"], {"dm_mode": "allowlist", "dm_allowlist": [self.b]}, local=False)
        await self.message("a-not-in-allowlist", self.a)
        await self.message("b-in-allowlist", self.b)
        self.assertEqual(self.sends, [("shop", self.b, "Fixture reply")])

    async def test_contact_change_requires_consistent_phone_lid_mapping(self):
        self.service.accounts["shop"]["dm_mode"] = "all"
        await self.message("learn", self.a_lid, alternative=self.a)
        self.contact_records = [{"id": self.a_lid, "phone": self.b, "lid": self.a_lid, "name": "A"}]
        with self.assertRaisesRegex(ValueError, "conflicting phone and LID"):
            await self.change("ambiguous", self.a_lid, False)
        await self.message("a-unchanged", self.a)
        await self.message("b-unchanged", self.b)
        self.assertEqual(self.sends, [
            ("shop", self.a_lid, "Fixture reply"),
            ("shop", self.a, "Fixture reply"),
            ("shop", self.b, "Fixture reply"),
        ])

    async def test_contact_change_stops_if_prepared_alias_resolves_to_a_different_phone(self):
        shop = self.service.accounts["shop"]
        shop["dm_mode"] = "all"
        plan = await self.service.prepare_operation("prepared", {
            "action": "set_dm_reply", "chat": self.a, "enabled": False,
        })
        await self.message("learn-alias-conflict", self.a_lid, alternative=self.b)
        result = await self.service.execute_operation("prepared", plan["operation_id"], retry=False)
        self.assertEqual(result["results"][0]["state"], "invalid")
        self.assertIn("conflicting phone and LID", result["results"][0]["result"]["error"])
        self.assertNotIn("dm_contact_replies", shop)

    async def test_configure_does_not_transfer_a_saved_window_to_a_different_phone(self):
        plan = await self.service.prepare_operation("grant", {
            "action": "set_dm_reply", "chat": self.a, "enabled": True,
            "_command_sent_at": 1000, "duration_seconds": 10800,
        })
        await self.service.execute_operation("grant", plan["operation_id"], retry=False)
        original = read_json(self.root / "accounts.json")
        await self.message("updated-alias", self.a_lid, alternative=self.b)
        with self.assertRaisesRegex(ValueError, "conflicting phone and LID"):
            self.service.configure(["shop"], {"dm_contact_replies": {self.a_lid: True}}, local=True)
        self.assertEqual(read_json(self.root / "accounts.json"), original)

    async def test_first_lid_resolves_before_exclusions_for_dm_and_group(self):
        self.service.accounts["shop"].update(dm_mode="all",group_mode="all",exclude_chats=[self.a])
        self.contact_records.append({"id":"4022@lid","phone":self.owner})
        await self.message("owner", "4022@lid")
        await self.message("excluded-member", self.a_lid, group=self.group, mentions=[self.self_phone])
        await self.message("excluded", self.a_lid)
        await self.message("new", "4023@lid")
        self.assertEqual(self.sends, [("shop","4023@lid","Fixture reply")])

    async def test_later_exclusion_wins_over_window_and_individual_grant(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.change("enable",self.a,True)
        plan = await self.service.prepare_operation("window", {
            "action":"set_dm_reply","enabled":True,"chat":self.b,
            "_command_sent_at":int(time.time())-1,"duration_seconds":3600})
        await self.service.execute_operation("window",plan["operation_id"],retry=False)
        self.service.configure(["shop"], {"exclude_chats":[self.a,self.b]},local=False)
        for chat in (self.a,self.b):
            await self.service.bot.handle_event(dict(event="message",account="shop",chat=chat,
                chat_type="dm",sender=chat,live=True,id=chat,text="Hi",timestamp=time.time()))
        self.assertFalse(self.sends)
        await self.change("reopen",self.b,True)
        await self.message("still-excluded",self.a)
        await self.message("allowed",self.b)
        self.assertEqual(self.sends, [("shop",self.b,"Fixture reply")])

    async def test_add_remove_and_explicit_replace_exclusions_preserve_other_scopes(self):
        self.service.configure(["shop"], {"dm_mode":"all","group_mode":"all","exclude_chats":[self.group]},local=False)
        self.service.configure(["shop"], {"add_exclude_chats":[self.a]},local=False)
        self.service.configure(["shop"], {"dm_mode":"all"},local=False)
        await self.message("forbidden",self.b,group=self.group,mentions=[self.self_phone])
        await self.message("member",self.a,group="103@g.us",mentions=[self.self_phone])
        self.service.configure(["shop"], {"remove_exclude_chats":[self.group]},local=False)
        await self.message("allowed",self.b,group=self.group,mentions=[self.self_phone])
        await self.message("excluded",self.a)
        self.service.configure(["shop"], {"exclude_chats":[self.b]},local=False)
        await self.message("replaced",self.a)
        self.assertEqual([chat for _,chat,_ in self.sends], [self.group,self.a])

    async def test_unsaved_numbers_persist_across_directory_changes_and_restart(self):
        self.contact_records.clear()
        self.service.configure(["shop"], {"dm_mode":"all","group_mode":"all"},local=False)
        plan = await self.service.prepare_operation("disable", {"action":"set_dm_reply",
            "enabled":False,"chats":["+15550100101","+15550100102"]})
        await self.service.execute_operation("disable",plan["operation_id"],retry=False)
        self.service = Service(self.root,self.llm,lambda: True)
        self.addCleanup(self.service.ledger.close)
        self.addCleanup(self.service.bot.close)
        self.service.bridge.call = self.bridge
        self.service.ready["shop"] = {"identity":{"id":self.self_phone}}
        self.contact_records.append({"id":self.a_lid,"phone":self.a,"name":"Edited"})
        await self.message("new-lid",self.a_lid)
        self.contact_records.clear()
        await self.message("removed",self.a)
        await self.message("unsaved",self.b)
        await self.message("member",self.a,group=self.group,mentions=[self.self_phone])
        await self.message("fresh","15550100104@s.whatsapp.net")
        self.assertEqual([chat for _,chat,_ in self.sends], [self.group,"15550100104@s.whatsapp.net"])

    async def test_lid_only_grant_never_moves_with_reassigned_lid(self):
        self.contact_records.clear()
        await self.change("a",self.a_lid,True)
        await self.message("first-owner",self.a_lid,alternative=self.a)
        await self.message("second-owner",self.a_lid,alternative=self.b)
        await self.message("original",self.a)
        self.assertEqual([chat for _,chat,_ in self.sends], [self.a_lid,self.a])

    async def test_incremental_unsaved_dm_exceptions_keep_older_numbers(self):
        self.service.configure(["shop"],{"dm_mode":"all","dm_contact_replies":{self.a:False}},local=True)
        self.service.configure(["shop"],{"dm_contact_replies":{self.b:False}},local=True)
        await self.message("first",self.a)
        await self.message("second",self.b)
        self.assertFalse(self.sends)
