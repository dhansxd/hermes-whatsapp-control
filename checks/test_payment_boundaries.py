import asyncio
import base64
import time
from types import SimpleNamespace

from test_checkout import CheckoutFixture, PNG


class PaymentBoundaries(CheckoutFixture):
    async def image(self, **options):
        await self.shop(**options)
        async def bridge(op,account,args=None):
            if op == "download_media":
                path=self.root/"bridge"/"media"/(args["id"]+".png")
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(PNG)
                return {"path":str(path)}
            return await self.transport(op,account,args)
        self.service.bridge.call=bridge

    async def test_late_proof_targets_original_not_another_open_order(self):
        await self.image()
        a=await self.make()
        b=await self.make(mid="b")
        await self.call("record_payment", order_id=a["id"],receipt=self.receipt(a))
        self.model.return_value=SimpleNamespace(parsed=self.receipt(a))
        await self.receive("p",a["id"],media={"type":"image"},quote_id=a["payment_message_id"])
        self.assertNotIn("proof",(await self.call("orders",order_id=b["id"]))[0])
        self.assertIn("proof",(await self.call("orders",order_id=a["id"]))[0])

    async def test_payment_caption_notifies_owner_once(self):
        await self.image()
        a=await self.make()
        await self.call("set_sales",sales_scope="all",product_ids=["*"], notify_on=["payment"])
        self.model.return_value=SimpleNamespace(parsed=self.receipt(a))
        self.sent.clear()
        for _ in range(2):
            await self.receive("p","sudah transfer",media={"type":"image"})
        self.assertEqual([args["chat"] for _,_,args in self.sent].count(self.owner+"@s.whatsapp.net"),1)

    async def test_merchant_and_ocr_revocation(self):
        await self.image(payment_tool="receipt_A",proof_tool="ocr_A")
        a=await self.make()
        await self.call("set_store",store={"payment_tool":None,"proof_tool":None})
        calls=[]
        def dispatch(name,args):
            calls.append(name)
            return self.receipt(a)
        self.service.customers.sources.dispatch=dispatch
        await self.receive("p","sudah transfer",media={"type":"image"})
        await self.service.customers.shop.due()
        self.assertEqual(calls,[])
        self.assertFalse((await self.call("orders"))[0]["paid"])

    async def test_no_supplier_qr_and_no_ambiguous_code(self):
        await self.shop(qris_tool="code")
        for i,extra in enumerate([{"purpose":"supplier_topup"},{"ambiguous":True}]):
            self.service.customers.sources.dispatch=lambda name,args: {
                **args,"image_base64":base64.b64encode(PNG).decode(),**extra}
            await self.make(mid=str(i))
            self.assertFalse(self.sent)

    async def test_lid_resolution_preserves_order_and_its_buyer(self):
        await self.image()
        lid="4025@lid"
        a=await self.make(lid)
        self.model.return_value=SimpleNamespace(parsed=self.receipt(a))
        await self.receive("p","",lid,media={"type":"image"},sender_alt=self.a,quote_id=a["payment_message_id"])
        for chat in (lid,self.a):
            self.assertIn("proof",(await self.call("orders",chat=chat))[0])
        await self.receive("new","Hai",lid,sender_alt=self.b)
        self.assertEqual(await self.call("orders",chat=self.b),[])

    async def test_batched_receipts_each_read_once(self):
        await self.image(proof_tool="ocr")
        a=await self.make()
        b=await self.make(mid="b")
        await self.call("set_flow",flow_scope="dm",batch_ms=20)
        calls=[]
        def dispatch(name,args):
            calls.append(name)
            return self.receipt(a)
        self.service.customers.sources.dispatch=dispatch
        for i,order in enumerate([a,b]):
            self.service.on_event(self.event("p"+str(i),"",media={"type":"image"},quote_id=order["payment_message_id"]))
        await asyncio.gather(*list(self.service.jobs))
        self.assertEqual(calls,["ocr","ocr"])

    async def test_merchant_failure_with_matching_fields_cannot_pay(self):
        await self.shop(payment_tool="incoming")
        a=await self.make()
        self.service.customers.sources.dispatch=lambda *_: {
            **self.receipt(a),"success":False,"error":"disputed"}
        await self.service.customers.shop.due()
        self.assertFalse((await self.call("orders"))[0]["paid"])

    async def test_owner_change_during_dynamic_invoice(self):
        await self.shop(qris_tool="invoice")
        async def delayed(name,args):
            await self.call("clear_sales",sales_scope="all")
            return {**args,"image_base64":base64.b64encode(PNG).decode()}
        self.service.customers.shop.tool=delayed
        await self.make()
        self.assertEqual(self.sent,[])

    async def test_gateway_error_does_not_overwrite_an_owner_receipt(self):
        await self.shop(payment_tool="incoming")
        a=await self.make()
        async def delayed(name,args):
            await self.call("record_payment",order_id=a["id"],receipt=self.receipt(a))
            raise RuntimeError()
        self.service.customers.shop.tool=delayed
        await self.service.customers.shop.due()
        self.assertIsNone((await self.call("orders"))[0].get("issue"))

    async def test_no_proof_forwarded_if_store_disabled_during_batch(self):
        await self.image()
        await self.make()
        await self.call("set_flow",flow_scope="dm",batch_ms=60)
        self.model.reset_mock()
        self.service.on_event(self.event("p","",media={"type":"document"}))
        await asyncio.sleep(.02)
        await self.call("clear_store")
        await asyncio.gather(*list(self.service.jobs))
        self.model.assert_not_called()
