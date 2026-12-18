import asyncio
import base64
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

from control_fixture import ControlFixture

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def response(action="order", text="Ini rincian pesananmu.", **fields):
    return SimpleNamespace(parsed={"action":action, "text":text, **fields})


class CheckoutFixture(ControlFixture):
    async def shop(self, **settings):
        await self.call("configure", policy={"dm_mode":"all", "group_mode":"all","require_mention":False})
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
        self.assertNotIn("order",self.model.await_args.kwargs["json_schema"]["properties"]["action"]["enum"])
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
        self.model.return_value=SimpleNamespace(parsed=proof)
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
        self.assertEqual(self.model.await_count,2)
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
