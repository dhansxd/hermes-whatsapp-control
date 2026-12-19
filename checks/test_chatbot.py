import asyncio
from base64 import b64decode
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "wa_chatbot_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
from wa_chatbot_test.chatbot import Chatbot
from wa_chatbot_test.settings import policy_patch


_PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ+0AAAAASUVORK5CYII="
)
_OPUS = b64decode(
    "T2dnUwACAAAAAAAAAACE1o34AAAAAP4Cp1gBE09wdXNIZWFkAQE4AYC7AAAAAABPZ2dTAAAAAAAAAAAAAITWjfgBAAAABMu8rQE8"
    "T3B1c1RhZ3MMAAAATGF2ZjYzLjEuMTAyAQAAABwAAABlbmNvZGVyPUxhdmM2My4xLjEwMiBsaWJvcHVzT2dnUwAEeAwAAAAA"
    "AACE1o34AgAAAGAIrhsEAwMDA/j//vj//vj//vj//g=="
)


class FakeLlm:
    def __init__(self):
        self.calls = []
        self.reply = "Got it."
        self.action = "reply"
        self.started = None
        self.finish = None
        self.reject_image = False

    async def acomplete_structured(self, **kwargs):
        self.calls.append(kwargs)
        if self.reject_image and len(kwargs["input"]) > 1:
            raise ValueError("Synthetic text-only model")
        if self.started is not None:
            self.started.set()
            await self.finish.wait()
        return SimpleNamespace(parsed={"action": self.action, "text": self.reply})


class ChatbotTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.media_root = self.directory / "media"
        self.media_root.mkdir()
        self.now = 1000.0
        self.active = True
        self.downloaded = []
        self.sent = []
        self.model = FakeLlm()
        self.settings = {
            "shop": {"dm_mode": "allowlist", "dm_allowlist": ["62811"], "history_limit": 2},
            "personal": {"dm_mode": "all", "history_limit": 2},
        }
        self.bot = self.create_bot()
        self.addCleanup(lambda: self.bot.close())

    def create_bot(self):
        return Chatbot(self.directory / "chatbot.sqlite", self.model, self.transport, self.settings.get,
                       lambda: self.active, media_root=self.media_root,
                       now=lambda: self.now)

    async def transport(self, op, account, args):
        if op == "download_media":
            kind = "image" if args["id"].startswith("image") else "voice"
            path = self.media_root / args["id"]
            path.write_bytes(_PNG if kind == "image" else _OPUS)
            self.downloaded.append(path)
            return {"path": str(path), "type": kind}
        self.assertEqual(op, "send_text")
        content = args["text"]
        self.sent.append((op, account, args, content))
        return {"message_id": args["message_id"]}

    def event(self, identifier, **changes):
        return {
            "event": "message", "account": "shop", "chat": "99411@lid", "chat_type": "dm",
            "id": identifier, "sender": "99411@lid", "sender_alt": "62811@s.whatsapp.net",
            "self_ids": ["62822@s.whatsapp.net", "99322@lid"], "text": "Halo",
            "live": True, "from_me": False, "timestamp": self.now, **changes,
        }

    def input_text(self, index=-1):
        return json.loads(self.model.calls[index]["input"][0]["text"])

    async def test_filters_replay_unlisted_sender_and_outbound_echo_on_another_account(self):
        incoming = self.event("initial")
        await asyncio.gather(self.bot.handle_event(incoming), self.bot.handle_event(incoming))
        outgoing = self.sent[0][2]["message_id"]
        for suppressed in (
            self.event(outgoing, account="personal"), self.event("sync", live=False),
            self.event("self", from_me=True), self.event("unlisted", sender_alt="62899@s.whatsapp.net"),
        ):
            await self.bot.handle_event(suppressed)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.model.calls), 1)

    async def test_known_lid_only_sender_matches_phone_policy_for_its_account(self):
        await self.bot.handle_event(self.event("learn"))
        await self.bot.handle_event(self.event("allowlisted-lid", sender_alt=None))
        self.assertEqual(len(self.sent), 2)

        self.settings["shop"].update(dm_mode="all", exclude_chats=["62811"])
        await self.bot.handle_event(self.event("excluded-lid", sender_alt=None))
        await self.bot.handle_event(self.event("eligible-other-account", sender_alt=None, account="personal"))
        self.assertEqual([account for _, account, _, _ in self.sent], ["shop", "shop", "personal"])

    async def test_excluded_phone_mapping_is_recorded_before_lid_only_delivery(self):
        self.settings["shop"].update(dm_mode="all", exclude_chats=["62811"])
        await self.bot.handle_event(self.event("excluded-anchor"))
        await self.bot.handle_event(self.event("excluded-lid", sender_alt=None))
        self.assertFalse(self.model.calls)

    async def test_linking_verified_alias_preserves_known_request_and_recent_history(self):
        self.settings["shop"]["dm_mode"] = "all"
        await self.bot.handle_event(self.event("id", text="First message", sender_alt=None))
        await self.bot.handle_event(self.event("id", text="First message"))
        self.assertEqual(len(self.sent), 1)

        await self.bot.handle_event(self.event("other", text="Next message"))
        self.assertEqual(self.input_text()["prior_turns"], [
            {"role": "user", "text": "First message"}, {"role": "assistant", "text": "Got it."},
        ])

    async def test_group_uses_actual_mentions_even_with_legacy_override(self):
        self.settings["shop"].update(group_mode="allowlist", group_allowlist=["101@g.us", "202@g.us"],
                                     require_mention={"202@g.us": False})
        for identifier, chat, mentions in (
            ("text-only", "101@g.us", []), ("actual", "101@g.us", ["99322:9@lid"]),
            ("unrestricted", "202@g.us", []), ("unlisted", "303@g.us", ["99322@lid"]),
        ):
            await self.bot.handle_event(self.event(identifier, chat_type="group", chat=chat,
                                                   mentions=mentions, text="@62822 Halo"))
        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], ["101@g.us"])

    async def test_group_window_limits_replies_to_one_group_for_two_hours(self):
        group = "101@g.us"
        starts_at, ends_at = 1010, 1010 + 2 * 3600
        self.settings["shop"].update(group_mode="off", require_mention={group: False},
                                     reply_schedules={group: {"active": {
                                         "starts_at": starts_at, "ends_at": ends_at,
                                     }}})
        self.settings["personal"]["require_mention"] = False

        async def message(identifier, **changes):
            event = {"chat_type": "group", "chat": group, "mentions": ["99322@lid"], **changes}
            await self.bot.handle_event(self.event(identifier, **event))

        await message("before-start")
        self.now = starts_at
        await message("old-message", timestamp=starts_at - 1)
        await message("missing-time", timestamp=None)
        await message("other-group", chat="202@g.us")
        await message("other-account", account="personal")
        for index in range(3):
            await message(f"inside-window-{index}")
        self.bot.close()
        self.bot = self.create_bot()
        self.now = ends_at - 1
        await message("last-second")
        self.now = ends_at
        await message("expired", timestamp=ends_at - 1)

        self.assertEqual([(account, data["chat"]) for _, account, data, _ in self.sent],
                         [("shop", group)] * 4)
        self.assertEqual(len(self.model.calls), 4)

    async def test_group_window_retains_mentions_exclusions_and_group_pause(self):
        group = "101@g.us"
        self.settings["shop"].update(group_mode="off", exclude_chats=["62899"],
                                     reply_schedules={group: {"active": {"starts_at": 990, "ends_at": 2000}}})
        await self.bot.handle_event(self.event("without-mention", chat=group, chat_type="group"))
        for identifier, changes in (
            ("excluded", {"sender": "62899@s.whatsapp.net", "sender_alt": None}),
            ("allowed", {}),
        ):
            await self.bot.handle_event(self.event(identifier, chat=group, chat_type="group",
                                                   mentions=["99322@lid"], **changes))
        self.bot.pause("shop", group, 20)
        await self.bot.handle_event(self.event("paused", chat=group, chat_type="group",
                                               mentions=["99322@lid"]))
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(len(self.sent), 1)

    async def test_expired_or_paused_group_rule_overrides_persistent_allowance(self):
        group = "101@g.us"
        rules = {group: {"active": {"starts_at": 990, "ends_at": 1001}}}
        self.settings["shop"].update(group_mode="all", require_mention=False, reply_schedules=rules)
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        pending = asyncio.create_task(self.bot.handle_event(self.event("during-model", chat=group, chat_type="group", mentions=["99322@lid"])))
        await asyncio.wait_for(self.model.started.wait(), timeout=2)
        self.now = 1001
        self.model.finish.set()
        await pending
        await self.bot.handle_event(self.event("expired", chat=group, chat_type="group", mentions=["99322@lid"]))
        rules[group] = {"pause": {"starts_at": 1001, "ends_at": None}}
        await self.bot.handle_event(self.event("muted", chat=group, chat_type="group", mentions=["99322@lid"]))
        await self.bot.handle_event(self.event("other-group", chat="202@g.us", chat_type="group", mentions=["99322@lid"]))

        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], ["202@g.us"])
        self.assertEqual(len(self.model.calls), 2)

    async def test_chat_schedule_overrides_group_scope_and_does_not_change_dm_schedule(self):
        group, other_group = "101@g.us", "202@g.us"
        self.settings["shop"] = {"require_mention": False, "reply_schedules": {
            "dm": {"active": {"starts_at": 990, "ends_at": 1040}},
            "group": {"active": {"starts_at": 1010, "ends_at": 1030}},
            group: {"active": {"starts_at": 1020, "ends_at": 1040}},
        }}
        for stamp, chat in (
            (1000, other_group), (1010, other_group), (1010, group), (1020, group),
            (1030, other_group), (1030, group),
        ):
            self.now = stamp
            await self.bot.handle_event(self.event(f"{stamp}-{chat}", chat=chat, chat_type="group", mentions=["99322@lid"]))
        await self.bot.handle_event(self.event("dm-follows-its-own-schedule"))
        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], [other_group, group, group, "99411@lid"])

    async def test_scheduled_mute_blocks_pending_and_delayed_messages_from_any_scope(self):
        group = "101@g.us"
        pause = {"starts_at": 1010, "ends_at": 1020}
        self.settings["shop"] = {"dm_mode": "all", "group_mode": "all",
                                 "require_mention": False, "reply_schedules": {
            "group": {"pause": pause},
            "dm": {"pause": pause},
            group: {"active": {"starts_at": 990, "ends_at": 1040}},
        }}
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        pending = asyncio.create_task(self.bot.handle_event(self.event("pending", chat=group, chat_type="group", mentions=["99322@lid"])))
        try:
            await asyncio.wait_for(self.model.started.wait(), timeout=2)
            self.now = 1010
        finally:
            self.model.finish.set()
            await pending
        await self.bot.handle_event(self.event("mute-dm"))
        self.now = 1020
        await self.bot.handle_event(self.event("delayed", timestamp=1015, chat=group, chat_type="group", mentions=["99322@lid"]))
        await self.bot.handle_event(self.event("fresh-group", chat=group, chat_type="group", mentions=["99322@lid"]))
        await self.bot.handle_event(self.event("fresh-dm"))

        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], [group, "99411@lid"])
        self.assertEqual(len(self.model.calls), 3)

    async def test_scheduled_dm_alias_is_not_transferred_when_lid_changes_owner(self):
        phone, lid, other_phone = "62811@s.whatsapp.net", "99411@lid", "85711@s.whatsapp.net"
        rule = {"active": {"starts_at": 990, "ends_at": 1040}, "contact": phone}
        self.settings["shop"] = {"reply_schedules": {phone: rule, lid: rule}}
        await self.bot.handle_event(self.event("linked"))
        await self.bot.handle_event(self.event("alias-only", sender_alt=None))
        await self.bot.handle_event(self.event("reassigned", sender_alt=other_phone))
        await self.bot.handle_event(self.event("reassigned-alias-only", sender_alt=None))

        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], [lid, lid])

    async def test_broad_dm_schedule_preserves_explicit_contact_disable_for_phone_and_lid(self):
        phone, other_phone = "62811@s.whatsapp.net", "85711@s.whatsapp.net"
        self.settings["shop"] = {"dm_contact_replies": {phone: False}, "reply_schedules": {
            "dm": {"active": {"starts_at": 990, "ends_at": 1040}},
        }}
        await self.bot.handle_event(self.event("disabled-with-phone"))
        await self.bot.handle_event(self.event("disabled-with-known-lid", sender_alt=None))
        await self.bot.handle_event(
            self.event("other-contact", chat=other_phone, sender=other_phone, sender_alt=None)
        )

        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], [other_phone])
        self.assertEqual(len(self.model.calls), 1)

    async def test_explicit_dm_schedule_enables_disabled_contact_only_inside_its_own_window(self):
        phone = "62811@s.whatsapp.net"
        self.settings["shop"] = {"dm_contact_replies": {phone: False}, "reply_schedules": {
            "dm": {"active": {"starts_at": 990, "ends_at": 1040}},
            phone: {"active": {"starts_at": 1001, "ends_at": 1010}},
        }}
        await self.bot.handle_event(self.event("before-selected-window"))
        self.now = 1001
        await self.bot.handle_event(self.event("inside-selected-window", sender_alt=None))
        self.now = 1010
        await self.bot.handle_event(self.event("after-selected-window", sender_alt=None))

        self.assertEqual([data["chat"] for _, _, data, _ in self.sent], ["99411@lid"])
        self.assertEqual(len(self.model.calls), 1)

    async def test_window_uses_send_and_delivery_time_for_one_contact(self):
        self.settings["shop"].update(dm_mode="all", dm_reply_windows={
            "62811@s.whatsapp.net": {"starts_at": 1010, "ends_at": 1020},
        })
        await self.bot.handle_event(self.event("too-soon"))
        self.now = 1010
        await self.bot.handle_event(self.event("late-delivery", timestamp=1009))
        await self.bot.handle_event(self.event("missing-time", timestamp=None))
        await self.bot.handle_event(self.event("first", sender_alt=None))
        self.now = 1019
        await self.bot.handle_event(self.event("last"))
        self.now = 1020
        await self.bot.handle_event(self.event("expired", timestamp=1019))
        await self.bot.handle_event(self.event("other", chat="800@lid", sender="800@lid", sender_alt=None))
        await self.bot.handle_event(self.event("different-account", account="personal"))
        self.assertEqual([data["chat"] for _, _, data, _ in self.sent],
                         ["99411@lid", "99411@lid", "800@lid", "99411@lid"])
        self.assertEqual(len(self.model.calls), 4)

    async def test_window_allows_only_its_contact_when_off_and_keeps_handoff(self):
        self.settings["shop"] = {"dm_reply_windows": {
            "62811@s.whatsapp.net": {"starts_at": 1000, "ends_at": None},
        }}
        await self.bot.handle_event(self.event("phone-and-lid"))
        self.now += 86400
        await self.bot.handle_event(self.event("lid-only", sender_alt=None))
        await self.bot.handle_event(self.event("other", chat="800@lid", sender="800@lid", sender_alt=None))
        self.bot.handle_manual_reply(self.event("manual", from_me=True, manual_outbound=True))
        await self.bot.handle_event(self.event("paused"))
        self.bot.resume("shop", "62811")
        self.settings["shop"]["_owner_exclusions"] = ["62811"]
        await self.bot.handle_event(self.event("protected", sender_alt=None))
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(self.model.calls), 2)

    async def test_window_expiry_during_generation_discards_reply(self):
        self.settings["shop"]["dm_reply_windows"] = {
            "62811@s.whatsapp.net": {"starts_at": 990, "ends_at": 1001},
        }
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        pending = asyncio.create_task(self.bot.handle_event(self.event("during-model")))
        await asyncio.wait_for(self.model.started.wait(), timeout=2)
        self.now = 1001
        self.model.finish.set()
        await pending
        self.assertFalse(self.sent)

    async def test_lid_reassignment_cannot_transfer_a_contact_window(self):
        for account, has_phone in (("shop", True), ("personal", False)):
            with self.subTest(account=account):
                phone, lid, new_phone = "62811@s.whatsapp.net", "99411@lid", "85711@s.whatsapp.net"
                rule = {"starts_at": 1000, "ends_at": None}
                windows = {lid: rule}
                if has_phone:
                    rule["contact"] = phone
                    windows[phone] = rule
                self.settings[account] = {"dm_reply_windows": windows}
                before = len(self.sent)
                await self.bot.handle_event(self.event("old-owner", account=account))
                await self.bot.handle_event(self.event("new-owner", account=account, sender_alt=new_phone))
                self.bot.close()
                self.bot = self.create_bot()
                await self.bot.handle_event(self.event("replayed-alias", account=account, sender_alt=None))
                self.assertEqual(len(self.sent), before + 1)
                replacement = {"starts_at": 1000, "ends_at": None, "contact": new_phone}
                self.settings[account]["dm_reply_windows"] = {lid: replacement, new_phone: replacement}
                await self.bot.handle_event(self.event("explicit-new-owner", account=account, sender_alt=None))
                self.assertEqual(len(self.sent), before + 2)

    async def test_default_memory_counts_twenty_messages_and_preserves_explicit_zero(self):
        del self.settings["shop"]["history_limit"]
        for index in range(12):
            await self.bot.handle_event(self.event(str(index), text=str(index)))
        self.assertEqual(self.input_text()["prior_turns"], [
            entry for index in range(1, 11)
            for entry in ({"role": "user", "text": str(index)}, {"role": "assistant", "text": "Got it."})
        ])
        self.settings["personal"]["history_limit"] = 0
        await self.bot.handle_event(self.event("other-1", account="personal"))
        await self.bot.handle_event(self.event("other-2", account="personal"))
        self.assertEqual(self.input_text()["prior_turns"], [])

    async def test_completion_has_no_tools_and_uses_only_scoped_bounded_history(self):
        self.settings["shop"].update(history_limit=1, instructions="Reply in Indonesian.")
        await self.bot.handle_event(self.event("first", text="First DM"))
        await self.bot.handle_event(self.event("second", text="Second DM"))
        await self.bot.handle_event(self.event("other", account="personal"))
        self.assertEqual(self.input_text(0), {"prior_turns": [], "current_message": "First DM"})
        self.assertEqual(self.input_text(1)["prior_turns"], [{"role": "assistant", "text": "Got it."}])
        self.assertEqual(self.input_text(2)["prior_turns"], [])
        self.assertEqual(self.model.calls[0]["system_prompt"], "Reply in Indonesian.")
        self.assertEqual({call["task"] for call in self.model.calls}, {"whatsapp_control_chatbot"})
        self.assertNotIn("tools", self.model.calls[0])
        self.assertNotIn("messages", self.model.calls[0])
        self.bot.trim_history("shop", 0)
        await self.bot.handle_event(self.event("trimmed"))
        self.assertEqual(self.input_text()["prior_turns"], [])

    async def test_semantic_handoff_persists_and_discards_queued_replies(self):
        self.settings["shop"]["handoff_seconds"] = 60
        self.model.action, self.model.reply = "handoff", ""
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        first = asyncio.create_task(self.bot.handle_event(self.event("request", text="Bisa sama admin aslinya?")))
        await self.model.started.wait()
        queued = asyncio.create_task(self.bot.handle_event(self.event("during-model")))
        await asyncio.sleep(0)
        self.model.finish.set()
        await asyncio.gather(first, queued)
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 1060)
        self.assertEqual(len(self.model.calls), 1)
        self.assertFalse(self.sent)

        self.bot.close()
        self.bot = self.create_bot()
        self.model.action, self.model.reply = "reply", "Halo lagi."
        await self.bot.handle_event(self.event("after-restart"))
        self.now = 1070
        await self.bot.handle_event(self.event("backlog", timestamp=1059))
        self.assertFalse(self.sent)
        await self.bot.handle_event(self.event("fresh"))
        self.assertEqual([content for _, _, _, content in self.sent], ["Halo lagi."])

    async def test_handoff_resumes_with_the_latest_agreement_and_no_replay(self):
        self.settings["shop"].update(dm_mode="all", handoffs={"dm": {"seconds": "until_resumed"}})
        self.model.reply = "Rp15 juta."
        await self.bot.handle_event(self.event("quote", text="Berapa?"))
        self.model.action, self.model.reply = "handoff", "Saya berhenti dulu, Kak."
        request = self.event("request", text="Bisa bicara dengan admin?")
        await asyncio.gather(self.bot.handle_event(request), self.bot.handle_event(request))
        self.assertEqual([text for *_, text in self.sent], ["Rp15 juta.", "Saya berhenti dulu, Kak."])
        self.now += 1
        offer = self.event("offer", text="Bisa kurang?")
        await self.bot.handle_event(offer)
        self.now += 1
        agreement = self.event("deal", from_me=True, manual_outbound=True, text="Deal Rp14,5 juta.")
        self.bot.handle_manual_reply(agreement)
        self.bot.handle_manual_reply(agreement)
        self.bot.close()
        self.bot = self.create_bot()
        self.model.action, self.model.reply = "reply", "Ya."
        self.now += 86400
        await self.bot.handle_event(request)
        await self.bot.handle_event(self.event("still-paused", text="", media={"view_once": True}))
        self.assertGreater(self.bot.paused_until("shop", "+62811"), self.now)
        await self.bot.handle_event(self.event("other", chat="62812@s.whatsapp.net",
                                              sender="62812@s.whatsapp.net", sender_alt=None))
        self.assertEqual(self.input_text()["prior_turns"], [])
        self.bot.resume("shop", "+62811")
        await self.bot.handle_event(offer)
        await self.bot.handle_event(self.event("delayed", timestamp=self.now - 1))
        self.now += 1
        await self.bot.handle_event(self.event("fresh", text="Jadi segitu ya?"))
        self.assertEqual(len(self.model.calls), 4)
        self.assertEqual(self.input_text(), {"current_message": "Jadi segitu ya?", "prior_turns": [
            {"role": "user", "text": "Bisa kurang?"}, {"role": "human", "text": "Deal Rp14,5 juta."},
        ]})

    async def test_handoff_manual_interrupt_keeps_zero_history_and_manual_duration(self):
        self.settings["shop"].update(history_limit=0, handoffs={"dm": {"seconds": 30, "manual_pause_seconds": 75}})
        self.model.action, self.model.reply = "handoff", "Closing"
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        pending = asyncio.create_task(self.bot.handle_event(self.event("request")))
        await self.model.started.wait()
        self.bot.handle_manual_reply(self.event("owner", from_me=True, manual_outbound=True))
        self.model.finish.set()
        await pending
        self.assertEqual(self.sent, [])
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 1075)
        await self.bot.handle_event(self.event("paused"))
        self.now = 1075
        self.settings["shop"]["history_limit"] = 5
        self.model.action = "reply"
        await self.bot.handle_event(self.event("new"))
        self.assertEqual(self.input_text()["prior_turns"], [])

    async def test_handoff_failed_closing_persists_pause_before_delivery(self):
        self.settings["shop"]["handoffs"] = {"dm": {"seconds": 90}}
        self.model.action, self.model.reply = "handoff", "Saya jeda dulu."

        async def offline(op, account, args):
            self.assertEqual(self.bot.paused_until(account, args["chat"]), 1090)
            raise RuntimeError("offline")

        self.bot._transport = offline
        request = self.event("request", text="Admin asli, dong")
        with self.assertRaisesRegex(RuntimeError, "offline"):
            await self.bot.handle_event(request)
        self.bot.close()
        self.bot = self.create_bot()
        self.now = 1100
        await self.bot.handle_event(request)
        self.model.action = "reply"
        await self.bot.handle_event(self.event("fresh"))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.input_text()["prior_turns"], [{"role": "user", "text": "Admin asli, dong"}])

    async def test_owner_pause_or_disable_during_model_cancels_reply(self):
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        pending = asyncio.create_task(self.bot.handle_event(self.event("pause")))
        await self.model.started.wait()
        self.bot.pause("shop", "99411@lid", 20)
        self.bot.resume("shop", "99411@lid")
        self.model.finish.set()
        await pending
        self.model.started.clear()
        self.model.finish.clear()
        pending = asyncio.create_task(self.bot.handle_event(self.event("disable")))
        await self.model.started.wait()
        self.active = False
        self.model.finish.set()
        await pending
        self.assertFalse(self.sent)

    async def test_manual_outbound_pauses_only_its_dm_even_during_model_generation(self):
        self.model.started, self.model.finish = asyncio.Event(), asyncio.Event()
        pending = asyncio.create_task(self.bot.handle_event(self.event("incoming")))
        await self.model.started.wait()
        manual = self.event("owner-first", from_me=True, manual_outbound=True)
        try:
            self.bot.handle_manual_reply(manual)
        finally:
            self.model.finish.set()
            await pending
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 2800)
        self.assertEqual(self.sent, [])

        self.now = 1100
        self.bot.handle_manual_reply(manual)
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 2800)
        self.bot.handle_manual_reply(self.event("owner-second", from_me=True, manual_outbound=True))
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 2900)

        self.bot.close()
        self.bot = self.create_bot()
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 2900)
        await self.bot.handle_event(self.event("blocked"))
        await self.bot.handle_event(self.event("other-account", account="personal"))
        self.settings["shop"]["dm_allowlist"].append("62899")
        await self.bot.handle_event(self.event("other-contact", chat="62899@s.whatsapp.net",
                                              sender="62899@s.whatsapp.net", sender_alt=""))
        self.assertEqual([account for _, account, _, _ in self.sent], ["personal", "shop"])
        self.assertEqual(self.sent[-1][2]["chat"], "62899@s.whatsapp.net")

        self.now = 2900
        await self.bot.handle_event(self.event("old-customer-message", timestamp=2899))
        await self.bot.handle_event(self.event("fresh-customer-message"))
        self.assertEqual([account for _, account, _, _ in self.sent], ["personal", "shop", "shop"])

    async def test_handoff_requires_new_manual_dm_and_skips_own_echo_and_excluded_chat(self):
        await self.bot.handle_event(self.event("initial"))
        outgoing = self.sent[0][2]["message_id"]
        self.now = 3000
        for event in (
            self.event(outgoing, from_me=True, manual_outbound=True),
            self.event("api-echo", from_me=True),
            self.event("old-echo", from_me=True, manual_outbound=True, live=False),
            self.event("stale-manual", from_me=True, manual_outbound=True, timestamp=1),
            self.event("malformed-time", from_me=True, manual_outbound=True, timestamp="now"),
            self.event("group-manual", from_me=True, manual_outbound=True,
                       chat="12036300000@g.us", chat_type="group"),
            self.event("self", from_me=True, manual_outbound=True,
                       chat="62822@s.whatsapp.net", sender="62822@s.whatsapp.net", sender_alt=""),
        ):
            self.bot.handle_manual_reply(event)
        self.settings["shop"]["_owner_exclusions"] = ["62811"]
        self.bot.handle_manual_reply(self.event("owner-dm", from_me=True, manual_outbound=True))
        self.assertEqual(self.bot.active_pauses("shop"), {})
        self.assertEqual(len(self.sent), 1)

    async def test_upgrade_keeps_existing_pause_and_records_resume(self):
        self.bot.close()
        path = self.directory / "chatbot.sqlite"
        with closing(sqlite3.connect(path)) as legacy, legacy:
            # Recreate the original four-column schema including its positional insert.
            if "requested" in {row[1] for row in legacy.execute("PRAGMA table_info(pauses)")}:
                legacy.execute("ALTER TABLE pauses DROP COLUMN requested")
            legacy.execute("ALTER TABLE pauses DROP COLUMN changed_at")
            legacy.execute("ALTER TABLE pauses DROP COLUMN resumed_at")
            legacy.execute("INSERT INTO pauses VALUES (?, ?, ?, ?)",
                           ("shop", "62811@s.whatsapp.net", 1200, 3))
        self.bot = self.create_bot()
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 1200)
        self.bot.resume("shop", "+62811")
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 0)
        await self.bot.handle_event(self.event("after-upgrade"))
        self.assertEqual(len(self.sent), 1)

    async def test_delayed_manual_event_cannot_reverse_an_explicit_resume(self):
        self.now = 1010
        self.bot.resume("shop", "99411@lid")
        self.bot.close()
        self.bot = self.create_bot()
        self.bot.handle_manual_reply(self.event("delayed", from_me=True, manual_outbound=True, timestamp=1005))
        self.assertEqual(self.bot.active_pauses("shop"), {})
        self.now = 1011
        self.bot.handle_manual_reply(self.event("after-resume", from_me=True, manual_outbound=True))
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 2811)

    async def test_learning_dm_alias_keeps_a_newer_resume(self):
        self.bot.handle_manual_reply(self.event("manual-lid", from_me=True, manual_outbound=True, sender_alt=""))
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 2800)
        self.now = 1005
        self.bot.resume("shop", "+62811")
        self.now = 1006
        await self.bot.handle_event(self.event("first-phone-mapping"))
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 0)
        self.assertEqual(len(self.sent), 1)

    async def test_learning_dm_alias_preserves_a_pause_newer_than_resume(self):
        self.bot.resume("shop", "+62811")
        self.now = 1005
        self.bot.handle_manual_reply(self.event("manual-lid", from_me=True, manual_outbound=True, sender_alt=""))
        self.now = 1006
        await self.bot.handle_event(self.event("first-phone-mapping"))
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 2805)
        self.assertFalse(self.sent)

    async def test_handoff_and_manual_resume_resolve_both_dm_addresses(self):
        self.bot.pause("shop", "99411@lid", 60)
        await self.bot.handle_event(self.event("first-address-match"))
        self.assertEqual(self.bot.paused_until("shop", "+62811"), 1060)
        self.assertFalse(self.sent)
        self.bot.resume("shop", "+62811")
        self.assertEqual(self.bot.paused_until("shop", "99411@lid"), 0)
        self.now += 1
        await self.bot.handle_event(self.event("after-resume"))
        self.assertEqual(len(self.sent), 1)

    async def test_active_pause_lookup_and_extension_use_resolved_chat_and_existing_expiry(self):
        self.bot.pause("shop", "99411@lid", 60)
        await self.bot.handle_event(self.event("register-alias"))
        self.bot.pause("personal", "99510@lid", 120)
        self.now += 20
        self.assertEqual(self.bot.extend_pause("shop", "99411@lid", 15), 1075)
        self.assertEqual(self.bot.active_pauses("shop"), {"62811@s.whatsapp.net": 1075})
        self.assertEqual(self.bot.active_pauses("personal"), {"99510@lid": 1120})
        self.now = 1075
        self.assertEqual(self.bot.active_pauses("shop"), {})

    async def test_image_and_view_once_handling(self):
        self.settings["shop"]["image_enabled"] = True
        await self.bot.handle_event(self.event("view-once", media={"type": "image", "view_once": True}))
        self.assertFalse(self.downloaded)
        self.assertFalse(self.model.calls)
        await self.bot.handle_event(self.event("image", text="", media={"type": "image"}))
        self.assertEqual(self.model.calls[-1]["input"][1], {"type": "image", "data": _PNG, "mime_type": "image/png"})
        self.assertFalse(self.downloaded[-1].exists())
        self.assertEqual(len(self.sent), 1)

    async def test_persona_survives_image_fallback(self):
        self.settings["shop"].update(image_enabled=True, personas={
            "62811@s.whatsapp.net": {"instructions": "Pakai bahasa Jawa."},
        })
        self.model.reject_image = True
        await self.bot.handle_event(self.event("image-persona", media={"type": "image"}))
        self.assertEqual([call["system_prompt"] for call in self.model.calls], ["Pakai bahasa Jawa."] * 2)
        self.assertIn("Do not infer", self.model.calls[-1]["instructions"])

    async def test_image_fallback_uses_the_same_chatbot_task(self):
        self.settings["shop"]["image_enabled"] = True
        self.model.reject_image = True
        await self.bot.handle_event(self.event("image-fallback", media={"type": "image"}))
        self.assertEqual([call["task"] for call in self.model.calls], ["whatsapp_control_chatbot"] * 2)
        self.assertEqual([len(call["input"]) for call in self.model.calls], [2, 1])
        self.assertEqual(len(self.sent), 1)

    async def test_quoted_image_passes_current_question_or_reports_unavailable(self):
        self.settings["shop"]["image_enabled"] = True
        await self.bot.handle_event(self.event("image-quote", text="Berapa barang di foto?",
                                               media={"type": "image", "quoted": True}))
        self.assertEqual(self.input_text()["current_message"], "Berapa barang di foto?")
        self.assertEqual(self.model.calls[-1]["input"][1]["data"], _PNG)
        self.assertFalse(self.downloaded[-1].exists())
        await self.bot.handle_event(self.event("image-missing", text="Ini apa?",
                                               media={"type": "image", "quoted": True, "unavailable": True}))
        self.assertEqual(len(self.downloaded), 1)
        self.assertEqual(len(self.model.calls[-1]["input"]), 1)
        self.assertIn("Do not infer", self.model.calls[-1]["instructions"])

    def configure_voice(self):
        self.settings["shop"]["stt_command"] = [
            sys.executable, "-c", "print('Tolong jawab pesan suara ini.')", "{input_path}",
        ]

    async def test_guest_reply_is_text_even_with_old_voice_settings(self):
        self.settings["shop"].update(reply_mode="voice", tts_command=["not-a-real-tts-command"])
        self.settings["personal"]["reply_mode"] = "voice"
        await self.bot.handle_event(self.event("legacy-voice"))
        await self.bot.handle_event(self.event("legacy-native-voice", account="personal"))
        self.assertEqual([message[0] for message in self.sent], ["send_text", "send_text"])

    async def test_voice_enable_can_change_without_editing_local_commands(self):
        self.configure_voice()
        self.settings["shop"].update(policy_patch({"voice_enabled": False}))
        await self.bot.handle_event(self.event("voice-disabled", text="", media={"type": "voice"}))
        self.assertFalse(self.downloaded)
        self.assertFalse(self.model.calls)
        self.settings["shop"].update(policy_patch({"voice_enabled": True}))
        await self.bot.handle_event(self.event("voice-enabled", text="", media={"type": "voice"}))
        self.assertEqual(self.input_text()["current_message"], "Tolong jawab pesan suara ini.")
        self.assertEqual(self.sent[-1][0], "send_text")
        self.assertEqual(list(self.media_root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
