import asyncio
import base64
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from control_fixture import ControlFixture
from wa_contact_access_test import dyra

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def response(action="order", text="Ini rincian pesananmu.", **fields):
    return SimpleNamespace(parsed={"action":action, "text":text, **fields})


class CheckoutFixture(ControlFixture):
    def setUp(self):
        super().setUp()
        self.tasks = []
        self.decisions = {}
        self.evidence = []
        self.proofs = []
        self.enterContext(patch.object(dyra,"request",self.request))

    def request(self, home, task, payload, contract, **kwargs):
        if home != self.root.parent.parent:
            raise AssertionError("Wrong Hermes profile")
        self.tasks.append((task,payload))
        if task=="proof" and payload.get("path"):
            self.proofs.append(Path(payload["path"]).read_bytes())
        result = {k:payload[k] for k in ("account","chat","order_id")}
        result["action"] = task
        if task=="invoice":
            result.update(amount=payload["total"],recipient=payload["store"]["recipient"])
        if task=="payment":
            result["reference"] = payload["receipt"]["reference"]
        if task=="purchase":
            result["quote_id"] = payload["quote"]["quote_id"]
        if task=="proof":
            result["fields"] = payload.get("reader",{})
        if task=="release":
            result["reference"] = payload["reference"]
        if task in self.decisions:
            change = self.decisions[task]
            if change is None:
                raise dyra.AgentUnavailable("offline")
            result.update(change)
        return result, self.evidence

    async def shop(self, **settings):
        await self.call("configure", policy={"dm_mode":"all", "group_mode":"all"})
        await self.call("save_product", product_id="mini", product={
            "name":"Voucher", "variant":"Mini", "sku":"M1", "stock":5, "price":36000,
            "supplier":"S", "cost":26000, "fee":500})
        await self.call("set_sales", sales_scope="all", product_ids=["*"])
        await self.call("set_store", store={"recipient":"Toko A", "transfer":"Bank A 123",
                        "instructions":"Cantumkan ID", "contact":"Admin A", **settings})
        self.model.return_value = response(quantity=2)

    async def make(self, chat=None, mid="o"):
        await self.receive(mid, "Beli 2 Voucher Mini", chat or self.a)
        return (await self.call("orders", chat=chat or self.a))[0]

    def receipt(self, order, reference="T1"):
        return dict(order_id=order["id"], amount=order["total"], reference=reference, recipient="Toko A",
                    currency="IDR", paid_at=time.time(), status="paid")


