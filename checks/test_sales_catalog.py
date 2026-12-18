import json
from types import SimpleNamespace

from control_fixture import ControlFixture


class CatalogTest(ControlFixture):
    async def sales(self):
        await self.call("configure",policy={"dm_mode":"all"})
        await self.call("set_sales",sales_scope="dm",product_ids=["*"])
        await self.call("save_product",product_id="p",product={
            "name":"Tas", "sku":"MX-100", "variant":"Mini", "stock":5, "cost":26000,
            "price":36000, "warranty":"12 bulan", "specs":{"bahan":"katun"},
            "supplier":"Private ABC", "availability":"available"})

    def facts(self):
        return json.loads(self.model.await_args.kwargs["input"][0]["text"]).get("sales",{})

    async def test_exact_sku_and_public_attributes(self):
        await self.sales()
        await self.call("save_product",product_id="p2",product={"name":"Tas","sku":"MX-1000","price":99000})
        await self.receive("1","Harga MX-100?")
        item, = self.facts()["products"]
        self.assertEqual((item["stock"],item["warranty"],item["specs"]["bahan"]),(5,"12 bulan","katun"))
        self.assertNotRegex(str(self.model.await_args),"26000|Private ABC|99000")
        await self.receive("2","Kalau sepatu ukuran 41 ready?")
        self.assertNotIn("Tas",str(self.facts()))
        await self.receive("3","Tas berapa?")
        self.assertEqual(len(self.facts()["products"]),2)
        await self.receive("4","Yang Mini?")
        self.assertEqual(len(self.facts()["products"]),1)

    async def test_private_and_shared_scopes(self):
        await self.sales()
        await self.call("link_catalog",accounts=["*"],catalog="Rumah",pricing={"add":10000})
        await self.call("save_product",product_id="Rumah/t",product={"name":"Topi","stock":9,"cost":26000})
        await self.call("set_pricing",accounts=["other"],catalog="Rumah",pricing={"percent":20})
        await self.call("set_pricing",accounts=["other"],product_id="Rumah/t",pricing={"fixed":45000})
        other=await self.call("products",accounts=["other"])
        self.assertNotIn("p",other)
        self.assertEqual(other["Rumah/t"]["price"],45000)
        await self.call("set_pricing",accounts=["other"],product_id="Rumah/t",pricing={})
        self.assertEqual((await self.call("products",accounts=["other"]))["Rumah/t"]["price"],31200)
        await self.call("save_product",accounts=["other"],product_id="Rumah/t",product={"stock":1})
        self.start()
        topi=(await self.call("products"))["Rumah/t"]
        self.assertEqual((topi["price"],topi["stock"]),(36000,1))
        await self.call("unlink_catalog",accounts=["other"],catalog="Rumah")
        self.assertNotIn("Rumah/t",await self.call("products",accounts=["other"]))
        self.assertIn("Rumah/t",await self.call("products"))
        self.assertEqual((await self.call("products"))["p"]["price"],36000)

    async def test_fresh_quote_when_price_changes(self):
        await self.sales()
        async def generate(**kwargs):
            item=json.loads(kwargs["input"][0]["text"])["sales"]["products"][0]
            if item["price"]==36000:
                await self.call("save_product",product_id="p",product={"price":40000})
            return SimpleNamespace(parsed={"action":"reply","text":str(item["price"])})
        self.model.side_effect=generate
        await self.receive("1","Tas harga?")
        self.assertEqual([e["text"] for _,_,e in self.sent],["40000"])

    async def test_fresh_quote_after_last_unit_sold(self):
        await self.sales()
        async def generate(**kwargs):
            item=json.loads(kwargs["input"][0]["text"])["sales"]["products"][0]
            if self.model.await_count==1:
                await self.call("save_product",product_id="p",product={"stock":0})
            return SimpleNamespace(parsed={"action":"reply","text":item["availability"]})
        self.model.side_effect=generate
        await self.receive("1","Tas ready?")
        self.assertEqual([e["text"] for _,_,e in self.sent],["out_of_stock"])

    async def test_pause_during_refresh(self):
        await self.sales()
        async def generate(**kwargs):
            await self.call("save_product",product_id="p",product={"price":40000})
            await self.receive_manual()
            return self.model.return_value
        self.model.side_effect=generate
        await self.receive("1","Tas harga?")
        self.assertEqual(self.sent,[])
        self.assertEqual(self.model.await_count,1)

    async def receive_manual(self):
        self.service.on_event(self.event("manual","Aku yang balas",manual_outbound=True,from_me=True))

    async def test_shared_visibility_and_legacy_private_id(self):
        from control_fixture import write_json
        write_json(self.root/"accounts.json", {name:{} for name in ("shop","other","third")})
        self.start()
        await self.call("save_product",accounts=["third"],product_id="Rumah/t",product={"name":"Private","stock":9})
        await self.call("set_pricing",accounts=["third"],product_id="Rumah/t",pricing={"fixed":23000})
        await self.call("update_customer",accounts=["third"],chat=self.a,product_id="Rumah/t",agreement="Local")
        await self.call("link_catalog",accounts=["shop","other"],catalog="Rumah")
        await self.call("save_product",product_id="Rumah/t",product={"name":"Shared","stock":2})
        await self.call("save_product",accounts=["other"],product_id="Rumah/t",product={"stock":1})
        await self.call("unlink_catalog",accounts=["third"],catalog="Rumah")
        self.start()
        self.assertEqual((await self.call("products"))["Rumah/t"]["stock"],1)
        private=(await self.call("products",accounts=["third"]))["Rumah/t"]
        self.assertEqual((private["stock"],private["price"]),(9,23000))
        self.assertEqual(self.service.customers.products.interest("third",self.a,""),("Rumah/t","Local"))

    async def test_provenance_per_attribute_and_private(self):
        await self.sales()
        before=(await self.call("products"))["p"]["provenance"]
        await self.call("save_product",product_id="p",product={"stock":1})
        item=(await self.call("products"))["p"]
        self.assertEqual(item["provenance"]["price"],before["price"])
        self.assertEqual(item["provenance"]["stock"]["source"],"owner")
        self.assertGreater(item["provenance"]["stock"]["at"],before["stock"]["at"])
        await self.receive("check","Tas?")
        self.assertNotIn("provenance",str(self.facts()))

    async def test_exact_variant_precedence_and_clear_fee(self):
        await self.sales()
        await self.call("save_product",product_id="p",product={"fee":None})
        await self.call("save_product",product_id="other",product={"name":"Tas", "variant":"Mini Plus","cost":61000})
        await self.call("save_product",product_id="q",product={"name":"Mini Tas", "variant":"Max","price":88000})
        await self.receive("check","Harga tas Mini?")
        self.assertEqual([x["sku"] for x in self.facts()["products"]],["MX-100"])
        await self.call("set_pricing",pricing={"percent":20})
        self.assertEqual((await self.call("products"))["p"]["price"],31200)

    async def test_share_old_product_and_keep_buyer_terms_private(self):
        await self.sales()
        await self.call("update_customer",chat=self.a,product_id="p",agreement="Only shop")
        await self.call("link_catalog",catalog="Store",product_ids=["p"])
        await self.call("link_catalog",accounts=["other"],catalog="Store")
        self.assertEqual((await self.call("products",accounts=["other"]))["Store/p"]["stock"],5)
        await self.call("save_product",accounts=["other"],product_id="Store/p",product={"stock":3})
        self.start()
        await self.receive("shared","Tas?")
        self.assertEqual(self.facts()["agreement"],"Only shop")
        self.assertEqual([x["stock"] for x in self.facts()["products"]],[3])
        self.assertNotIn("Only shop",str(await self.call("products",accounts=["other"])))
        await self.call("unlink_catalog",catalog="Store")
        self.assertIn("Store/p",await self.call("products",accounts=["other"]))
        self.assertNotIn("p",await self.call("products"))

    async def test_second_price_change_does_not_drop_question(self):
        await self.sales()
        async def generate(**kwargs):
            item=json.loads(kwargs["input"][0]["text"])["sales"]["products"][0]
            if self.model.await_count<=2:
                await self.call("save_product",product_id="p",product={"price":40000+self.model.await_count})
            return SimpleNamespace(parsed={"action":"reply","text":str(item["price"])})
        self.model.side_effect=generate
        await self.receive("1","Tas harga?")
        self.assertEqual([e["text"] for _,_,e in self.sent],["40002"])

    async def test_sku_with_punctuation(self):
        await self.sales()
        for sku in ("A","A/10"):
            await self.call("save_product",product_id=sku,product={"name":"Kotak","sku":sku})
        await self.receive("1","Harga A/10?")
        self.assertEqual([x["sku"] for x in self.facts()["products"]],["A/10"])
