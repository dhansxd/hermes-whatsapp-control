from datetime import datetime
import time
from zoneinfo import ZoneInfo
from control_fixture import ControlFixture
from test_contact_access import write_json


class FollowupTest(ControlFixture):
    async def plan(self, **args):
        self.when = int(time.time())+300
        return (await self.call("send_text", text="Masih berminat?", run_after_seconds=300,
                    _command_sent_at=self.when-300, if_unanswered=True, **args))["operation_id"]

    def sync(self):
        self.service.on_event({"event":"sync_ready","account":"shop"})

    async def test_followup_reply_while_disconnected_and_replay_after_restart(self):
        await self.call("set_inbox", inbox_scope="dm")
        for contact in (self.a,self.b):
            await self.call("send_text",chat=contact,text="Penawaran")
        self.sent.clear()
        operation = await self.plan(chats=[self.a,self.b])
        self.start()
        await self.service.dispatch_scheduled(self.when)
        self.assertFalse(self.sent)
        await self.receive("while-offline","Yes", self.lid, sender_alt=self.a, live=False)
        self.sync()
        await self.service.dispatch_scheduled(self.when+1)
        self.start()
        self.sync()
        await self.service.dispatch_scheduled(self.when+2)
        self.assertEqual([row[2]["chat"] for row in self.sent], [self.b])
        rows = self.service.ledger.status(operation)
        self.assertEqual(sorted(row["state"] for row in rows),["done","skipped"])

    async def test_followup_manual_reply_closed_and_sold_prevent_reminders(self):
        self.sync()
        await self.call("set_inbox",inbox_scope="dm")
        await self.call("save_product", product_id="vh",product={"availability":"available"})
        for contact in (self.a,self.b):
            await self.call("send_text",chat=contact,text="Ready")
        self.sent.clear()
        await self.plan(chats=[self.a,self.b])
        await self.receive("manual","Nggih",from_me=True,manual_outbound=True)
        await self.call("update_customer",chat=self.b,state="done")
        await self.service.dispatch_scheduled(self.when)
        self.assertFalse(self.sent)
        await self.call("update_customer",chat=self.b,state="waiting_customer", product_id="vh")
        await self.plan(chat=self.b)
        await self.call("save_product",product_id="vh",product={"availability":"sold"})
        await self.service.dispatch_scheduled(self.when)
        self.assertFalse(self.sent)

    async def test_followup_owner_reminder_ignores_buyer_target_and_rechecks_owner(self):
        now = int(time.time())
        await self.call("remind_owner",chat=self.a,text="Janji Rina 9 pagi",run_after_seconds=60,_command_sent_at=now)
        await self.service.dispatch_scheduled(now+60)
        self.assertEqual([row[2]["chat"] for row in self.sent],[self.owner+"@s.whatsapp.net"])
        await self.call("remind_owner",chat=self.a,text="Janji B",run_after_seconds=90,_command_sent_at=now)
        write_json(self.root/"setup.json", {"owner":"15550100456", "default_account":"shop"})
        await self.service.dispatch_scheduled(now+91)
        self.assertEqual(len(self.sent),1)

    async def test_followup_daily_owner_report_respects_local_day_and_restart(self):
        zone = ZoneInfo("Asia/Jakarta")
        now = int(datetime(2027,1,5,20,0,tzinfo=zone).timestamp())
        await self.call("set_inbox",chat=self.a)
        await self.receive("one","Berapa?",timestamp=now-10)
        await self.call("set_report", report_time="20:00",timezone="Asia/Jakarta")
        await self.service.dispatch_scheduled(now-1)
        self.assertFalse(self.sent)
        await self.service.dispatch_scheduled(now)
        self.start()
        await self.service.dispatch_scheduled(now+60)
        self.assertEqual(len(self.sent),1)
        self.assertIn(self.a,self.sent[0][2]["text"])
        self.assertIn("price",self.sent[0][2]["text"])
        self.assertEqual(self.sent[0][2]["chat"],self.owner+"@s.whatsapp.net")
        await self.service.dispatch_scheduled(now+86400)
        self.assertEqual(len(self.sent),2)
        await self.call("clear_report")
        await self.service.dispatch_scheduled(now+172800)
        self.assertEqual(len(self.sent),2)

    async def test_followup_temporary_override_restores_existing_permission(self):
        now = int(time.time())
        await self.call("set_reply_schedule",schedule_mode="active",chat=self.a,
                        _command_sent_at=now,duration_seconds=300,start_after_seconds=900)
        await self.call("set_reply_schedule",schedule_mode="active",chat=self.a,
                        _command_sent_at=now,duration_seconds=60,temporary=True)
        for offset in (0,120,950):
            self.service.bot._now = lambda: now+offset
            await self.receive(str(offset),"Hi",timestamp=now+offset)
        self.assertEqual(len(self.sent),2)

    async def test_followup_offline_metadata_arrives_before_decrypted_video(self):
        await self.plan(chat=self.a)
        self.service.on_event({"event":"activity","account":"shop","chat":self.lid,
                               "sender_alt":self.a,"timestamp":int(time.time())})
        self.sync()
        await self.service.dispatch_scheduled(self.when)
        self.assertFalse(self.sent)

    async def test_followup_group_cannot_fall_through_to_an_unconditional_ad(self):
        with self.assertRaisesRegex(ValueError,"DM"):
            await self.plan(chat=self.group)

    async def test_followup_skips_changed_lid_and_owner_sends_to_same_contact(self):
        self.sync()
        await self.plan(chat=self.lid)
        async def moved(op,account,args=None):
            if op=="contacts":
                return [{"id":self.lid,"phone":self.b}]
            return await self.transport(op,account,args)
        self.service.bridge.call=moved
        await self.service.dispatch_scheduled(self.when)
        self.assertEqual(self.sent,[])
        await self.plan(chat=self.a)
        await self.call("send_text",chat=self.a,text="manual via owner tool")
        await self.service.dispatch_scheduled(self.when)
        self.assertEqual(len(self.sent),1)

    async def test_followup_buyer_reply_between_prepare_and_execute(self):
        self.sync()
        now = int(time.time())
        job = await self.service.owner("one","prepare",{"action":"send_text", "if_unanswered":True,
            "text":"check", "chat":self.a, "run_after_seconds":60, "_command_sent_at":now})
        await self.receive("buyer","reply")
        await self.service.owner("one","execute",{"operation_id":job["operation_id"]})
        await self.service.dispatch_scheduled(now+65)
        self.assertFalse(self.sent)

    async def test_followup_private_summary_names_new_buyers_and_keeps_reminders_private(self):
        await self.call("set_inbox",inbox_scope="dm")
        now = int(time.time())
        await self.receive("new","Berapa?")
        await self.call("send_text",chat=self.a,text="18 juta")
        await self.call("remind_owner",text="Janji lama",run_after_seconds=60,_command_sent_at=now)
        report = await self.call("report",timezone="Asia/Jakarta")
        self.assertIn(self.a,report)
        self.assertIn("Janji lama",report)
        write_json(self.root/"setup.json", {"owner":"15550100456", "default_account":"shop"})
        self.assertNotIn("Janji lama",await self.call("report"))

    async def test_followup_report_distinguishes_human_requests_from_manual_pauses(self):
        from types import SimpleNamespace
        await self.call("configure",policy={"dm_mode":"all"})
        await self.call("set_handoff",handoff_scope="dm",until_resumed=True)
        self.model.return_value = SimpleNamespace(parsed={"action":"handoff","text":"Baik."})
        await self.receive("ask","Bisa bicara dengan admin?",self.a)
        await self.receive("own","Iya",self.b,manual_outbound=True,from_me=True)
        self.start()
        report = await self.call("report",timezone="Asia/Jakarta")
        requests = [line for line in report.splitlines() if line.startswith("Minta admin")]
        self.assertEqual(len(requests),1)
        self.assertIn(self.a,requests[0])
        self.assertNotIn(self.b,requests[0])
        await self.call("resume",chat=self.a)
        self.assertNotIn("Minta admin",await self.call("report"))

    async def test_followup_alias_merge_cannot_revive_expired_human_requests(self):
        bot = self.service.bot
        for account, request, manual in (("shop",self.a,self.lid), ("other",self.lid,self.a)):
            bot._now = lambda: 1000
            bot.pause(account,request,30,requested=True)
            bot._now = lambda: 1100
            bot.pause(account,manual,500)
            bot._link_dm(self.event("merge","new",self.lid,sender_alt=self.a,account=account),self.a)
            self.assertEqual(bot.paused_until(account,self.a),1600)
            self.assertEqual(bot.human_requests(account),[])
