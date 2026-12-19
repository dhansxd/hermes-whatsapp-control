import asyncio
from unittest.mock import AsyncMock, patch

from control_fixture import ControlFixture


class InventoryPolicyTest(ControlFixture):
    async def prepare(self, policy="local"):
        self.items = self.service.customers.products
        self.feed = self.service.customers.sources
        await self.call("link_catalog", accounts=["*"], catalog="store")
        self.key = "store/shirt"
        await self.call("save_product", product_id=self.key, product={
            "name":"Kemeja","stock":10,"price":50000,"on_sale":policy,
            "sources":{"warehouse":{"kind":"hermes","tool":"fake","fields":{"stock":"count"}}}})
        self.feed.reader = AsyncMock(return_value={"stock":10})
        await self.feed.refresh("shop", self.key)
        await self.call("set_store",store={"recipient":"Store"})
        self.orders = self.service.customers.shop.orders

    def stock(self):
        return self.items.get("other",self.key)["stock"]

    def sale(self, number=1, remaining=None):
        item = self.items.get("shop",self.key)
        order = self.orders.create("shop",self.a,str(number),self.key,item,2,{"recipient":"Store"})
        with self.orders._edit("shop",order["id"]) as current:
            current.update(state="delivered",paid=True,storage=list(self.items.storage("shop", self.key)),
                           debit_number=number,stock_check=item["provenance"]["stock"])
            self.items.consume(current, remaining)
        return current["id"]

    async def test_manual_sale_never_writes_or_subtracts_then_owner_edits(self):
        await self.prepare("manual")
        self.sale(remaining=8)
        self.assertEqual(self.stock(),10)
        await self.call("save_product",product_id=self.key,product={"stock":9})
        self.assertEqual(self.stock(),9)
        self.assertEqual((await self.call("orders"))[0]["update_state"],"manual")

    async def test_stale_source_never_undoes_a_deduction_switch_still_allowed(self):
        await self.prepare()
        self.sale()
        await self.feed.refresh("other", self.key)
        self.assertEqual(self.stock(),8)
        await self.call("save_product",product_id=self.key,product={
            "sources":{"new":{"kind":"file","path":"new","fields":{"stock":"qty"}}}})
        self.feed.reader = AsyncMock(return_value={"stock":15})
        await self.feed.refresh("other",self.key)
        self.assertEqual(self.stock(),15)

    async def test_absolute_count_then_refresh_does_not_double_count(self):
        await self.prepare()
        self.sale(remaining=8)
        self.assertEqual(self.stock(),8)
        self.feed.reader = AsyncMock(return_value={"stock":8})
        await self.feed.refresh("shop",self.key)
        self.assertEqual(self.stock(),8)
        self.sale(2)
        self.assertEqual(self.stock(),6)

    async def test_lost_reply_only_reconciles_after_restart(self):
        await self.prepare({"reference":"My file", "instructions":"Update by ID"})
        oid = self.sale()
        seen=[]
        def agent(home,task,payload,contract,**kwargs):
            seen.append(payload)
            if len(seen)==1:
                raise TimeoutError
            return {"order_id":oid,"status":"applied"},[{"order_id":oid,"stock":8}]
        with patch("subprocess.run") as network, patch("wa_contact_access_test.dyra.request",side_effect=agent):
            await self.service.customers.shop.due()
            self.assertEqual((await self.call("orders"))[0]["update_state"],"unknown")
            self.start()
            await self.service.customers.shop.due()
            await self.service.customers.shop.due()
            network.assert_not_called()
        self.assertEqual([x["operation"] for x in seen],["apply","check"])
        self.assertEqual({x["order_id"] for x in seen},{oid})
        self.assertEqual(seen[0]["stock"],8)
        self.assertNotIn(self.a,str(seen))
        self.assertEqual((await self.call("orders"))[0]["update_state"],"applied")
        self.assertEqual(self.sent,[])

    async def test_wrong_reference_is_not_a_success_and_two_orders_never_overlap(self):
        await self.prepare({"instructions":"Update my stock ledger"})
        first, second = self.sale(), self.sale(2)
        calls=[]
        def agent(home,task,payload,contract,**kwargs):
            calls.append(payload)
            return {"order_id":"wrong","status":"applied"},[{"order_id":first}]
        with patch("wa_contact_access_test.dyra.request",side_effect=agent):
            await asyncio.gather(self.service.customers.shop.due(), self.service.customers.shop.due())
        self.assertEqual({v["order_id"] for v in calls},{first})
        self.assertEqual(sum(v["operation"]=="apply" for v in calls),1)
        self.assertEqual(self.stock(),6)
        self.assertEqual(self.orders.get("shop",second)["update_state"],"pending")
        self.assertEqual(self.orders.get("shop",first)["update_state"],"unknown")

    async def test_write_result_must_match_destination_status(self):
        await self.prepare({"instructions":"Update by order ID"})
        oid = self.sale()
        result = {"order_id":oid,"status":"applied"}
        evidence = [{"order_id":oid,"status":"not_applied"}]
        with patch("wa_contact_access_test.dyra.request",return_value=(result,evidence)):
            await self.service.customers.shop.due()
        self.assertEqual(self.orders.get("shop",oid)["update_state"],"unknown")

    async def test_new_owner_item_wins_over_outstanding_write(self):
        await self.prepare({"instructions":"Update my stock ledger"})
        oid = self.sale()
        await self.call("save_product",product_id=self.key,product={"sku":"new","stock":22})
        with patch("wa_contact_access_test.dyra.request",return_value=({},[])) as agent:
            await self.service.customers.shop.due()
            agent.assert_not_called()
        self.assertEqual(self.orders.get("shop",oid)["update_state"],"rule_changed")

    async def test_switching_primary_reader_releases_previous_stock_guard(self):
        await self.prepare()
        spec={"kind":"file","fields":{"stock":"qty"}}
        await self.call("save_product",product_id=self.key,product={
            "sources":{"a":spec,"b":spec},"primary_sources":{"stock":"a"}})
        await self.feed.refresh("shop",self.key)
        self.sale()
        await self.call("save_product",product_id=self.key,product={"primary_sources":{"stock":"b"}})
        self.feed.reader=AsyncMock(return_value={"stock":15})
        await self.feed.refresh("shop",self.key)
        self.assertEqual(self.stock(),15)
