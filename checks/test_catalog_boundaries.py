import json
import time
from unittest.mock import AsyncMock

from control_fixture import ControlFixture


class BoundariesTest(ControlFixture):
    async def catalog(self, **extra):
        await self.call("configure",policy={"dm_mode":"all"})
        await self.call("set_sales",sales_scope="dm",product_ids=["*"])
        self.spec={"kind":"hermes","tool":"inventory","fields":{"stock":"qty","cost":"price"}}
        await self.call("save_product",product_id="p",product={
            "name":"Tas","stock":5,"cost":26000,"pricing":{"add":10000},"sources":{"stock":self.spec},
            "ad":"Tas ready", **extra})

    def facts(self):
        return json.loads(self.model.await_args.kwargs["input"][0]["text"])["sales"]["products"][0]

    async def test_live_stock_update_survives_non_competing_owner_change(self):
        await self.catalog()
        s=self.service.customers.sources
        s.reader=AsyncMock(return_value={"stock":5,"cost":26000})
        await self.receive("a","Tas?")
        async def stock(*args,**kwargs):
            await self.call("save_product",product_id="p",product={"warranty":"12 months"})
            return {"stock":0,"cost":50000}
        s.reader=stock
        await self.receive("b","Tas?")
        self.assertEqual(self.facts()["stock"],0)
        self.assertEqual(self.facts()["warranty"],"12 months")

    async def test_feed_sold_cancels_ad(self):
        await self.catalog()
        plan=await self.call("send_text",product_id="p",chat=self.group,
                             run_after_seconds=90,_command_sent_at=int(time.time()))
        self.service.customers.sources.reader=AsyncMock(return_value={"stock":0,"cost":26000})
        await self.receive("a","Tas?")
        self.assertEqual(self.service.schedule_status(plan["operation_id"])["state"],"cancelled")

    async def test_stale_result_not_promoted_to_live_stock(self):
        await self.catalog()
        s=self.service.customers.sources
        for i,extra in enumerate([{"stale":True},{"checked_at":1}]):
            s.dispatch=lambda *args: {"qty":8,"price":500,"stale":False,**extra}
            await self.receive(str(i),"Tas?")
            self.assertNotIn("stock", self.facts())

    async def test_fixed_price_survives_unavailable_source(self):
        await self.catalog(sources={"stock":{"kind":"hermes","tool":"offline","fields":{"price":"price"}}})
        await self.call("set_pricing",product_id="p",pricing={"fixed":45000})
        await self.receive("a","Tas?")
        self.assertEqual(self.facts().get("price"),45000)

    async def test_private_data_in_legacy_specs(self):
        await self.catalog(sources={},specs={"material":"Leather","private":"B","cost":29000})
        await self.receive("a","Tas?")
        self.assertEqual(self.facts()["specs"],{"material":"Leather"})

    async def test_quoted_dm_ad_wins_over_previous_interest(self):
        await self.catalog(sources={})
        await self.call("send_text",product_id="p",chat=self.a)
        ad=self.sent[-1][2]["message_id"]
        await self.call("save_product",product_id="x",product={"name":"Topi","price":2000})
        await self.receive("q","Topi?")
        await self.receive("q2","Masih ada?",quote_id=ad)
        self.assertEqual(self.facts()["name"],"Tas")

    async def test_legacy_key_cannot_collide_with_newly_linked_catalogue(self):
        await self.call("save_product",product_id="Store/old",product={"name":"Tas"})
        await self.call("link_catalog",catalog="Home",product_ids=["Store/old"])
        with self.assertRaises(ValueError):
            self.service.customers.products.link("shop","Store")

    async def test_permanent_permission_does_not_travel_with_lid(self):
        await self.call("set_dm_reply",account_chats={"shop":[self.lid]},enabled=True)
        await self.receive("a","Hi",self.lid,sender_alt=self.a)
        await self.receive("b","Hi",self.lid,sender_alt=self.b)
        self.assertEqual(len(self.sent),1)

    async def test_small_talk_does_not_query_a_supplier(self):
        await self.catalog()
        self.service.customers.sources.reader=AsyncMock(return_value={"stock":1,"cost":200})
        await self.receive("a","Kak?")
        await self.receive("b","Ya")
        self.service.customers.sources.reader.assert_not_called()
