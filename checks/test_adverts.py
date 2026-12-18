import time
from control_fixture import ControlFixture


class AdvertTest(ControlFixture):
    bot = "15550100109@s.whatsapp.net"

    async def catalog(self):
        for key, title in (("vh","hitam"),("vp","putih")):
            await self.call("save_product", product_id=key, product={"color":title, "ad":"Iklan "+title,
                            "availability":"available", "private":"supplier"})

    async def test_advert_disambiguates_quotes_after_restart_and_counts_only_known_receipts(self):
        await self.catalog()
        await self.call("configure", policy={"group_mode":"all", "require_mention": False})
        await self.call("set_sales", chat=self.group, ad_only=True, product_ids=["vh","vp"])
        for key in ["vh","vp"]:
            await self.call("send_text", product_id=key, chat=self.group)
        first, second = [args["message_id"] for _,_,args in self.sent]
        self.start()
        async def ask(identifier, source=None, author=self.bot, sender=self.a):
            await self.receive(identifier, "Masih ada?", self.group, quote_id=source, quote_author=author,
                               self_ids=[self.bot], sender=sender)
        await ask("normal")
        await ask("unknown","XXX")
        await ask("spoof",first,self.b)
        self.assertFalse(self.model.called)
        await ask("1",first)
        self.assertIn("hitam", str(self.model.await_args))
        self.assertNotRegex(str(self.model.await_args),"putih|supplier")
        await self.call("save_product", product_id="vh", product={"availability":"sold"})
        await ask("2",first)
        self.assertIn("sold",str(self.model.await_args))
        await ask("2",first)
        await ask("3",first,sender=self.b)
        await ask("4",second)
        self.assertIn("putih",str(self.model.await_args))
        self.assertEqual(self.model.await_count,4)
        for _ in range(2):
            await self.call("record_sale", source_id=first, sale_id="order-1", chat=self.group)
        stats = {row["message_id"]:row for row in await self.call("ad_stats")}
        self.assertEqual([stats[first][k] for k in ("replies","buyers","sales")], [3,2,1])
        self.assertEqual(stats[second]["sales"],0)
        self.assertEqual(await self.call("ad_stats", accounts=["other"]), [])

    async def test_advert_saved_targets_media_status_and_sold_cancel(self):
        await self.catalog()
        photo = self.root.parent.parent / "unit.jpg"
        photo.write_bytes(b"synthetic")
        await self.call("save_product", product_id="vh", product={"photo":str(photo)})
        await self.call("set_audience", audience_name="Jember", chats=[self.group,self.a,self.lid,self.a])
        await self.call("send_media", product_id="vh", audience_name="Jember", type="image")
        self.assertEqual(len(self.sent),2)
        self.assertTrue(all(row[2]["caption"]=="Iklan hitam" for row in self.sent))
        await self.call("post_status", product_id="vp", type="text", audience=[self.a])
        self.assertEqual(self.sent[-1][2]["text"],"Iklan putih")
        now = int(time.time())
        scheduled = [await self.call("send_text", product_id=k, chat=self.group,
                                     run_after_seconds=90, _command_sent_at=now) for k in ["vh","vp"]]
        await self.call("save_product", product_id="vh", product={"availability":"sold"})
        await self.call("save_product", product_id="vp", product={"ad":"new creative"})
        self.assertEqual(self.service.schedule_status(scheduled[0]["operation_id"])["state"],"cancelled")
        self.start()
        await self.service.dispatch_scheduled(now+100)
        self.assertEqual(len(self.sent),4)
        self.assertEqual(self.sent[-1][2]["text"],"Iklan putih")
        await self.service.dispatch_scheduled(now+101)
        self.assertEqual(len(self.sent),4)

    async def test_advert_audience_does_not_expand_into_all_groups(self):
        await self.call("set_audience",audience_name="one",chats=[self.b])
        with self.assertRaisesRegex(ValueError,"destination"):
            await self.call("send_text",text="group?",audience_name="one",destination_scope="groups")
        self.assertFalse(self.sent)

    async def test_advert_alias_deduplication_when_directory_is_temporarily_empty(self):
        self.service.bot._link_dm(self.event("one","guest",self.lid,sender_alt=self.a), self.a)
        async def sparse(op, account, args=None):
            if op == "contacts":
                return []
            return await self.transport(op,account,args)
        self.service.bridge.call = sparse
        await self.call("set_audience",audience_name="one",chats=[self.a,self.lid])
        await self.call("send_text",text="once",audience_name="one")
        self.assertEqual(len(self.sent),1)

    async def test_advert_ad_only_enabled_during_generation(self):
        await self.call("configure", policy={"group_mode":"all","require_mention":False})
        async def change(**options):
            await self.call("set_sales",chat=self.group,ad_only=True)
            return self.model.return_value
        self.model.side_effect = change
        await self.receive("unrelated","test",self.group)
        self.assertFalse(self.sent)
