"""Run the registered tool through its real middleware and worker using synthetic Hermes events."""

import asyncio
import json
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from control_fixture import ControlFixture
from test_contact_access import PLUGIN


class OwnerPathTest(ControlFixture):
    async def test_authenticated_control_actions_reach_the_worker_without_a_reviewer(self):
        sender = self.owner + "@s.whatsapp.net"
        session = dict(PLATFORM="whatsapp", CHAT_TYPE="dm", CHAT_ID=sender, USER_ID=sender,
                       ACTOR_ID=sender, PROFILE="default", MESSAGE_ID="request")
        ctx = MagicMock(profile_name="default", plugin_id="hermes-whatsapp-control")
        modules = {
            "gateway.session_context": SimpleNamespace(get_session_env=lambda key: session.get(key.removeprefix("HERMES_SESSION_"), "")),
            "hermes_constants": SimpleNamespace(get_hermes_home=lambda: self.root.parent.parent),
        }

        async def worker(root, verb, request):
            self.assertEqual(root,self.root)
            self.assertEqual(verb,"owner")
            return await self.service.owner(request["turn"],request["action"],request["args"])

        with patch.dict(sys.modules, modules), patch(PLUGIN.__name__+".runtime.request_worker", worker), \
                patch(PLUGIN.__name__+".runtime.active_install", return_value=True):
            PLUGIN.register(ctx)
            hook = dict(call.args for call in ctx.register_hook.call_args_list)["pre_llm_call"]
            middleware = ctx.register_middleware.call_args.args[1]
            name, _, schema, tool = ctx.register_tool.call_args.args
            hook(task_id="task",turn_id="turn",conversation_history=[
                {"role":"user","platform_message_id":"request","content":"Lanjutkan untuk pembeli itu"}])

            async def invoke(action, **args):
                self.assertIn(action, schema["parameters"]["properties"]["action"]["enum"])
                self.assertLessEqual(args.keys(),schema["parameters"]["properties"].keys())
                result = json.loads(await middleware(name,{"action":action,**args},
                    lambda data: asyncio.create_task(tool(data,task_id="task")),turn_id="turn"))
                self.assertNotIn("error", result)
                return result

            await invoke("set_persona", chat=self.a, instructions="Bahasa Jawa")
            await invoke("set_handoff", chat=self.a, until_resumed=True)
            await invoke("set_flow", chat=self.a, batch_ms=20)
            await invoke("set_style", chat=self.a, instructions="Ringkas")
            await invoke("set_inbox",chat=self.a)
            await invoke("save_product",product_id="vh", product={"name":"Vario","ad":"Vario 2022"})
            await invoke("set_sales",chat=self.a,product_ids=["vh"])
            await invoke("set_audience",audience_name="Toko",chats=[self.group])
            await invoke("send_text",product_id="vh",audience_name="Toko")
            await invoke("remind_owner",text="Ingat janji",run_at_local="2099-01-02T15:00", timezone="Asia/Jakarta")
            self.assertEqual(len(await invoke("scheduled_operations")),1)
            self.assertEqual((await invoke("products"))["shop"]["vh"]["name"],"Vario")
            self.assertEqual([(op,a,x["chat"],x["text"]) for op,a,x in self.sent],
                             [("send_text","shop",self.group,"Vario 2022")])
            self.assertFalse(self.model.called)
            self.assertNotIn("dm_mode",self.service.accounts["shop"])
            self.assertEqual(self.service.accounts["other"],{})

            # The registered owner tool can also run the new actions in an ordinary turn.
            await invoke("rename_account",accounts=["shop"],name="Toko Utama")
            await invoke("link_catalog",accounts=["Toko Utama","other"],catalog="Rumah")
            await invoke("save_product",product_id="Rumah/M1",product={
                "name":"Tas","sku":"M1","stock":2,"cost":26000})
            await invoke("set_pricing",accounts=["Toko Utama"],catalog="Rumah",pricing={"add":10000})
            await invoke("set_store",store={"recipient":"Toko A","transfer":"Bank A"})
            self.assertEqual((await invoke("store"))["shop"]["recipient"],"Toko A")
            self.assertNotIn("dm_mode",self.service.accounts["shop"])
            self.assertFalse(self.model.called)
            await invoke("set_sales",sales_scope="dm",product_ids=["Rumah/M1"])
            await invoke("configure",policy={"dm_mode":"all"})
            self.model.return_value=SimpleNamespace(parsed={"action":"order","text":"Pesananmu","quantity":2})
            await self.receive("buy","Pesan 2 Tas",self.b)
            order,=(await invoke("orders",chat=self.b))["shop"]
            self.assertEqual(order["total"],72000)
            await invoke("record_payment",order_id=order["id"],receipt={
                "recipient":"Toko A","order_id":order["id"],"status":"paid","amount":72000,
                "currency":"IDR","paid_at":time.time(),"reference":"test-transaction"})
            await invoke("process_order",order_id=order["id"])
            self.assertTrue((await invoke("orders",order_state="paid"))["shop"][0]["paid"])
            self.assertFalse((await invoke("orders",accounts=["other"]))["other"])
            self.assertEqual(self.model.await_count,1)
