import asyncio
import base64
import time
from types import SimpleNamespace
from unittest.mock import patch

from test_checkout import CheckoutFixture, PNG
from wa_contact_access_test import dyra


class PaymentBoundaries(CheckoutFixture):
    async def test_group_payment_claim_goes_only_to_originating_buyer_dm(self):
        await self.image()
        me="15550100881@s.whatsapp.net"
        routing=dict(sender=self.b,self_ids=[me],mentions=[me])
        await self.receive("buy","Beli 2 Voucher Mini",self.group,**routing)
        self.assertEqual(len(await self.call("orders",chat=self.b)),1)
        order=(await self.call("orders",chat=self.b))[0]
        self.sent.clear()
        self.model.reset_mock()
        self.decisions["proof"]={"fields":self.receipt(order)}
        await self.receive("proof","sudah transfer",self.group,media={"type":"image"},**routing)
        self.assertEqual(self.proofs,[PNG])
        self.assertEqual(self.tasks[-1][1]["order_id"],order["id"])
        self.assertFalse(self.model.called)
        self.assertEqual([msg["chat"] for _,_,msg in self.sent],[self.b])
        self.service.bot.pause("shop",self.b,3600)
        await self.receive("paused","sudah transfer",self.group,media={"type":"image"},**routing)
        self.assertEqual(len(self.proofs),1)
        self.assertFalse(self.model.called)
        self.assertEqual(len(self.sent),1)

    async def test_report_with_open_order_stays_private_but_payment_question_is_chat(self):
        await self.shop()
        order=await self.make()
        self.model.return_value=SimpleNamespace(parsed={"action":"reply","text":"Bisa."})
        await self.receive("q","Bagaimana cara bayar?")
        self.assertEqual(self.sent[-1][2]["text"],"Bisa.")
        await self.receive("claim","Sudah saya transfer REF-PRIVATE")
        self.assertNotIn("REF-PRIVATE",str(self.model.await_args_list))
        self.assertEqual(self.tasks[-1][0],"proof")
        self.assertEqual(self.tasks[-1][1]["order_id"],order["id"])
        self.assertIn("REF-PRIVATE",self.tasks[-1][1]["report"])
        self.assertFalse((await self.call("orders"))[0]["paid"])

    async def test_changed_price_while_dyra_works_blocks_outdated_invoice(self):
        await self.shop()
        loop = asyncio.get_running_loop()
        def reprice(*args,**kwargs):
            result=self.request(*args,**kwargs)
            asyncio.run_coroutine_threadsafe(
                self.call("save_product",product_id="mini",product={"price":9000}),loop).result(2)
            return result
        self.enterContext(patch.object(dyra,"request",reprice))
        await self.receive("buy","Beli 2 Voucher Mini")
        self.assertNotIn("72.000",str(self.sent))
        self.assertEqual(self.tasks[0][0],"invoice")

    async def test_merchant_receipt_requires_dyra_decision_for_that_payment(self):
        await self.shop(payment_tool="incoming")
        a=await self.make()
        self.service.customers.sources.dispatch=lambda *_: self.receipt(a)
        for decision in (None,{"reference":"different"},{"account":"other"},{"action":"review"}):
            self.decisions["payment"]=decision
            await self.service.customers.shop.due()
            self.assertFalse((await self.call("orders"))[0]["paid"])
        del self.decisions["payment"]
        await self.service.customers.shop.due()
        self.assertTrue((await self.call("orders"))[0]["paid"])

    async def test_owner_payment_record_awaits_dyra_across_restart(self):
        await self.shop()
        a=await self.make()
        self.decisions["payment"]=None
        await self.call("record_payment",order_id=a["id"],receipt=self.receipt(a))
        self.assertFalse((await self.call("orders"))[0]["paid"])
        self.start()
        del self.decisions["payment"]
        await self.service.customers.shop.due()
        self.assertTrue((await self.call("orders"))[0]["paid"])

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

    async def test_payment_report_cannot_fall_through_to_guest_image_model(self):
        await self.image()
        await self.call("configure",policy={"image_enabled":True})
        order=await self.make()
        await self.call("record_payment",order_id=order["id"],receipt=self.receipt(order))
        self.model.reset_mock()
        await self.receive("late","sudah saya transfer",media={"type":"image"})
        await self.receive("group","sudah saya transfer "+order["id"],self.group,
                           media={"type":"image"},**self.mention)
        self.model.assert_not_called()

    async def test_unavailable_reader_still_reports_to_agent(self):
        await self.image(proof_tool="offline")
        await self.make()
        await self.receive("proof","sudah transfer",media={"type":"image"})
        self.assertEqual(self.tasks[-1][0],"proof")
        self.assertTrue(self.tasks[-1][1]["reader_unavailable"])
        self.assertFalse((await self.call("orders"))[0]["paid"])

    async def test_proof_before_order_does_not_enter_the_chatbot(self):
        await self.image()
        await self.call("configure",policy={"image_enabled":True})
        await self.receive("early","sudah transfer PRIVATE",media={"type":"image"})
        self.model.assert_not_called()
        self.assertNotIn("PRIVATE",str(self.sent))

    async def test_quoted_payment_attachment_never_reaches_guest_even_after_restart(self):
        await self.image()
        await self.call("configure",policy={"image_enabled":True})
        await self.make()
        await self.receive("slip","sudah transfer",media={"type":"image"})
        self.start()
        await self.image()
        self.model.reset_mock()
        self.model.return_value=SimpleNamespace(parsed={"action":"reply","text":"Sebentar."})
        await self.receive("quoted","Gimana?",media={"type":"image","quoted":True},quote_id="slip",
                           quote_author=self.a)
        self.assertEqual(len(self.model.await_args.kwargs["input"]),1)
        self.assertNotIn("PNG",str(self.model.await_args))
