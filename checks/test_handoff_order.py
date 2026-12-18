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
