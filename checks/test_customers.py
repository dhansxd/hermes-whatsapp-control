import json
import time

from control_fixture import ControlFixture


class CustomerTest(ControlFixture):
    async def transport(self, op, account, args=None):
        if op == "style_samples":
            return []
        return await super().transport(op, account, args)

    async def test_inbox_observes_only_selected_conversations_without_enabling_replies(self):
        await self.receive("untracked", "mas?")
        await self.call("set_inbox", chat=self.a)
        await self.receive("1", "harga, foto dan COD?", self.lid, sender_alt=self.a)
        await self.receive("2", "bocor?", self.b)
        await self.receive("3", "18 juta", self.a, from_me=True, manual_outbound=True)
        self.start()
        item, = await self.call("inbox")
        self.assertEqual([item["chat"], item["open_topics"]], [self.a, ["photo", "cod"]])
        self.assertEqual(len(await self.call("search_inbox", chat=self.a)), 2)
        self.assertEqual((await self.call("learn_style", chat=self.a, days=30))[self.a]["sample_count"], 1)
        await self.call("update_customer", chat=self.a, note="khusus pemilik", labels=["nego"], state="done")
        self.assertEqual((await self.call("inbox", state="done"))[0]["labels"], ["nego"])
        self.assertEqual(await self.call("inbox", accounts=["other"]), [])
        await self.call("clear_inbox", chat=self.a)
        await self.receive("4", "ready?")
        self.assertEqual(await self.call("search_inbox", query="ready"), [])
        self.assertFalse(self.model.called)
        self.assertFalse(self.sent)

    async def test_inbox_excludes_owner_other_accounts_replays_and_disabled_history(self):
        await self.call("set_inbox", inbox_scope="dm")
        await self.receive("owner", "halo", self.owner+"@s.whatsapp.net")
        await self.receive("old", "halo", live=False)
        await self.receive("dupe", "berapa?")
        await self.receive("dupe", "berapa?")
        await self.receive("unknown", "private", media={"view_once":True})
        self.assertEqual(len(await self.call("search_inbox")), 1)
        await self.call("configure", policy={"history_limit":0})
        await self.receive("disabled", "new")
        self.assertEqual(await self.call("search_inbox"), [])

    async def test_inbox_successful_sends_and_private_drafts(self):
        await self.call("set_inbox", chat=self.a)
        await self.call("configure", policy={"dm_mode":"all"})
        await self.receive("guest", "masih ada?")
        self.assertEqual((await self.call("inbox"))[0]["state"], "waiting_customer")
        await self.call("send_text", chat=self.a, text="Harga 18 juta")
        self.assertEqual(len(await self.call("search_inbox")), 3)
        draft = await self.call("draft_context", chat=self.a)
        self.assertEqual(len(draft["messages"]), 3)
        self.assertEqual(len(self.sent), 2)

    async def test_product_owner_tool_and_guest_boundaries(self):
        await self.call("save_product", product_id="vh", product={"name":"Vario", "color":"Hitam",
                        "cost":13000000, "private":"supplier x", "price":18000000})
        await self.call("save_product", product_id="vp", product={"name":"Vario", "color":"Putih", "price":17000000})
        self.assertEqual((await self.call("products"))["vh"]["cost"],13000000)
        await self.call("update_customer", chat=self.a, product_id="vh", agreement="DP 2 juta", note="min 16jt")
        await self.call("set_sales", chat=self.a, product_ids=["vh","vp"], notify_on=["payment"])
        await self.call("configure", policy={"dm_mode":"all"})
        await self.receive("1", "mau bayar DP Vario hitam")
        await self.receive("1", "mau bayar DP Vario hitam")
        info = str(self.model.await_args)
        self.assertIn("DP 2 juta", info)
        self.assertIn("18000000", info)
        self.assertNotRegex(info, "13000000|supplier|16jt|17000000")
        notices = [args for _,_,args in self.sent if args["chat"] == self.owner+"@s.whatsapp.net"]
        self.assertEqual(len(notices),1)
        self.assertIn("belum", notices[0]["text"].lower())
        await self.receive("2", "Hitam?", self.b)
        self.assertNotRegex(str(self.model.await_args), "18000000|DP 2 juta")
        await self.call("save_product", product_id="vh", product={"availability":"sold"})
        await self.receive("3", "ready?")
        self.assertIn("sold", str(self.model.await_args))
        self.assertNotIn("vh", await self.call("products", accounts=["other"]))

    async def test_inbox_never_retains_the_owner_command_chat(self):
        await self.call("set_inbox",inbox_scope="all")
        owner = self.owner+"@s.whatsapp.net"
        await self.receive("p", "private", self.lid, sender_alt=owner, from_me=True, manual_outbound=True)
        await self.call("send_text", chat=owner, text="private reminder")
        self.assertFalse(await self.call("search_inbox"))

    async def test_inbox_outbound_lid_uses_verified_recipient_and_excludes_owner(self):
        await self.call("set_inbox", inbox_scope="all")
        phone = self.owner + "@s.whatsapp.net"

        async def contacts(op, account, args=None):
            if op == "contacts":
                return [{"id": self.lid, "phone": phone}]
            return await self.transport(op, account, args)

        self.service.bridge.call = contacts
        await self.call("send_text", chat=self.lid, text="owner-private")
        phone = self.b
        await self.call("send_text", chat=self.lid, text="customer")
        self.assertEqual([args["chat"] for _, _, args in self.sent], [self.lid, self.lid])
        messages = await self.call("search_inbox")
        self.assertEqual([(row["chat"], row["text"]) for row in messages], [(self.b, "customer")])

    async def test_inbox_paired_accounts_are_not_buyers_but_keep_normal_replies(self):
        self.service.accounts["other"]["_identity"] = {"phone": self.a, "lid": self.lid}
        await self.call("configure", policy={"dm_mode":"all", "group_mode":"all", "require_mention":False})
        await self.call("set_inbox", inbox_scope="all")
        await self.call("save_product", product_id="vh", product={"name":"Hitam", "ad":"Vario Hitam"})
        await self.call("set_sales", sales_scope="all", product_ids=["vh"])
        await self.call("send_text", chat=self.group, product_id="vh")
        source = self.sent[-1][2]["message_id"]
        await self.receive("paired", "Hitam?", self.lid, sender_alt=self.a)
        await self.receive("quoted", "Hitam?", self.group, sender=self.a, quote_id=source)
        await self.call("send_text", chat=self.a, text="internal")
        await self.receive("normal", "Hitam?", self.b)
        self.assertEqual([args["chat"] for _, _, args in self.sent],
                         [self.group, self.lid, self.group, self.a, self.b])
        self.assertEqual([row["chat"] for row in await self.call("search_inbox")], [self.b, self.b])
        self.assertIsNone((await self.call("draft_context", chat=self.a))["product_id"])
        self.assertEqual((await self.call("ad_stats"))[0]["buyers"], 0)

    async def test_product_group_lid_never_inherits_dm_buyer(self):
        await self.call("configure", policy={"dm_mode":"all", "group_mode":"all", "require_mention":False})
        await self.receive("old", "Hello", self.lid, sender_alt=self.a)

        async def moved(op, account, args=None):
            if op == "contacts":
                return [{"id": self.b, "lid": self.lid, "phone": self.b}]
            return await self.transport(op, account, args)

        self.service.bridge.call = moved
        await self.call("set_inbox", chat=self.group)
        await self.call("save_product", product_id="vh", product={"name":"Hitam", "ad":"Vario Hitam"})
        await self.call("set_sales", chat=self.group, product_ids=["vh"])
        await self.call("update_customer", chat=self.group, sender=self.a, product_id="vh", agreement="A only")
        await self.call("send_text", chat=self.group, product_id="vh")
        source = self.sent[-1][2]["message_id"]
        await self.receive("a", "A history", self.group, sender=self.a, quote_id=source)
        self.assertIn("A only", str(self.model.await_args))
        await self.receive("unresolved", "Hitam?", self.group, sender=self.lid, quote_id=source)
        message = json.loads(self.model.await_args.kwargs["input"][0]["text"])
        self.assertNotIn("agreement", message["sales"])
        self.assertEqual(message["prior_turns"], [])
        messages = await self.call("search_inbox", chat=self.group)
        self.assertCountEqual([row["sender"] for row in messages], [self.a, self.a, self.lid, self.lid])
        self.assertEqual((await self.call("ad_stats"))[0]["buyers"], 2)

    async def test_product_group_buyer_identity_prefers_current_phone(self):
        await self.call("configure", policy={"dm_mode":"all","group_mode":"all","require_mention":False})
        await self.receive("verify", "hello", self.lid, sender_alt=self.a)
        await self.call("set_inbox", chat=self.group)
        await self.call("save_product",product_id="vh", product={"name":"Hitam"})
        await self.call("set_sales",chat=self.group,product_ids=["vh"])
        await self.call("update_customer",chat=self.group,sender=self.a,product_id="vh",agreement="A agreement")
        await self.receive("switch","Hitam",self.group,sender=self.lid,sender_alt=self.b)
        self.assertNotIn("A agreement", str(self.model.await_args))
        self.assertEqual((await self.call("inbox",state="waiting_customer"))[0]["sender"],self.b)

    async def test_inbox_update_uses_current_directory_not_previous_lid_owner(self):
        await self.call("configure", policy={"dm_mode":"all"})
        await self.receive("one","first",self.lid,sender_alt=self.a)
        async def moved(op, account, args=None):
            if op=="contacts":
                return [{"id":self.lid,"phone":self.b}]
            return await self.transport(op,account,args)
        self.service.bridge.call = moved
        await self.call("update_customer",chat=self.lid,note="B")
        self.assertFalse(await self.call("inbox",chat=self.a))
        self.assertEqual((await self.call("inbox",chat=self.b))[0]["note"], "B")

    async def test_inbox_manual_edit_not_a_style_sample(self):
        await self.call("set_inbox",chat=self.a)
        await self.receive("manual", "Nggih", from_me=True, manual_outbound=True)
        await self.call("edit_text", chat=self.a,source_id="manual",text="changed")
        self.assertEqual((await self.call("learn_style",chat=self.a))[self.a]["sample_count"],0)
