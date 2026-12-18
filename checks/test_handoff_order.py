import time
from control_fixture import ControlFixture


class OrderTest(ControlFixture):
    async def test_handoff_lone_lid_before_first_incoming_message(self):
        await self.call("configure", policy={"dm_mode":"all"})
        await self.call("set_handoff", chat=self.a, seconds=60)
        await self.receive("manual", "deal", self.lid, manual_outbound=True, from_me=True)
        await self.receive("next", "ok?", self.a)
        self.assertFalse(self.sent)

    async def test_handoff_price_respects_message_time_instead_of_delivery_order(self):
        await self.call("configure", policy={"dm_mode":"all","history_limit":1})
        await self.call("set_handoff", chat=self.a, seconds=60)
        for i in (2,1):
            await self.receive(str(i), f"price {i}", self.a, manual_outbound=True,
                               from_me=True, timestamp=time.time()-10+i)
        self.assertEqual(self.service.bot._history("shop", self.a, 1)[0]["text"], "price 2")

    async def test_handoff_all_dms_before_alias_known(self):
        await self.call("configure", policy={"dm_mode":"all"})
        await self.call("set_handoff", handoff_scope="dm", seconds=60)
        await self.receive("manual", "deal", self.lid, manual_outbound=True, from_me=True)
        await self.receive("next", "ok?", self.a)
        self.assertFalse(self.sent)

    async def test_handoff_same_second_manual_agreement_is_latest(self):
        await self.call("configure", policy={"dm_mode":"all","history_limit":1})
        await self.call("set_handoff", chat=self.a, seconds=60)
        self.service.bot._now = lambda: 10000.4
        await self.receive("guest", "price?", timestamp=10000)
        await self.receive("manual", "newest", self.a, manual_outbound=True, from_me=True, timestamp=10000)
        self.assertEqual(self.service.bot._history("shop", self.a, 1)[0]["text"], "newest")

    async def test_handoff_replayed_id_cannot_restore_old_lid_owner(self):
        await self.call("configure", policy={"dm_mode":"all"})
        await self.receive("old", "private A", self.lid, sender_alt=self.a)
        await self.receive("new", "B", self.lid, sender_alt=self.b)
        await self.receive("old", "private A", self.lid, sender_alt=self.a)
        self.assertEqual(self.service.bot._resolve_chat("shop",self.lid),self.b)

    async def test_handoff_conflicting_rows_in_directory_cannot_inherit_old_history(self):
        await self.call("configure", policy={"dm_mode":"all"})
        await self.call("set_handoff", handoff_scope="dm", seconds=60)
        await self.receive("first", "Private", self.lid, sender_alt=self.a)
        async def conflict(op, account, args=None):
            if op == "contacts":
                return [{"id":id,"phone":id,"lid":self.lid} for id in [self.a,self.b]]
            return await self.transport(op, account, args)
        self.service.bridge.call = conflict
        await self.receive("second","New",self.lid)
        self.assertEqual(len(self.sent),1)