class CheckoutTest(CheckoutFixture):
    async def test_order_snapshot_qr_in_dm_only_and_owner_signal(self):
        qr = self.root / "qr.png"
        qr.write_bytes(PNG)
        await self.shop(qris=str(qr))
        await self.receive("group", "Beli 2 Voucher Mini", self.group)
        self.assertFalse(self.model.called)
        self.assertEqual(self.sent, [])
        order = await self.make()
        self.assertEqual(order["total"],72000)
        self.assertEqual(len(self.sent),1)
        op, account, args = self.sent[0]
        self.assertEqual((op, account, args["chat"], args["path"]),("send_media","shop",self.a,str(qr)))
        self.assertIn("72.000", args["caption"])
        self.assertIn("Bank A 123", args["caption"])
        self.assertIn(order["id"], args["caption"])
        self.assertNotIn("26000",str(self.model.await_args))
        self.assertNotIn("Bank A",str(self.model.await_args))
        await self.call("set_store",store={"recipient":"New"})
        await self.call("save_product",product_id="mini",product={"price":9000})
        await self.call("record_payment",order_id=order["id"],receipt=self.receipt(order))
        await self.call("record_payment",order_id=order["id"],receipt=self.receipt(order))
        summary=(await self.call("orders",order_id=order["id"]))[0]
        self.assertTrue(summary["paid"])
        self.assertEqual(summary["total"],72000)
        self.assertEqual((await self.service.owner("x","orders",{"accounts":["other"]}))["other"],[])
        self.assertEqual((await self.call("store"))["transfer"],"Bank A 123")
        self.start()
        self.assertEqual((await self.call("orders"))[0]["state"],"paid")

    async def test_disabled_or_unknown_or_ambiguous_product_has_no_checkout(self):
        await self.shop()
        await self.call("save_product",product_id="max",product={"name":"Voucher","variant":"Max","price":100})
        await self.receive("a","Beli Voucher")
        await self.receive("b","Hai")
        await self.call("clear_store")
        await self.receive("c","Beli Voucher Mini")
        self.assertFalse(await self.call("orders"))
        self.assertFalse(self.sent)

    async def test_ordinary_reply_and_unknown_stock_do_not_order(self):
        await self.shop()
        self.model.return_value=response("reply","Ada.",quantity=0)
        await self.receive("q","Ada Voucher Mini?")
        self.assertEqual(self.sent[0][2]["text"],"Ada.")
        self.model.return_value=response(quantity=2)
        await self.call("save_product",product_id="mini",product={"stock":0})
        await self.receive("b","Beli 2 Voucher Mini")
        self.assertFalse(await self.call("orders"))
        self.assertNotIn("Bank A",str(self.sent))

    async def test_image_proof_is_separate_and_never_a_receipt(self):
        await self.shop()
        order=await self.make()
        proof=self.receipt(order)
        self.decisions["proof"]={"fields":proof}
        async def media(op, account, args=None):
            if op=="download_media":
                path=self.root/"bridge"/"media"/"proof.png"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(PNG)
                return {"path":str(path)}
            return await self.transport(op,account,args)
        self.service.bridge.call=media
        await self.receive("unrelated","",self.b,media={"type":"image"})
        self.assertEqual(self.model.await_count,1)
        await self.receive("receipt","",media={"type":"image"})
        self.assertEqual(self.model.await_count,1)
        self.assertEqual(self.proofs,[PNG])
        self.assertFalse(Path(self.tasks[-1][1]["path"]).exists())
        state=(await self.call("orders"))[0]
        self.assertFalse(state["paid"])
        self.assertEqual(state["proof"]["status"],"matched")
        self.assertIn("belum terverifikasi",self.sent[-1][2]["text"])
        self.assertFalse((self.root/"bridge"/"media"/"proof.png").exists())
        self.assertNotIn("T1",str(self.sent))
        self.assertNotIn("data",str(state))

    async def test_pdf_via_selected_reader_and_proof_never_changes_payment(self):
        await self.shop(proof_tool="read_slip")
        order=await self.make()
        async def media(op,account,args=None):
            if op=="download_media":
                path=self.root/"bridge"/"media"/"proof.bin"
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b"%PDF-synthetic")
                return {"path":str(path)}
            return await self.transport(op,account,args)
        self.service.bridge.call=media
        calls=[]
        def dispatch(name,args):
            calls.append(name)
            return json.dumps({**self.receipt(order),"amount":200})
        self.service.customers.sources.dispatch=dispatch
        await self.receive("doc","", media={"type":"document","mime":"application/pdf"})
        self.assertEqual(calls,["read_slip"])
        self.assertEqual([task for task,_ in self.tasks],["invoice","proof"])
        self.assertEqual(self.tasks[-1][1]["reader"]["amount"],200)
        self.assertEqual(self.proofs,[b"%PDF-synthetic"])
        state=(await self.call("orders"))[0]
        self.assertIn("amount",state["proof"]["issues"])
        self.assertFalse(state["paid"])
        self.assertFalse((self.root/"bridge"/"media"/"proof.bin").exists())

    async def test_matching_payment_status_and_identical_totals(self):
        await self.shop(payment_tool="incoming")
        first=await self.make()
        second=await self.make(self.b,"second")
        calls=[]
        def dispatch(name,args):
            calls.append((name,args["order_id"]))
            return json.dumps(self.receipt(first))
        self.service.customers.sources.dispatch=dispatch
        await self.service.customers.shop.due()
        self.assertCountEqual(calls,[("incoming",o["id"]) for o in [first,second]])
        self.assertEqual([o["id"] for o in await self.call("orders") if o["paid"]],[first["id"]])

    async def test_purchase_goes_to_dyra_with_agreed_terms_before_invoice(self):
        await self.shop()
        self.service.customers.products.remember("shop", self.a, "", "mini", "Garansi sebulan")
        order=await self.make()
        self.assertEqual([task for task,_ in self.tasks],["invoice"])
        details=self.tasks[0][1]
        self.assertEqual((details["order_id"], details["chat"], details["account"]),
                         (order["id"], self.a, "shop"))
        self.assertEqual((details["quantity"],details["total"],details["agreement"]),
                         (2,72000,"Garansi sebulan"))
        self.assertEqual(details["product"]["variant"],"Mini")
        self.assertEqual(self.sent[0][2]["chat"],self.a)

    async def test_scoped_discovery_uses_same_dyra_checkout_until_rule_changes(self):
        await self.shop()
        shop=self.service.customers.shop
        item={"name":"Buku","price":17000,"_discovered":True}
        event=self.event("order","Beli Buku",_catalog_offer=("book",item),
                         _catalog_rule=shop.sales("shop",self.a))
        await shop.checkout(event,self.a,"Beli Buku",1,lambda:True)
        self.assertEqual(len(self.tasks),1)
        self.assertEqual(self.tasks[0][1]["product_id"],"book")
        self.assertIn("17.000",self.sent[-1][2]["text"])
        await self.call("set_sales",sales_scope="all",product_ids=["mini"])
        await shop.checkout({**event,"id":"again"},self.a,"Beli Buku",1,lambda:True)
        self.assertEqual(len(self.tasks),1)

    async def test_no_invoice_or_payment_without_dyra_or_for_wrong_recipient(self):
        await self.shop(payment_tool="incoming")
        for i,decision in enumerate([None,{"account":"other"},{"recipient":"Supplier"},
                                     {"amount":1},{"order_id":"old"},{"chat":self.b}]):
            self.decisions["invoice"]=decision
            await self.receive(str(i),"Beli 2 Voucher Mini")
        self.assertNotIn("Bank A",str(self.sent))
        self.assertFalse(any(o.get("payment_message_id") for o in await self.call("orders")))
        checked=[]
        self.service.customers.sources.dispatch=lambda name,args:checked.append(args)
        await self.service.customers.shop.due()
        self.assertFalse(checked)

    async def test_mentioned_order_goes_only_to_eligible_group_sender_dm(self):
        await self.shop()
        me = "15550100991@s.whatsapp.net"
        await self.receive("mentioned","Beli 2 Voucher Mini",self.group,
                           sender=self.b,self_ids=[me],mentions=[me])
        self.assertEqual([(a,args["chat"]) for _,a,args in self.sent],[("shop",self.b)])
        self.assertIn("Bank A",self.sent[0][2]["text"])
        self.assertEqual(self.tasks[0][1]["origin"],self.group)
        self.assertEqual([o["chat"] for o in await self.call("orders")],[self.b])
        await self.call("configure", policy={"dm_mode":"off"})
        await self.receive("blocked","Beli 2 Voucher Mini",self.group,
                           sender=self.a,self_ids=[me],mentions=[me])
        self.assertEqual(len(self.sent),1)
        self.assertEqual(len(self.tasks),1)

    async def test_group_order_uses_fresh_directory_number_over_old_lid_owner(self):
        await self.shop()
        await self.receive("old","Hai",self.lid,sender_alt=self.b)
        self.sent.clear()
        await self.receive("new","Beli 2 Voucher Mini",self.group,sender=self.lid,**self.mention)
        self.assertEqual(self.tasks[-1][1]["chat"],self.a)
        self.assertEqual([args["chat"] for _,_,args in self.sent],[self.a])

    async def test_new_product_question_and_checkout_with_no_local_catalog_row(self):
        await self.shop()
        await self.call("set_sales",sales_scope="all",product_ids=["*"],
                        lookup={"access":"dyra","fields":{"price":"price"}})
        self.service.customers.sources.reader=AsyncMock(return_value={"price":9000})
        self.model.side_effect=[response("lookup","",product="Buku"),response(quantity=1)]
        await self.receive("buy","Beli Buku")
        self.assertEqual([name for name,args in self.tasks],["invoice"])
        self.assertEqual((await self.call("orders"))[0]["total"],9000)
        self.assertEqual(list(await self.call("products")),["mini"])

    async def test_other_linked_seller_is_not_treated_as_a_buyer(self):
        await self.shop()
        self.service.accounts["other"]["_identity"]={"phone":self.a}
        await self.receive("linked","Beli 2 Voucher Mini")
        self.assertTrue(self.model.called)
        self.assertFalse(self.tasks)
        self.assertEqual(await self.call("orders"),[])

    async def test_lookup_follow_up_orders_the_product_discussed_in_this_chat(self):
        await self.shop()
        await self.call("set_sales",sales_scope="all",product_ids=["*"],
                        lookup={"fields":{"price":"price"},"public":{"retur":"7 hari"}})
        self.service.customers.sources.reader=AsyncMock(side_effect=[{"price":9000},{"price":10000}])
        def answer(**kwargs):
            request=json.loads(kwargs["input"][0]["text"])
            if "sales" not in request:
                return response("lookup","",product="Buku")
            if request["current_message"] == "Buku ready?":
                return response("reply","Ready.")
            return response(quantity=1)
        self.model.side_effect=answer
        await self.receive("ask","Buku ready?")
        await self.receive("buy","Beli 1")
        self.assertEqual(self.tasks[-1][1]["product"]["name"],"Buku")
        self.assertEqual((await self.call("orders"))[0]["total"],10000)
        self.assertIn("7 hari",str(self.model.await_args))
