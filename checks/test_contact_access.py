import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "wa_contact_access_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
from wa_contact_access_test.service import Service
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

    async def test_mention_only_group_policy_resolves_group_names(self):
        other_group = "103@g.us"
        settings = self.service.accounts["shop"]
        settings.update(group_mode="allowlist", group_allowlist=[self.group])

        async def groups(action, account):
            self.assertEqual((action, account), ("group_list", "shop"))
            return [{"id": group, "subject": "Grup Proyek"} for group in (self.group, other_group)]

        self.service.bridge.call = groups
        policy = {"require_mention": {self.group: False}}
        proposed = await self.service.prepare_operation("owner-turn", {"action": "configure", "policy": policy})
        self.assertEqual(proposed["accounts"], {"shop": [{"policy": policy}]})
        self.assertEqual(proposed["lookup"], {"shop": {
            "targets": {self.group: "Grup Proyek"}, "ambiguous_names": {self.group: [other_group]},
        }})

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

    async def test_current_owner_request_can_enable_only_the_selected_contact_from_off(self):
        shop = self.service.accounts["shop"]
        shop.update(dm_mode="off", dm_allowlist=[self.b], instructions="Existing instructions.")
        registered, operations = {}, []
        authorized = False

        async def authorize(**kwargs):
            evidence = json.loads(kwargs["input"][0]["text"])
            operations.append(evidence)
            decision = {"decision": "execute", "field": "none"} if authorized else {
                "decision": "mismatch", "field": "target",
            }
            return SimpleNamespace(parsed=decision)

        context = SimpleNamespace(
            profile_name="default", plugin_id="hermes-whatsapp-control",
            llm=SimpleNamespace(acomplete_structured=authorize),
            register_tool=lambda name, toolset, schema, handler, **kw: registered.update(schema=schema, tool=handler),
            register_hook=lambda name, handler: registered.update(hook=handler),
            register_middleware=lambda name, handler: registered.update(middleware=handler),
            register_cli_command=lambda *args: None,
            register_platform=lambda **kwargs: None,
            register_auxiliary_task=lambda *args, **kwargs: None,
        )
        session = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": self.owner,
                   "USER_ID": self.owner, "ACTOR_ID": self.owner, "MESSAGE_ID": "message"}

        async def rpc(root, action, request):
            return await self.service.owner(request["turn"], request["action"], request["args"])

        async def dispatch():
            def call(args):
                return asyncio.create_task(registered["tool"](args, task_id="task"))
            return json.loads(await registered["middleware"](
                "whatsapp_control", {"action": "set_dm_reply", "chat": self.a_lid, "enabled": True}, call,
                turn_id="turn",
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
            self.assertIn("No authenticated owner request", result["error"])
            request = "Aktifkan balasan otomatis WhatsApp untuk A"
            registered["hook"](user_message=request, task_id="task", turn_id="turn", conversation_history=[
                {"role": "user", "content": request, "platform_message_id": "message"},
            ])
            session["ACTOR_ID"] = self.b
            self.assertIn("verified WhatsApp owner DM", (await dispatch())["error"])
            session["ACTOR_ID"] = self.owner
            rejected = await dispatch()
            self.assertIn("error", rejected)
            self.assertEqual((rejected["code"], rejected["field"]), ("operation_mismatch", "target"))
            self.assertEqual(shop["dm_mode"], "off")
            authorized = True
            result = await dispatch()
            self.assertEqual(result["results"][0]["state"], "done")
            self.assertIn("set_dm_reply", registered["schema"]["parameters"]["properties"]["action"]["enum"])

        self.assertEqual(len(operations), 2)
        evidence = operations[-1]
        self.assertEqual(evidence["current_owner_request"], request)
        operation = evidence["operation"]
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
        await self.message("same-contact-group", self.a, group=self.group)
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
        await self.message("group-remains-active", self.a, group=self.group)
        self.assertEqual(self.sends, [("shop", self.group, "Fixture reply")])

    async def test_enable_overrides_legacy_exclusion_only_in_dm(self):
        shop = self.service.accounts["shop"]
        shop.update(dm_mode="allowlist", dm_allowlist=[self.b],
                    exclude_chats=[self.a, self.group], group_mode="all", require_mention=False)
        await self.change("enable-a", self.a_lid, True)
        await self.message("a-allowed-dm", self.a)
        await self.message("b-still-allowed-dm", self.b)
        await self.message("a-excluded-in-group", self.a, group="103@g.us")
        await self.message("b-excluded-group", self.b, group=self.group)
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
