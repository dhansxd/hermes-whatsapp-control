import asyncio
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from control_fixture import ControlFixture
from wa_contact_access_test.catalog_sources import read_source


def stream(data, output=None, name="session_search"):
    events = [
        {"type":"tool_result", "name":name, "is_error":False,
         "output":json.dumps(output if output is not None else data)},
        {"type":"result", "exit_code":0, "text":json.dumps(data)}
    ]
    return subprocess.CompletedProcess([], 0, "\n".join(map(json.dumps, events)), "")


class DynamicFactsTest(ControlFixture):
    async def shop(self, **values):
        await self.call("configure", policy={"dm_mode":"all"})
        await self.call("set_sales", sales_scope="dm", product_ids=["*"])
        await self.call("save_product", product_id="A", product={
            "name":"Kemeja","price":50000,"warranty":"1 bulan dari toko", **values})

    def products(self):
        return json.loads(self.model.await_args.kwargs["input"][0]["text"])["sales"]["products"]

    async def test_primary_and_need_are_selected_before_access(self):
        spec={"kind":"file","path":"base.json","fields":{"stock":"qty"}}
        await self.shop(sources={"west":spec, "east":dict(spec,path="other.json")},
                        primary_sources={"stock":"west"})
        feed=self.service.customers.sources
        feed.reader=AsyncMock(return_value={"stock":4})
        await self.receive("price","Harga Kemeja berapa?")
        feed.reader.assert_not_called()
        self.assertEqual(self.products()[0]["price"],50000)
        await self.receive("stock","Kemeja ready?")
        self.assertEqual(feed.reader.await_count,1)
        self.assertEqual(feed.reader.await_args.args[0]["path"],"base.json")
        self.assertEqual(self.products()[0]["stock"],4)

    async def test_owner_history_direct_and_replacement(self):
        spec={"access":"dyra","instructions":"Search my last inventory note in our chat.",
              "reference":"Inventory Journal","fields":{"stock":"quantity"}}
        await self.shop(sources={"mine":spec},public={"Bordir":"2 hari"})
        with patch("subprocess.run",return_value=stream({"rows":[{"quantity":3}]},
                    "Kemeja quantity 3")) as agent:
            await self.receive("stock","Kemeja ready? SECRET CUSTOMER TEXT")
            agent.assert_called_once()
            req=agent.call_args.kwargs["input"]
            self.assertIn("Inventory Journal",req)
            self.assertIn("Kemeja",req)
            self.assertNotIn("SECRET CUSTOMER TEXT",req)
            self.assertNotIn(self.a,req)
            self.assertEqual(self.products()[0]["stock"],3)
            self.assertEqual(self.products()[0]["public"]["Bordir"],"2 hari")
            self.assertNotIn("Inventory Journal",str(self.model.await_args))
            (self.root.parent.parent/"stock.json").write_text('{"quantity":9}')
            await self.call("save_product",product_id="A",product={"sources":{
                "mine":{"access":"direct","kind":"file","path":"stock.json","fields":spec["fields"]}}})
            await self.receive("again","Kemeja ready?")
            agent.assert_called_once()
            self.assertEqual(self.products()[0]["stock"],9)
            self.assertIn("toko",self.products()[0]["warranty"])

    async def test_flexible_public_attributes_do_not_export_private_record(self):
        await self.shop(public={"fabric":"Katun","care":["Hand wash","Cold"]},
                        supplier="Warehouse",private="Internal memo",
                        sources={"source":{"kind":"file","path":"more.json",
                                            "fields":{"public.lead_time":"days"}}})
        (self.root.parent.parent/"more.json").write_text('{"days":5,"cost":12000}')
        await self.receive("q","Kemeja?")
        self.assertEqual(self.products()[0]["public"],{"fabric":"Katun","care":["Hand wash","Cold"],"lead_time":5})
        self.assertNotRegex(str(self.model.await_args),"Warehouse|Internal memo|12000")

    async def test_no_unrelated_agent_evidence(self):
        spec={"kind":"telegram","bot":"@demo","query":"P","match":{"seller":"S","title":"P","variant":"V"},
              "fields":{"stock":"qty"}}
        data={"bot":"demo","rows":[{**spec["match"],"qty":7}]}
        with patch("subprocess.run",return_value=stream(data,{"output":"unrelated","exit_code":0},"terminal")):
            with self.assertRaises(ValueError):
                await read_source(spec,home=self.root,dispatch=None)

    async def test_unlisted_question_round_trip_does_not_save_or_share_owner_context(self):
        await self.shop()
        await self.call("set_sales",sales_scope="dm",product_ids=["*"],
                        lookup={"instructions":"Check our private master","fields":{"stock":"qty","cost":"modal"},
                                "pricing":{"add":20000},"public":{"warranty":"30 hari"}})
        self.model.side_effect=[SimpleNamespace(parsed={"action":"lookup","product":"Sepatu","text":""}),
                                SimpleNamespace(parsed={"action":"reply","text":"Ready."})]
        with patch("subprocess.run", return_value=stream({"rows":[{"qty":3,"modal":30000}]})) as agent:
            await self.receive("q","Sepatu ready?")
            agent.assert_called_once()
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.products()[0]["price"],50000)
        self.assertEqual(self.products()[0]["warranty"],"30 hari")
        self.assertNotRegex(str(self.model.await_args_list),"private master|30000")
        self.assertEqual(list(await self.call("products")),["A"])

    async def test_source_fallback_requires_owner_instruction_and_does_not_replace_seller(self):
        spec = {"kind":"file","path":"missing","fields":{"stock":"qty"}}
        await self.shop(sources={"s":spec})
        with patch("subprocess.run",return_value=stream({"rows":[{"qty":2}]})) as run:
            await self.receive("without","Stok Kemeja?")
            run.assert_not_called()
            await self.call("save_product",product_id="A",product={
                "sources":{"s":{**spec, "fallback":{"instructions":"Check my supplier note"}}}})
            await self.receive("with","Stok Kemeja?")
            self.assertIn("Check my supplier note",run.call_args.kwargs["input"])
        self.assertEqual(self.products()[0]["stock"],2)

    async def test_field_priority_switch_while_awaiting_and_manual_update(self):
        spec = {"kind":"file","path":"missing","fields":{"stock":"qty"}}
        await self.shop(sources={"s":spec,"t":spec},primary_sources={"stock":"s"})
        async def delayed(*args,**kwargs):
            await self.call("save_product",product_id="A",product={"primary_sources":{"stock":"t"},"stock":6})
            return {"stock":14}
        self.service.customers.sources.reader=delayed
        await self.receive("race","Kemeja ready?")
        self.assertEqual(self.products()[0]["stock"],6)

    async def test_specific_catalog_never_expands_to_other_products(self):
        await self.shop()
        await self.call("set_sales",sales_scope="dm",product_ids=["A"],
                        lookup={"instructions":"private","fields":{"stock":"qty"}})
        await self.receive("unknown","Sepatu ready?")
        self.assertNotIn("lookup",str(self.model.await_args.kwargs["json_schema"]))
        self.assertNotIn("private",str(self.model.await_args.kwargs["input"]))

    async def test_late_catalog_results_do_not_cross_buyers(self):
        await self.shop()
        await self.call("set_sales",sales_scope="dm",product_ids=["*"],
                        lookup={"instructions":"private","fields":{"stock":"qty"}})
        async def answer(**kwargs):
            message=json.loads(kwargs["input"][0]["text"])
            if "sales" not in message:
                return SimpleNamespace(parsed={"action":"lookup","text":"","product":message["current_message"].split()[0]})
            return SimpleNamespace(parsed={"action":"reply","text":str(message["sales"]["products"][0]["stock"])})
        self.model.side_effect=answer
        both=asyncio.Event()
        async def reader(spec, **kwargs):
            if spec["product"]["name"]=="Sepatu":
                await asyncio.wait_for(both.wait(),2)
                return {"stock":2}
            both.set()
            return {"stock":8}
        self.service.customers.sources.reader=reader
        self.service.on_event(self.event("1","Sepatu ready?",self.a))
        self.service.on_event(self.event("2","Topi ready?",self.b))
        await asyncio.gather(*list(self.service.jobs))
        self.assertEqual({r["chat"]:r["text"] for _,_,r in self.sent},{self.a:"2",self.b:"8"})

    async def test_agent_cannot_mix_two_rows_or_expose_nested_secrets(self):
        spec={"access":"dyra", "match":{"name":"Kemeja"}, "fields":{"stock":"qty"}}
        data={"rows":[{"name":"Kemeja","qty":8}]}
        raw=[{"name":"Kemeja","qty":0},{"name":"Topi","qty":8}]
        with patch("subprocess.run",return_value=stream(data,raw)):
            with self.assertRaises(ValueError):
                await read_source(spec,home=self.root,dispatch=None)
        await self.shop(sources={"s":{"kind":"file","path":"x","fields":{"public.options":"options"}}})
        self.service.customers.sources.reader=AsyncMock(return_value={
            "public.options":[{"color":"red","token":"PRIVATE", "details":{"supplier":"PRIVATE", "cost":288}}]})
        await self.receive("p","Kemeja?")
        self.assertNotRegex(str(self.products()),"PRIVATE|288")
        self.assertIn("red",str(self.products()))

    async def test_price_refresh_never_marks_inventory_as_checked(self):
        await self.shop(sources={"s":{"kind":"file","path":"stock","interval_seconds":3600,
                                    "fields":{"price":"price","stock":"stock"}}})
        reader=self.service.customers.sources.reader=AsyncMock(return_value={"price":4000,"stock":2})
        await self.receive("p","Harga Kemeja?")
        await self.receive("s","Stok Kemeja?")
        self.assertEqual(reader.await_count,2)
        self.assertEqual(self.products()[0]["stock"],2)

    async def test_owner_history_updates_can_compute_stock_from_actual_notes(self):
        spec={"access":"dyra","product":{"name":"Kemeja"},"fields":{"stock":"qty"}}
        notes={"results":[{"messages":[{"role":"user","content":"Kemeja stoknya sisa 3"},
                                        {"role":"user","content":"Kemeja tambah 10"}]}]}
        data={"rows":[{"qty":13, "stock_changes":[3,10]}]}
        with patch("subprocess.run",return_value=stream(data,notes)):
            self.assertEqual(await read_source(spec,home=self.root,dispatch=None),{"stock":13})
        notes["results"][0]["messages"][1]["role"]="assistant"
        with patch("subprocess.run",return_value=stream(data,notes)):
            with self.assertRaises(ValueError):
                await read_source(spec,home=self.root,dispatch=None)

    async def test_incomplete_terminal_event_does_not_support_claim(self):
        spec={"access":"dyra","fields":{"stock":"qty"}}
        with patch("subprocess.run",return_value=stream({"rows":[{"qty":8}]},{"output":"qty 8"},"terminal")):
            with self.assertRaises(ValueError):
                await read_source(spec,home=self.root,dispatch=None)

    async def test_read_only_necessary_source_for_stock_or_fixed_price(self):
        await self.shop(pricing={"add":20000},sources={
            "s":{"kind":"file","path":"stock","fields":{"stock":"qty"}},
            "p":{"kind":"file","path":"cost","fields":{"cost":"cost"}}})
        reader=self.service.customers.sources.reader=AsyncMock(return_value={"stock":4,"cost":10000})
        await self.receive("s","Kemeja ready?")
        self.assertEqual([args.args[0]["path"] for args in reader.await_args_list],["stock"])
        reader.reset_mock()
        await self.call("set_pricing",product_id="A",pricing={"fixed":22000})
        await self.receive("p","Harga Kemeja?")
        reader.assert_not_called()
        self.assertEqual(self.products()[0]["price"],22000)
