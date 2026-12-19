import asyncio
import json
import sys
import time
from types import SimpleNamespace

from control_fixture import ControlFixture
from test_chatbot import _OPUS, _PNG


class ReplyFlowTest(ControlFixture):
    def setUp(self):
        super().setUp()
        self.signals = []
        self.downloaded = []

    async def transport(self, op, account, args=None):
        if op in {"mark_read", "presence"}:
            self.signals.append((op, account, args))
            return {}
        if op == "download_media":
            path = self.root / "bridge" / "media" / args["id"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(_PNG if args["id"] == "photo" else _OPUS)
            self.downloaded.append(path)
            return {"path": str(path)}
        return await super().transport(op, account, args)

    async def burst(self, *events):
        for event in events:
            self.service.on_event(event)
        while self.service.jobs:
            await asyncio.gather(*list(self.service.jobs))

    def messages(self):
        return [json.loads(call.kwargs["input"][0]["text"]) for call in self.model.await_args_list]

    async def test_flow_conflicting_directory_contact_never_sees_old_dm_history(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_handoff", handoff_scope="dm", seconds=30)
        await self.receive("first", "Private agreement", self.lid, sender_alt=self.a)

        async def moved(op, account, args=None):
            if op == "contacts":
                return [{"id": self.lid, "phone": self.b}]
            return await self.transport(op, account, args)

        self.service.bridge.call = moved
        await self.receive("new", "Hello", self.lid)
        self.assertEqual(len(self.messages()), 1)
        self.assertEqual(len(self.sent), 1)

    async def test_flow_manual_agreement_survives_an_inflight_send(self):
        self.service.accounts["shop"].update(dm_mode="all", history_limit=2)
        await self.call("set_handoff", handoff_scope="dm", seconds=30)

        async def interrupt(op, account, args=None):
            if op == "send_text" and not self.sent:
                self.service.on_event(self.event("human", "Deal 14,5", from_me=True, manual_outbound=True))
            return await self.transport(op, account, args)

        self.service.bridge.call = interrupt
        await self.receive("first", "Harga?")
        await self.call("resume", chat=self.a)
        await self.receive("new", "Jadi berapa?")
        self.assertEqual(self.messages()[-1]["prior_turns"][-1], {"role": "human", "text": "Deal 14,5"})

    async def test_flow_options_restore_by_account_scope_and_alias_without_opening_access(self):
        await self.call("set_flow", flow_scope="all", typing=True)
        await self.call("set_flow", flow_scope="dm", mark_read=True)
        await self.call("set_flow", chats=[self.a, self.group], batch_ms=100, multipart=True)
        await self.call("set_flow", chat=self.lid, part_delay_ms=70, presence_ms=1000, typing=False)
        self.start()
        rules = (await self.call("policy"))["flows"]
        self.assertEqual(rules["all"], {"typing": True})
        self.assertEqual(rules["dm"], {"mark_read": True})
        self.assertEqual(rules[self.group], {"batch_ms": 100, "multipart": True})
        self.assertEqual(rules[self.lid], rules[self.a])
        self.assertEqual(rules[self.a], {"contact": self.a, "batch_ms": 100, "part_delay_ms": 70,
                                       "presence_ms": 1000, "typing": False, "multipart": True})
        self.assertNotIn("flows", await self.call("policy", accounts=["other"]))
        await self.receive("dm", "Hello")
        await self.receive("group", "Hello", self.group, **self.mention)
        self.assertFalse(self.messages())
        await self.call("clear_flow", chat=self.lid)
        self.assertEqual(set((await self.call("policy"))["flows"]), {"all", "dm", self.group})

    async def test_flow_lid_reassignment_during_generation_stops_sending_and_handoff(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_handoff", handoff_scope="dm", seconds=30)
        for action in ("reply", "handoff"):
            async def change_phone(**kwargs):
                await self.service.bot.handle_event(self.event(action + "-move", "", self.lid, sender_alt=self.b))
                return SimpleNamespace(parsed={"action": action, "text": "Private"})

            self.model.side_effect = change_phone
            await self.receive(action, "Request", self.lid, sender_alt=self.a)
            self.assertFalse(self.sent)
            self.assertEqual(await self.call("pauses"), {})

    async def test_flow_burst_separates_group_senders_accounts_and_ignores_ineligible_parts(self):
        for settings in self.service.accounts.values():
            settings.update(group_mode="all", require_mention=True)
        await self.call("set_flow", flow_scope="group", batch_ms=10, accounts=["*"])
        mention = {"self_ids": ["01@lid"], "mentions": ["01@lid"]}
        await self.burst(
            self.event("m1", "Mas", self.group, **mention),
            self.event("m2", "COD?", self.group, sender=self.b, **mention),
            self.event("m1", "Other", self.group, account="other", **mention),
            self.event("hidden", "Not mentioned", self.group),
            self.event("m3", "Vario hitam?", self.group, **mention),
            self.event("m3", "Replay", self.group, **mention),
        )
        self.assertCountEqual([m["current_message"] for m in self.messages()], ["Mas\nVario hitam?", "COD?", "Other"])
        self.assertCountEqual([account for _, account, _ in self.sent], ["shop", "shop", "other"])

    async def test_flow_group_lid_and_former_dm_owner_do_not_share_a_batch(self):
        self.service.accounts["shop"].update(dm_mode="all", group_mode="all", require_mention=False)
        await self.receive("dm", "Hello", self.lid, sender_alt=self.a)
        self.model.reset_mock()
        await self.call("set_flow", chat=self.group, batch_ms=10)
        await self.burst(
            self.event("1", "A", self.group, **self.mention, sender=self.a),
            self.event("2", "Unknown", self.group, **self.mention, sender=self.lid),
            self.event("3", "B", self.group, **self.mention, sender=self.lid, sender_alt=self.b),
            self.event("4", "Again", self.group, **self.mention, sender=self.b),
        )
        self.assertCountEqual([m["current_message"] for m in self.messages()], ["A", "Unknown", "B\nAgain"])

    async def test_flow_photo_voice_and_text_share_a_turn_with_scoped_signals_and_fallback(self):
        self.service.accounts["shop"].update(dm_mode="all", image_enabled=True,
                                             stt_command=[sys.executable, "-c", "print('Masih ada?')", "{input_path}"])
        await self.call("set_flow", flow_scope="all", batch_ms=15, typing=True, mark_read=True)
        await self.call("set_persona", chat=self.a, instructions="Ngoko.")
        self.model.side_effect = [ValueError("text-only model"), self.model.return_value]
        await self.burst(
            self.event("hello", "Mas", self.lid),
            self.event("photo", "Vario", media={"type": "image"}),
            self.event("hidden", "Private", media={"type": "image", "view_once": True}),
            self.event("voice", "", media={"type": "voice"}),
        )
        self.assertEqual([m["current_message"] for m in self.messages()], ["Mas\nVario\nMasih ada?"] * 2)
        image_call, fallback = [c.kwargs for c in self.model.await_args_list]
        self.assertEqual(image_call["input"][1]["data"], _PNG)
        self.assertEqual(len(fallback["input"]), 1)
        self.assertIn("Do not infer", fallback["instructions"])
        self.assertEqual(fallback["system_prompt"], "Ngoko.")
        self.assertEqual(len(self.downloaded), 2)
        self.assertFalse(any(path.exists() for path in self.downloaded))
        self.assertEqual([(args["chat"], args["source_id"]) for op, _, args in self.signals if op == "mark_read"],
                         [(self.lid, "hello"), (self.a, "photo"), (self.a, "voice")])
        self.assertEqual([args["state"] for op, _, args in self.signals if op == "presence"], ["composing", "paused"])
        self.assertEqual(len(self.sent), 1)

    async def test_flow_replaces_stale_answer_only_for_changed_sender(self):
        self.service.accounts["shop"].update(group_mode="all", require_mention=False)
        await self.call("set_flow", chat=self.group, batch_ms=5)
        started, finish = asyncio.Event(), asyncio.Event()

        async def delayed(**kwargs):
            message = json.loads(kwargs["input"][0]["text"])["current_message"]
            if message == "Mas":
                started.set()
                await finish.wait()
            return SimpleNamespace(parsed={"action": "reply", "text": message + "!"})

        self.model.side_effect = delayed
        self.service.on_event(self.event("initial", "Mas", self.group, **self.mention))
        await asyncio.wait_for(started.wait(), 1)
        self.service.on_event(self.event("second", "Yang hitam", self.group, **self.mention))
        self.service.on_event(self.event("another", "Harga?", self.group, **self.mention, sender=self.b))
        await asyncio.sleep(0)
        finish.set()
        await self.burst()
        self.assertCountEqual([args["text"] for _, _, args in self.sent], ["Mas\nYang hitam!", "Harga?!"])

    async def test_flow_presence_waits_only_for_same_sender_until_timeout_or_available(self):
        self.service.accounts["shop"].update(group_mode="all", require_mention=False)
        await self.call("set_flow", chat=self.group, batch_ms=5, presence_ms=100)
        for state in ("recording", "composing"):
            signal = {"event": "presence", "account": "shop", "chat": self.group, "sender": self.a}
            self.service.on_event(self.event(state, "Question", self.group, **self.mention))
            await asyncio.sleep(0)
            self.service.on_event({**signal, "state": state})
            self.service.on_event(self.event(state + "-b", "Other", self.group, **self.mention, sender=self.b))
            await asyncio.sleep(0.03)
            self.assertEqual([m["current_message"] for m in self.messages()], ["Other"])
            if state == "composing":
                self.service.on_event({**signal, "state": "available"})
                await asyncio.wait_for(self.burst(), 0.05)
            else:
                await asyncio.wait_for(self.burst(), 0.5)
            self.assertEqual([m["current_message"] for m in self.messages()], ["Other", "Question"])
            self.model.reset_mock()

    async def test_flow_manual_group_reply_interrupts_suffix_and_replay_after_restart(self):
        self.service.accounts["shop"].update(group_mode="all", require_mention=False)
        await self.call("set_flow", flow_scope="group", multipart=True, part_delay_ms=20)
        self.model.return_value.parsed["text"] = "One\n\nTwo"
        original = self.event("guest", "Question", self.group, **self.mention)

        async def manual(op, account, args=None):
            result = await self.transport(op, account, args)
            if op == "send_text" and len(self.sent) == 1:
                self.service.on_event(self.event("manual", "Handled", self.group, manual_group=True, from_me=True))
            return result

        self.service.bridge.call = manual
        await self.burst(original)
        self.assertEqual([args["text"] for _, _, args in self.sent], ["One"])
        self.start()
        await self.burst(original)
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(await self.call("pauses"))
        started = time.monotonic()
        await self.receive("fresh", "Next", self.group, **self.mention)
        self.assertGreaterEqual(time.monotonic() - started, 0.018)
        self.assertEqual([args["text"] for _, _, args in self.sent], ["One", "One", "Two"])

    async def test_flow_rechecks_eligibility_before_every_part_and_pauses_indicator(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_flow", chat=self.a, typing=True, multipart=True)
        self.model.return_value.parsed["text"] = "One\n\nTwo"

        async def disable(op, account, args=None):
            result = await self.transport(op, account, args)
            if op == "send_text":
                self.service.accounts[account]["dm_mode"] = "off"
            return result

        self.service.bridge.call = disable
        await self.receive("guest", "Question")
        self.assertEqual([args["text"] for _, _, args in self.sent], ["One"])
        self.assertEqual([args["state"] for _, _, args in self.signals], ["composing", "paused"])

    async def test_legacy_silent_cannot_opt_out_of_answering(self):
        self.service.accounts["shop"].update(dm_mode="all",flows={"all":{"allow_silent":True}})
        self.service.save_accounts()
        self.start()
        self.assertNotIn("allow_silent", str(await self.call("policy")))
        for text in ("Halo","Makasih","Ini bot?","Ada stok?"):
            await self.receive(text, text)
        await self.receive("Halo","Replay")
        for call in self.model.await_args_list:
            self.assertEqual(call.kwargs["json_schema"]["properties"]["action"]["enum"], ["reply"])
        self.assertEqual([args["text"] for _,_,args in self.sent], ["Ready."]*4)

    async def test_flow_group_interruption_also_cancels_waiting_and_not_started_requests(self):
        self.service.accounts["shop"].update(group_mode="all", require_mention=False)
        await self.call("set_flow", chat=self.group, multipart=True)
        started, finish = asyncio.Event(), asyncio.Event()

        async def delayed(**kwargs):
            started.set()
            await finish.wait()
            return self.model.return_value

        self.model.side_effect = delayed
        self.service.on_event(self.event("active", "First", self.group, **self.mention))
        await asyncio.wait_for(started.wait(), 1)
        self.service.on_event(self.event("waiting", "Second", self.group, **self.mention))
        await asyncio.sleep(0)
        self.service.on_event(self.event("queued", "Third", self.group, **self.mention, sender=self.b))
        self.service.on_event(self.event("manual", "Handled", self.group, manual_group=True, from_me=True))
        finish.set()
        await self.burst()
        self.assertFalse(self.sent)
        await self.receive("fresh", "Another question", self.group, **self.mention)
        self.assertEqual(len(self.sent), 1)

    async def test_flow_new_input_during_typing_cleanup_starts_a_new_turn(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_flow", chat=self.a, batch_ms=5, typing=True)
        self.model.side_effect = [SimpleNamespace(parsed=None), self.model.return_value]

        async def next_message(op, account, args=None):
            if op == "presence" and args["state"] == "paused" and len(self.messages()) == 1:
                self.service.on_event(self.event("new", "Masih ada?"))
                await asyncio.sleep(0)
            return await self.transport(op, account, args)

        self.service.bridge.call = next_message
        await self.burst(self.event("thanks", "Makasih"))
        self.assertEqual([m["current_message"] for m in self.messages()], ["Makasih", "Masih ada?"])
        self.assertEqual(len(self.sent), 1)

    async def test_flow_final_bridge_update_during_generation_replaces_answer_before_send(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_flow", chat=self.a, presence_ms=50)

        async def changed(**kwargs):
            if len(self.messages()) == 1:
                self.service.on_event(self.event("late", "Hitam"))
                return SimpleNamespace(parsed={"action": "reply", "text": "Stale"})
            return self.model.return_value

        self.model.side_effect = changed
        await self.burst(self.event("first", "Vario"))
        self.assertEqual([args["text"] for _, _, args in self.sent], ["Ready."])
        self.assertEqual(self.messages()[-1]["current_message"], "Vario\nHitam")

    async def test_flow_manual_interruption_while_signalling_cancels_model_and_outbound(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_flow", chat=self.a, typing=True)

        async def interrupted(op, account, args=None):
            if op == "presence" and args["state"] == "composing":
                self.service.on_event(self.event("human", "Handled", from_me=True, manual_outbound=True))
            return await self.transport(op, account, args)

        self.service.bridge.call = interrupted
        await self.receive("guest", "Private question")
        self.assertFalse(self.sent)
        self.assertFalse(self.messages())

    async def test_flow_presence_queued_with_group_message(self):
        await self.call("configure", policy={"group_mode":"all"})
        await self.call("set_flow", chat=self.group, batch_ms=5, presence_ms=160)
        self.service.on_event(self.event("g","ask",self.group, **self.mention))
        self.service.on_event({"event":"presence","account":"shop","chat":self.group,"sender":self.a,"state":"recording"})
        await asyncio.sleep(.04)
        self.assertFalse(self.sent)
        await asyncio.gather(*self.service.jobs)
        self.assertEqual(len(self.sent),1)

    async def test_flow_received_correction_waiting_on_directory_supersedes_original(self):
        await self.call("configure",policy={"dm_mode":"all"})
        await self.call("set_flow",chat=self.a,batch_ms=5)
        async def slow(op, account, args=None):
            if op == "contacts":
                await asyncio.sleep(.03)
            return await self.transport(op,account,args)
        self.service.bridge.call = slow
        async def model(**options):
            if self.model.await_count == 1:
                self.service.on_event(self.event("second","black",self.lid))
                return SimpleNamespace(parsed={"action":"reply","text":"white"})
            return SimpleNamespace(parsed={"action":"reply","text":"black"})
        self.model.side_effect = model
        await self.burst(self.event("first","white",self.lid,sender_alt=self.a))
        self.assertEqual([row[2]["text"] for row in self.sent],["black"])

    async def test_every_group_message_requires_a_real_mention_even_after_restart(self):
        self.service.accounts["shop"].update(group_mode="all",require_mention=False)
        await self.call("set_flow", flow_scope="group", typing=True, mark_read=True, batch_ms=5)
        await self.call("set_sales", sales_scope="group", product_ids=["*"])
        self.start()
        from unittest.mock import AsyncMock
        refresh = self.service.customers.refresh = AsyncMock()
        self.assertIs((await self.call("policy")).get("require_mention", True), True)
        await self.burst(
            self.event("one","@Toko",self.group,self_ids=["901@lid"]),
            self.event("two","quoted",self.group,quote_id="ad",self_ids=["901@lid"]),
            self.event("three","wrong","103@g.us",mentions=["902@lid"],self_ids=["901@lid"]))
        self.assertEqual((len(self.signals),refresh.await_count,self.model.await_count,len(self.sent)), (0,0,0,0))
        await self.burst(
            self.event("four","allowed",self.group,mentions=["901:4@lid"],self_ids=["901@lid"]),
            self.event("five","follow-up",self.group,self_ids=["901@lid"]))
        self.assertEqual([msg["current_message"] for msg in self.messages()], ["allowed"])
        self.assertEqual(len(self.sent),1)
