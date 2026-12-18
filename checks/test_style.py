import json
import time
import unittest

from control_fixture import ControlFixture
from style import describe_style


class WritingStyleTest(unittest.TestCase):
    def test_style_is_measured_only_on_selected_messages_and_never_copies_private_text(self):
        rows = [
            {"id": "old", "timestamp": 10, "text": "Sista!"},
            {"id": "a", "timestamp": 110, "text": "Nggih Mas, niki unit rahasia 100jt 🙏"},
            {"id": "b", "timestamp": 115, "text": "mboten, blm ana wkwk"},
            {"id": "b", "timestamp": 115, "text": "duplicate"},
            {"id": "c", "timestamp": 215, "text": "mas apa kabar?"},
        ]
        profile = describe_style(rows, 100, 300)
        self.assertEqual(profile["sample_count"], 3)
        self.assertEqual([profile["first_at"], profile["last_at"]], [110, 215])
        self.assertEqual(profile["short_gaps"], 1)
        self.assertEqual(profile["with_emoji"], 1)
        self.assertEqual(profile["question_endings"], 1)
        for cue in ("mas", "nggih", "blm", "wkwk"):
            self.assertIn(cue, profile["instructions"].lower())
        for private in ("sista", "rahasia", "100jt", "duplicate"):
            self.assertNotIn(private, json.dumps(profile).lower())

    def test_style_with_no_usable_history_has_no_fabricated_instruction(self):
        report = describe_style([{"id":"x", "timestamp": 0, "text":"test"}], 0, 2)
        self.assertEqual(report["sample_count"], 0)
        self.assertIsNone(report["instructions"])


class StyleScopeTest(ControlFixture):
    async def transport(self, op, account, args=None):
        if op == "style_samples":
            self.assertIn(self.a, args["chats"])
            self.assertIn(self.lid, args["chats"])
            return [{"chat": self.lid, "id": "first", "timestamp": time.time() - 10,
                     "text": "Nggih Mas! Nomor pribadi 12345"}]
        return await super().transport(op, account, args)

    async def test_style_analysis_is_preview_only_with_boundaries_and_owner_override(self):
        preview = await self.call("learn_style", chat=self.a, days=30)
        self.assertEqual(preview[self.a]["sample_count"], 1)
        self.assertNotIn("12345", str(preview))
        self.assertFalse(self.service.accounts["shop"])
        await self.call("set_style", chats=[self.a, self.group], instructions=preview[self.a]["instructions"])
        await self.call("set_persona", persona_scope="all", instructions="Always formal.")
        effective = await self.call("get_persona", chats=[self.a, self.b, self.group])
        self.assertEqual(effective[self.b]["system_prompt"], "Always formal.")
        for target in (self.a, self.group):
            self.assertIn("nggih", effective[target]["system_prompt"])
            self.assertTrue(effective[target]["system_prompt"].endswith("Always formal."))
        await self.call("set_persona", chat=self.a, persona_mode="only", instructions="Override.")
        self.assertEqual((await self.call("get_persona", chat=self.lid))[self.lid]["system_prompt"], "Override.")
        await self.call("clear_style", chat=self.group)
        self.assertEqual((await self.call("get_persona", chat=self.group))[self.group]["system_prompt"], "Always formal.")
        self.assertEqual(self.sent, [])

    async def test_style_disabled_history_does_not_collect_or_apply_any_samples(self):
        self.service.accounts["shop"].update(history_limit=0)
        self.assertEqual((await self.call("learn_style", chat=self.a))[self.a]["sample_count"], 0)
        self.assertEqual(self.sent, [])

    async def test_style_reassignment_keeps_old_phone_out_of_new_samples(self):
        async def moved(op, account, args=None):
            if op == "contacts":
                return [{"id": self.lid, "phone": self.b}]
            return [{"id":"old", "chat":self.lid, "phone":self.a, "timestamp":time.time()-10, "text":"nggih"},
                    {"id":"new", "chat":self.lid, "phone":self.b, "timestamp":time.time()-5, "text":"Aku di rumah."}]
        self.service.bridge.call = moved
        preview = (await self.call("learn_style", chat=self.b))[self.b]
        self.assertEqual(preview["sample_count"],1)
        self.assertNotIn("Javanese", preview["instructions"])
