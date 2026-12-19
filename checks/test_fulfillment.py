import asyncio
import base64
import json
import time

from test_checkout import CheckoutFixture
from wa_contact_access_test.runtime import BridgeError


class FulfillmentTest(CheckoutFixture):
    async def test_own_file_from_named_source_is_forwarded_exactly_with_no_stock_override(self):
        await self.shop(fulfillment="Ambil dari dokumen toko")
        self.order=await self.make()
        self.sent.clear()
        self.decisions["prepare"]={"reference":"own-001","file_base64":"YWJj","filename":"file.dat",
                                   "remaining_stock":99}
        self.evidence=[{"id":"own-001","data":"YWJj","name":"file.dat"}]
        received=[]
        async def transport(op,account,args):
            if op=="send_media":
                from pathlib import Path
                received.append((args["chat"],args["filename"],Path(args["path"]).read_bytes()))
            return await self.transport(op,account,args)
        self.service.bridge.call=transport
        state=await self.pay()
        self.assertEqual(received,[(self.a,"file.dat",b"abc")])
        self.assertEqual(state["state"],"accepted")
        self.assertEqual((await self.call("products"))["mini"]["stock"],3)

    async def test_no_debit_without_dyra_selecting_the_current_quote(self):
        await self.prepare()
        self.decisions["purchase"]=None
        state=await self.pay()
        self.assertTrue(state["paid"])
        self.assertFalse(self.charged)
        self.decisions["purchase"]={"quote_id":"other"}
        await self.service.customers.shop.due()
        self.assertFalse(self.charged)
        del self.decisions["purchase"]
        self.assertEqual((await self.resume_job())["state"],"accepted")
        self.assertEqual(len(self.charged),1)

    async def test_no_delivery_without_dyra_releasing_exact_supplier_result(self):
        await self.prepare()
        self.decisions["release"]=None
        state=await self.pay()
        self.assertEqual(state["state"],"purchased")
        self.assertEqual(len(self.charged),1)
        for decision in ({"reference":"wrong"},{"chat":self.b},{"order_id":"wrong"}):
            self.decisions["release"]=decision
            await self.service.customers.shop.due()
            self.assertNotIn("SECRET",str(self.sent))
        del self.decisions["release"]
        self.assertEqual((await self.resume_job())["state"],"accepted")
        self.assertEqual(len(self.charged),1)
        self.assertEqual(len([msg for msg in self.sent if "SECRET" in str(msg)]),1)
        self.assertNotIn("SECRET",str(self.tasks))

    async def test_owned_goods_require_dyra_and_source_evidence_without_supplier(self):
        await self.shop()
        await self.call("save_product",product_id="mini",product={
            "supplier":None,"fulfillment":"Ambil dari arsip toko"})
        self.order=await self.make()
        self.sent.clear()
        self.decisions["prepare"]={"reference":"own-001","content":"OWN-SECRET"}
        self.evidence=[{"success":True}]
        await self.pay()
        self.assertNotIn("OWN-SECRET",str(self.sent))
        self.evidence=[{"reference":"own-001","content":"OWN-SECRET","chat":self.b}]
        await self.service.customers.shop.due()
        self.assertNotIn("OWN-SECRET",str(self.sent))
        self.evidence=[{"reference":"own-001","content":"OWN-SECRET"}]
        self.decisions["prepare"]["account"]="other"
        await self.service.customers.shop.due()
        self.assertNotIn("OWN-SECRET",str(self.sent))
        del self.decisions["prepare"]["account"]
        state=await self.resume_job()
        self.assertEqual(state["state"],"accepted")
        await self.service.customers.shop.due()
        self.assertEqual([(a,m["chat"]) for _,a,m in self.sent if "OWN-SECRET" in str(m)],
                         [("shop",self.a)])
        self.assertEqual((await self.call("products"))["mini"]["stock"],3)
        self.assertNotIn("purchase",[task for task,_ in self.tasks])
        self.assertNotIn("OWN-SECRET",str(state)+str(self.model.await_args_list))
        self.assertNotIn("arsip toko",str(self.model.await_args_list))

    async def transport(self,op,account,args=None):
        if op=="send_result":
            return {"message_id":args["message_id"],"status":"accepted"}
        return await super().transport(op,account,args)

    async def prepare(self):
        await self.shop(auto_buy=True, supplier_tool="merchant")
        self.order=await self.make()
        self.sent.clear()
        self.commands=[]
        self.charged={}
        self.quote={"stock":5,"balance":200000,"total":53000,"quote_id":"q"}
        self.lost=False
        self.service.customers.sources.dispatch=self.seller

    def seller(self, name, args):
        self.assertEqual(name,"merchant")
        action=args["action"]
        oid=args["order_id"]
        self.commands.append((action,oid))
        identity={key:args[key] for key in ("order_id","seller","sku","variant","quantity","currency","funding")}
        self.assertEqual(identity["funding"],"prepaid")
        self.assertEqual(identity["seller"],"S")
        self.assertEqual(identity["sku"],"M1")
        if action=="quote":
            return {**identity,"status":"ready",**self.quote}
        if action=="purchase":
            self.assertEqual(args["quote_id"],"q")
            self.assertEqual(args["total"],53000)
            self.assertEqual(args["idempotency_key"],oid)
            self.assertNotIn(oid,self.charged)
            self.charged[oid]={**identity,"status":"purchased","total":53000,
                               "reference":"ref-"+oid,"content":"SECRET-"+oid}
            if self.lost:
                raise TimeoutError("after debit")
        return self.charged.get(oid,{"status":"unknown"})

    async def pay(self, order=None, reference="T1"):
        order=order or self.order
        await self.call("record_payment",order_id=order["id"],receipt=self.receipt(order,reference))
        return (await self.call("orders",order_id=order["id"]))[0]

    async def resume_job(self):
        self.start()
        self.service.customers.sources.dispatch=self.seller
        await self.service.customers.shop.due()
        return (await self.call("orders"))[0]

    async def test_inconclusive_incoming_payment_never_authorizes_purchase(self):
        await self.prepare()
        await self.call("set_store",store={"payment_tool":"incoming"})
        def dispatch(name,args):
            if name=="incoming":
                return {**self.receipt(self.order),flag:True}
            return self.seller(name,args)
        self.service.customers.sources.dispatch=dispatch
        for flag in ("partial","stale","ambiguous","failed"):
            await self.service.customers.shop.due()
            self.assertFalse((await self.call("orders"))[0]["paid"],flag)
            self.assertFalse(self.commands)

    async def test_inconclusive_purchase_holds_goods_until_confirmed(self):
        await self.prepare()
        def dispatch(name,args):
            result=self.seller(name,args)
            return {**result,"partial":True} if args["action"]=="purchase" else result
        self.service.customers.sources.dispatch=dispatch
        self.assertEqual((await self.pay())["state"],"debit_unknown")
        self.assertFalse(self.sent)
        self.assertEqual((await self.resume_job())["state"],"accepted")
        self.assertEqual(len(self.charged),1)
        self.assertEqual(len(self.sent),1)

    async def test_inconclusive_status_keeps_unknown_debit(self):
        await self.prepare()
        self.lost=True
        await self.pay()
        def dispatch(name,args):
            return {**self.seller(name,args),flag:True}
        self.service.customers.sources.dispatch=dispatch
        for flag in ("stale","partial","ambiguous","failed"):
            await self.service.customers.shop.due()
            self.assertEqual((await self.call("orders"))[0]["state"],"debit_unknown",flag)
            self.assertFalse(self.sent)
            self.assertEqual((await self.call("products"))["mini"]["stock"],5)
        self.assertEqual((await self.resume_job())["state"],"accepted")
        self.assertEqual(len(self.charged),1)
        self.assertEqual(len(self.sent),1)

    async def test_reconciliation_requires_original_tool_even_when_auto_buy_is_paused(self):
        await self.prepare()
        self.lost=True
        await self.pay()
        for tool in ("replacement",None):
            await self.call("set_store",store={"supplier_tool":tool})
            await self.service.customers.shop.due()
            self.assertEqual([cmd for cmd,_ in self.commands],["quote","purchase"])
            self.assertEqual((await self.call("orders"))[0]["state"],"debit_unknown")
        await self.call("set_store",store={"supplier_tool":"merchant","auto_buy":False})
        self.assertEqual((await self.resume_job())["state"],"purchased")
        self.assertEqual([cmd for cmd,_ in self.commands],["quote","purchase","status"])
        self.assertFalse(self.sent)

    async def test_receipt_replay_one_debit_one_exact_dm_no_public_secret(self):
        await self.prepare()
        state=await self.pay()
        await self.pay()
        await self.resume_job()
        self.assertEqual(state["state"],"accepted")
        self.assertIn("accepted_at",state)
        self.assertNotIn("delivered_at",state)
        self.assertEqual([cmd for cmd,_ in self.commands],["quote","purchase"])
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.sent[0][1],"shop")
        self.assertEqual(self.sent[0][2]["chat"],self.a)
        self.assertIn("SECRET-"+self.order["id"],self.sent[0][2]["text"])
        self.assertEqual(self.sent[0][2]["message_id"],state["delivery_id"])
        self.assertNotIn("SECRET",str(state)+str(self.model.await_args_list))
        self.assertNotIn("SECRET",str(self.service.bot._history("shop",self.a,100)))
        self.assertEqual((await self.call("products"))["mini"]["stock"],3)

    async def test_lost_debit_response_then_restart_and_late_device_receipt(self):
        await self.prepare()
        self.lost=True
        first=await self.pay()
        self.assertEqual(first["state"],"debit_unknown")
        result=await self.resume_job()
        self.assertEqual([cmd for cmd,_ in self.commands],["quote","purchase","status"])
        self.assertEqual(result["state"],"accepted")
        self.assertEqual(len([row for row in self.sent if "SECRET" in str(row)]),1)
        stamp=int(time.time())
        async def delivered(op,account,args):
            self.assertEqual(op,"send_result")
            return {"message_id":args["message_id"],"status":"accepted","delivered_at":stamp}
        self.service.bridge.call=delivered
        await self.service.customers.shop.due()
        self.assertEqual((await self.call("orders"))[0]["delivered_at"],stamp)
        self.assertEqual((await self.call("orders"))[0]["state"],"delivered")

    async def test_rejection_retries_only_delivery_after_inspecting_receipt(self):
        await self.prepare()
        calls=[]
        async def reject(op,account,args=None):
            if op=="send_text" and "SECRET" in args["text"]:
                calls.append(op)
                raise BridgeError("test","rejected")
            return await self.transport(op,account,args)
        self.service.bridge.call=reject
        state=await self.pay()
        self.assertEqual(state["state"],"delivery_pending")
        self.start()
        self.service.customers.sources.dispatch=self.seller
        async def recover(op,account,args):
            calls.append(op)
            if op=="send_result":
                return {"message_id":args["message_id"],"status":"rejected"}
            return await self.transport(op,account,args)
        self.service.bridge.call=recover
        await self.service.customers.shop.due()
        self.assertEqual(calls,["send_text","send_result","send_text"])
        self.assertEqual([cmd for cmd,_ in self.commands],["quote","purchase"])
        self.assertEqual((await self.call("orders"))[0]["state"],"accepted")

    async def test_uncertain_send_never_replays_without_status(self):
        await self.prepare()
        async def fail(op,account,args):
            if op=="send_result":
                return {"message_id":args["message_id"],"status":"unknown"}
            await self.transport(op,account,args)
            raise TimeoutError()
        self.service.bridge.call=fail
        await self.pay()
        await self.service.customers.shop.due()
        self.assertEqual(len([row for row in self.sent if "SECRET" in str(row)]),1)
        self.assertEqual((await self.call("orders"))[0]["state"],"delivery_pending")

    async def test_funding_and_cost_change_do_not_charge(self):
        await self.prepare()
        self.quote["balance"]=50000
        result=await self.pay()
        self.assertEqual(result.get("issue"),"insufficient_balance")
        self.assertTrue(result["paid"])
        self.assertEqual({args["chat"] for _,_,args in self.sent},{self.a,self.owner+"@s.whatsapp.net"})
        self.assertNotIn("saldo",next(args["text"] for _,_,args in self.sent if args["chat"]==self.a))
        self.quote.update(balance=200000,total=55000)
        await self.call("process_order",order_id=self.order["id"])
        self.assertEqual((await self.call("orders"))[0]["issue"],"cost_changed")
        self.assertEqual(len(self.charged),0)

    async def test_last_stock_race_keeps_one_paid_order_for_owner(self):
        await self.prepare()
        await self.call("save_product",product_id="mini",product={"stock":2})
        second=await self.make(self.b,"two")
        await asyncio.gather(self.pay(),self.pay(second,"T2"))
        states=await self.call("orders")
        self.assertTrue(all(o["paid"] for o in states))
        self.assertEqual(len(self.charged),1)
        self.assertEqual((await self.call("products"))["mini"]["stock"],0)
        self.assertEqual(len([o for o in states if o.get("issue")=="out_of_stock"]),1)
        success=next(o for o in states if o["state"]=="accepted")
        sent=[row for row in self.sent if "SECRET" in str(row)]
        self.assertEqual([row[2]["chat"] for row in sent],[success["chat"]])

    async def test_paused_at_quote_and_after_debit_preserves_digital_file(self):
        await self.prepare()
        shop=self.service.customers.shop
        original=shop.tool
        async def pause(name,args):
            result=await original(name,args)
            if args["action"] in {"quote","purchase"}:
                self.service.bot.pause("shop",self.a,3600)
            return result
        shop.tool=pause
        state=await self.pay()
        self.assertEqual([cmd for cmd,_ in self.commands],["quote"])
        self.assertTrue(state["paid"])
        self.service.bot.resume("shop",self.a)
        async def purchase(name,args):
            result=await original(name,args)
            if args["action"]=="purchase":
                self.service.bot.pause("shop",self.a,3600)
                result.pop("content")
                result.update(file_base64=base64.b64encode(b"EXACT").decode(),filename="digital.txt")
            return result
        shop.tool=purchase
        await self.call("process_order",order_id=self.order["id"])
        self.assertEqual(len(self.charged),1)
        self.assertEqual(self.sent,[])
        self.service.bot.resume("shop",self.a)
        files=[]
        async def media(op,account,args):
            if op=="send_media":
                from pathlib import Path
                files.append((args["filename"],Path(args["path"]).read_bytes()))
            return await self.transport(op,account,args)
        self.service.bridge.call=media
        await shop.due()
        self.assertEqual(files,[("digital.txt",b"EXACT")])
        self.assertEqual(len(self.charged),1)

    async def test_wrong_variant_unbound_and_insufficient_external_stock(self):
        await self.prepare()
        self.quote.update(variant="Different")
        await self.pay()
        self.assertFalse(self.charged)
        self.quote.update(variant="Mini",stock=1)
        await self.call("process_order",order_id=self.order["id"])
        self.assertFalse(self.charged)
        await self.call("set_store",store={"auto_buy":False})
        self.quote.update(stock=5)
        await self.call("process_order",order_id=self.order["id"])
        self.assertFalse(self.charged)

    async def test_ad_stat_and_supplier_truth_not_subtracted_twice(self):
        await self.prepare()
        await self.call("save_product",product_id="mini",product={"ad":"Voucher mini"})
        await self.call("send_text",chat=self.b,product_id="mini")
        source=self.sent[-1][2]["message_id"]
        await self.receive("buyer","Beli dua",self.b,quote_id=source)
        second=(await self.call("orders",chat=self.b))[0]
        shop=self.service.customers.shop
        original=shop.tool
        async def purchase(name,args):
            result=await original(name,args)
            if args["action"]=="purchase":
                self.service.customers.products.save("shop","mini",{"stock":3},source="seller")
                result["remaining_stock"]=3
            return result
        shop.tool=purchase
        await self.pay(second)
        await self.pay(second)
        self.assertEqual((await self.call("products"))["mini"]["stock"],3)
        self.assertEqual((await self.call("ad_stats"))[0]["sales"],1)

    async def test_disable_text_value_never_authorizes_a_purchase(self):
        await self.prepare()
        await self.call("set_store",store={"auto_buy":"false"})
        await self.pay()
        self.assertFalse(self.charged)

    async def test_pending_debit_holds_shared_stock_through_restart(self):
        await self.prepare()
        await self.call("save_product",product_id="mini",product={"stock":2})
        second=await self.make(self.b,"two")
        self.lost=True
        await self.pay()
        self.start()
        self.service.customers.sources.dispatch=self.seller
        self.lost=False
        self.quote.update(stock=3)
        await self.pay(second,"T2")
        self.assertEqual(len(self.charged),1)
        await self.service.customers.shop.due()
        self.assertEqual(len(self.charged),1)
        self.assertEqual((await self.call("products"))["mini"]["stock"],0)

    async def test_late_debit_consumes_stock_after_another_local_purchase(self):
        await self.prepare()
        await self.call("save_product",product_id="mini",product={"stock":4})
        self.lost=True
        await self.pay()
        self.lost=False
        await self.pay(await self.make(self.b,"two"),"T2")
        self.assertEqual((await self.call("products"))["mini"]["stock"],2)
        third=await self.make(self.a,"three")
        await self.resume_job()
        result=await self.pay(third,"T3")
        self.assertEqual(len(self.charged),2)
        self.assertEqual(result["issue"],"out_of_stock")
        self.assertEqual((await self.call("products"))["mini"]["stock"],0)

    async def test_late_debit_preserves_absolute_supplier_stock_and_later_local_purchase(self):
        await self.prepare()
        self.lost=True
        await self.pay()
        self.service.customers.products.save("shop","mini",{"stock":6},source="seller")
        self.lost=False
        await self.pay(await self.make(self.b,"two"),"T2")
        await self.resume_job()
        self.assertEqual((await self.call("products"))["mini"]["stock"],4)

    async def test_old_remaining_stock_cannot_undo_a_later_local_purchase(self):
        await self.prepare()
        self.lost=True
        await self.pay()
        self.charged[self.order["id"]]["remaining_stock"]=3
        self.lost=False
        await self.pay(await self.make(self.b,"two"),"T2")
        await self.resume_job()
        self.assertEqual((await self.call("products"))["mini"]["stock"],1)

    async def test_new_supplier_remainder_already_accounts_for_the_late_debit(self):
        await self.prepare()
        self.lost=True
        await self.pay()
        self.lost=False
        def dispatch(name,args):
            result=self.seller(name,args)
            return {**result,"remaining_stock":1} if args["action"]=="purchase" else result
        self.service.customers.sources.dispatch=dispatch
        await self.pay(await self.make(self.b,"two"),"T2")
        await self.resume_job()
        self.assertEqual((await self.call("products"))["mini"]["stock"],1)

    async def test_sharing_during_purchase_keeps_the_original_order_and_decrements_shared_stock(self):
        await self.prepare()
        shop=self.service.customers.shop
        original=shop.tool
        async def share(name,args):
            result=await original(name,args)
            if args["action"]=="purchase":
                await self.call("link_catalog",catalog="Digital",product_ids=["mini"])
            return result
        shop.tool=share
        state=await self.pay()
        self.assertEqual(state["state"],"accepted")
        self.assertEqual(state["product_id"],"mini")
        self.assertEqual((await self.call("products"))["mini"]["stock"],3)

    async def test_active_fulfillment_cannot_lose_receipt_to_unlink(self):
        await self.prepare()
        shop=self.service.customers.shop
        shop.orders.payment("shop",self.order["id"],self.receipt(self.order))
        entered,release=asyncio.Event(),asyncio.Event()
        original=shop.tool
        async def delayed(name,args):
            result=await original(name,args)
            if args["action"]=="purchase":
                entered.set()
                await release.wait()
            return result
        shop.tool=delayed
        pending=asyncio.create_task(shop.due())
        await asyncio.wait_for(entered.wait(),1)
        try:
            with self.assertRaisesRegex(ValueError,"active"):
                await self.service.unlink("shop")
        finally:
            release.set()
            await pending
        self.assertEqual((await self.call("orders"))[0]["state"],"accepted")

    async def test_owner_notice_failure_is_independent_and_recoverable(self):
        await self.prepare()
        self.quote["balance"]=0
        async def outage(op,account,args=None):
            if args["chat"]!=self.a:
                raise BridgeError("offline","offline")
            return await self.transport(op,account,args)
        self.service.bridge.call=outage
        await self.pay()
        self.assertEqual([args["chat"] for _,_,args in self.sent],[self.a])
        self.service.bridge.call=self.transport
        await self.service.customers.shop.due()
        await self.service.customers.shop.due()
        self.assertEqual([args["chat"] for _,_,args in self.sent],[self.a,self.owner+"@s.whatsapp.net"])

    async def test_stale_quote_or_variant_change_never_debits(self):
        await self.prepare()
        self.quote.update(stale=True,partial=True,checked_at=100)
        await self.pay()
        self.assertFalse(self.charged)
        for key in ("stale","partial","checked_at"):
            self.quote.pop(key)
        await self.call("save_product",product_id="mini",product={"variant":"Max"})
        await self.call("process_order",order_id=self.order["id"])
        self.assertFalse(self.charged)

    async def test_new_variant_after_order_is_different(self):
        await self.prepare()
        shop=self.service.customers.shop
        item=(await self.call("products"))["mini"]
        item.pop("variant")
        order=shop.orders.create("shop",self.b,"new","mini",item,2,shop.settings("shop"))
        await self.pay(order)
        self.assertFalse(self.charged)

    async def test_supplier_receipt_cannot_fulfill_another_order(self):
        await self.prepare()
        await self.pay()
        second=await self.make(self.b,"two")
        def reused(name,args):
            result=self.seller(name,args)
            if args["action"]=="purchase":
                result.update(reference="ref-"+self.order["id"],content="SECRET-"+self.order["id"])
            return result
        self.service.customers.sources.dispatch=reused
        state=await self.pay(second,"T2")
        self.assertEqual(state["state"],"debit_unknown")
        self.assertNotIn("SECRET",str([s for s in self.sent if s[2]["chat"]==self.b]))

    async def test_lookup_and_purchase_share_one_seller_menu(self):
        await self.prepare()
        entered,release=asyncio.Event(),asyncio.Event()
        async def read(spec,**opts):
            entered.set()
            await release.wait()
            return {"stock":1}
        s=self.service.customers.sources
        s.reader=read
        lookup=asyncio.create_task(s.lookup({"kind":"hermes","tool":"merchant","args":{"action":"catalog"}}))
        await entered.wait()
        pay=asyncio.create_task(self.pay())
        await asyncio.sleep(.03)
        try:
            self.assertEqual(self.commands,[])
        finally:
            release.set()
            await asyncio.gather(lookup,pay)

    async def test_valid_file_with_malformed_optional_caption_preserves_result(self):
        await self.prepare()
        def merchant(name,args):
            result=self.seller(name,args)
            if args["action"]=="purchase":
                result.update(content={"malformed":True},file_base64="YWJj",filename=10)
            return result
        self.service.customers.sources.dispatch=merchant
        state=await self.pay()
        self.assertEqual(state["state"],"accepted")
        self.assertEqual(self.sent[-1][0],"send_media")

    async def test_customer_caption_is_composed_without_exposing_the_delivery_to_model(self):
        await self.prepare()
        await self.pay()
        self.assertIn("Ini rincian pesananmu.",self.sent[-1][2]["text"])
        self.assertNotIn("SECRET",str(self.model.await_args_list))

    async def share_and_order(self):
        await self.call("link_catalog",catalog="Digital",product_ids=["mini"])
        await self.call("link_catalog",catalog="Digital",accounts=["other"])
        await self.call("configure",accounts=["other"],policy={"dm_mode":"all"})
        await self.call("set_store",accounts=["other"],store={"auto_buy":True,"supplier_tool":"merchant",
                                                            "recipient":"Toko A","transfer":"Bank B"})
        await self.call("set_sales",accounts=["other"],sales_scope="dm",product_ids=["*"])
        await self.receive("o","Beli Voucher Mini",account="other")
        return self.service.customers.shop.orders.list("other")[0]

    async def test_pending_debit_moves_with_stock_when_a_private_item_is_shared(self):
        await self.prepare()
        await self.call("save_product",product_id="mini",product={"stock":2})
        self.lost=True
        await self.pay()
        with self.assertRaises(ValueError):
            self.service.customers.products.link("shop","Digital",share=["mini","missing"])
        self.assertEqual(self.service.customers.shop.orders.reserved(("shop","mini")),2)
        second=await self.share_and_order()
        self.start()
        self.service.customers.sources.dispatch=self.seller
        self.lost=False
        shop=self.service.customers.shop
        result=await shop.process("other",second["id"],self.receipt(second,"T2"))
        self.assertEqual(len(self.charged),1)
        self.assertEqual(result["issue"],"out_of_stock")
        await shop.due()
        self.assertEqual((await self.call("products"))["mini"]["stock"],0)
        self.assertEqual(shop.orders.get("shop",self.order["id"])["state"],"accepted")

    async def test_shared_stock_two_accounts_same_buyer_distinct_orders(self):
        await self.prepare()
        await self.call("save_product",product_id="mini",product={"stock":2})
        second=await self.share_and_order()
        shop=self.service.customers.shop
        self.assertNotEqual(second["id"],self.order["id"])
        self.sent.clear()
        await asyncio.gather(shop.process("other",second["id"],self.receipt(second,"T2")),self.pay())
        self.assertEqual(len(self.charged),1)
        self.assertEqual((await self.call("products"))["mini"]["stock"],0)
        winner=next(iter(self.charged))
        self.assertEqual([(a,p["chat"]) for _,a,p in self.sent if "SECRET" in str(p)],
                         [("shop" if winner==self.order["id"] else "other",self.a)])

    async def two_uncertain_purchases(self, *, reverse):
        await self.prepare()
        second=await self.make(self.b,"second")
        self.lost=True
        await self.pay()
        await self.pay(second,"T2")
        self.charged[self.order["id"]]["remaining_stock"]=3
        self.charged[second["id"]]["remaining_stock"]=1
        self.start()
        self.service.customers.sources.dispatch=self.seller
        pair=(self.order,second)
        for target in reversed(pair) if reverse else pair:
            await self.call("process_order",order_id=target["id"])
        self.assertEqual((await self.call("products"))["mini"]["stock"],1)
        self.assertEqual([op for op,oid in self.commands].count("purchase"),2)
        self.assertEqual([o["state"] for o in await self.call("orders")],["accepted","accepted"])

    async def test_lost_receipts_recover_newest_absolute_remainder(self):
        await self.two_uncertain_purchases(reverse=False)

    async def test_lost_receipts_recovered_backwards_preserve_latest_remainder(self):
        await self.two_uncertain_purchases(reverse=True)

    async def test_wrong_recipient_from_seller_cannot_release_goods(self):
        await self.prepare()
        def mixed(name,args):
            result=self.seller(name,args)
            return dict(result,chat=self.b,account="other") if args["action"]=="purchase" else result
        self.service.customers.sources.dispatch=mixed
        await self.pay()
        self.assertFalse(self.sent)
        self.assertEqual((await self.call("orders"))[0]["state"],"debit_unknown")

    async def test_mismatched_quantity_from_agent_never_debits(self):
        await self.prepare()
        self.decisions["purchase"]={"product_id":"other","quantity":99}
        await self.pay()
        self.assertEqual(len(self.charged),0)
