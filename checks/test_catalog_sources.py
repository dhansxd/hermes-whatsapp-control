"""Catalog reader behavior using synthetic files and provider responses."""

import json
from pathlib import Path
import sqlite3
from contextlib import closing
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from test_contact_access import PLUGIN  # load the plugin as a package, as Hermes does
from wa_contact_access_test.catalog_sources import read_source


class SourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)

    async def read(self, kind, **spec):
        return await read_source({"kind": kind, **spec}, home=self.home, dispatch=None)

    async def test_csv_selects_exact_variant_and_keeps_real_zero(self):
        (self.home / "catalog.csv").write_text("sku,variant,qty,private\nP1,Plus,4,x\nP1,Mini,0,y\nP10,Mini,8,z\n")
        facts = await self.read(
            "file", path="catalog.csv", match={"sku": "p1", "variant": "Mini"}, fields={"stock": "qty"},
        )
        self.assertEqual(facts, {"stock": 0})

    async def test_match_optional_for_single_record(self):
        file = self.home / "catalog.txt"
        file.write_text("Warranty: One year\n")
        fields = {"warranty": "Warranty"}
        self.assertEqual(await self.read("file", path=file.name, fields=fields), {"warranty": "One year"})
        file.write_text("Warranty: One year\n\nWarranty: Two years\n")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            await self.read("file", path=file.name, match={}, fields=fields)

    async def test_json_preserves_object_facts_and_ignores_other_fields(self):
        (self.home / "catalog.json").write_text(json.dumps({"items": [
            {"SKU": "P1", "details": {"material": "linen"}, "private": "internal"}
        ]}))
        facts = await self.read(
            "file", path="catalog.json", rows_key="items", match={"SKU": "P1"}, fields={"specs": "details"},
        )
        self.assertEqual(facts, {"specs": {"material": "linen"}})

    async def test_markdown_section_and_plain_text_records(self):
        cases = [
            ("catalog.md", "# North\n| SKU | Cost |\n| --- | --- |\n| P1 | 8000 |\n"
             "# South\n| SKU | Cost |\n| --- | --- |\n| P1 | Rp 26.000 |\n", {"section": "South"}),
            ("catalog.txt", "SKU: P0\nCost: 8000\n\nSKU: P1\nCost: Rp 26.000\n", {}),
        ]
        for path, data, options in cases:
            with self.subTest(path=path):
                (self.home / path).write_text(data)
                facts = await self.read("file", path=path, match={"SKU": "P1"}, fields={"cost": "Cost"}, **options)
                self.assertEqual(facts, {"cost": 26000})

    async def test_markdown_preserves_empty_cells_and_escaped_pipes(self):
        (self.home / "catalog.md").write_text(
            "|note|sku|qty|\n|---|---|---|\n||P\\|1|3|\n"
        )
        facts = await self.read("file", path="catalog.md", match={"sku": "P|1"}, fields={"stock": "qty"})
        self.assertEqual(facts, {"stock": 3})

    async def test_sqlite_reads_named_table_without_creating_missing_file(self):
        db_path = self.home / "catalog.db"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute('CREATE TABLE "daily stock" (sku TEXT, qty INTEGER)')
            db.execute('INSERT INTO "daily stock" VALUES (?, ?)', ("P1", 12))
        data_before = db_path.read_bytes()
        facts = await self.read(
            "file", path="catalog.db", table="daily stock", match={"sku": "P1"}, fields={"stock": "qty"},
        )
        self.assertEqual(facts, {"stock": 12})
        self.assertEqual(data_before, db_path.read_bytes())
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await self.read(
                "file", path="absent.db", table="daily stock", match={"sku": "P1"}, fields={"stock": "qty"},
            )
        self.assertFalse((self.home / "absent.db").exists())

    async def test_xlsx_uses_sheet_relationship_and_sparse_cells(self):
        with ZipFile(self.home / "catalog.xlsx", "w") as book:
            book.writestr("xl/workbook.xml", '''
              <workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
                xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>
                <sheet name="B" sheetId="1" r:id="rId9"/>
              </sheets></workbook>''')
            book.writestr("xl/_rels/workbook.xml.rels", '''
              <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                <Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
                  Target="worksheets/inventory.xml"/>
              </Relationships>''')
            book.writestr("xl/sharedStrings.xml", '''
              <sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
                <si><t>sku</t></si><si><t>P1</t></si>
              </sst>''')
            book.writestr("xl/worksheets/inventory.xml", '''
              <worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
                <row><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>qty</t></is></c></row>
                <row><c r="A2" t="s"><v>1</v></c><c r="C2"><v>12</v></c></row>
              </sheetData></worksheet>''')
        facts = await self.read("file", path="catalog.xlsx", sheet="B", match={"sku": "P1"}, fields={"stock": "qty"})
        self.assertEqual(facts, {"stock": 12})

    async def test_missing_ambiguous_and_unusable_rows_have_distinct_errors(self):
        cases = (
            ("P2,12\n", "not found"),
            ("P1,4\nP1,12\n", "ambiguous"),
            ("P1,\n", "incomplete"),
            ("P1,3.7\n", "incomplete"),
        )
        for content, status in cases:
            with self.subTest(status=status):
                (self.home / "catalog.csv").write_text("sku,qty\n" + content)
                with self.assertRaisesRegex(ValueError, status):
                    await self.read("file", path="catalog.csv", match={"sku": "P1"}, fields={"stock": "qty"})

    async def test_cloud_requests_fixed_api_and_refuses_redirect(self):
        with patch("http.client.HTTPSConnection") as connection, patch.dict(
            "os.environ", {"FIXTURE_CATALOG_TOKEN": "fixture-only-token"}
        ):
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"values":[["sku","qty"],["P1",14]]}'
            options = dict(
                spreadsheet_id="sample_id", range="Inventory!A:B", token_env="FIXTURE_CATALOG_TOKEN",
                match={"sku": "P1"}, fields={"stock": "qty"},
            )
            facts = await self.read("sheets", **options)
            self.assertEqual(facts, {"stock": 14})
            connection.assert_called_once_with("sheets.googleapis.com", timeout=15)
            connection.return_value.request.assert_called_once_with(
                "GET", "/v4/spreadsheets/sample_id/values/Inventory%21A%3AB?valueRenderOption=UNFORMATTED_VALUE",
                headers={"Authorization": "Bearer fixture-only-token"},
            )

            response.status = 302
            response.getheader.return_value = "https://other.invalid/"
            with self.assertRaisesRegex(ValueError, "unavailable"):
                await self.read("sheets", **options)
            self.assertEqual(connection.call_count, 2)
            self.assertEqual(connection.return_value.request.call_count, 2)

    async def test_drive_imports_downloaded_and_exported_csv(self):
        with patch("http.client.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"sku,qty\nP1,15\n"
            for export in (False, True):
                with self.subTest(export=export):
                    facts = await self.read(
                        "drive", file_id="sample_id", format="csv", export=export,
                        match={"sku": "P1"}, fields={"stock": "qty"},
                    )
                    self.assertEqual(facts, {"stock": 15})
            self.assertEqual([call.args[1] for call in connection.return_value.request.call_args_list], [
                "/drive/v3/files/sample_id?alt=media",
                "/drive/v3/files/sample_id/export?mimeType=text%2Fcsv",
            ])

    async def test_hermes_dispatch_uses_fixed_args_and_supports_standalone(self):
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await self.read("hermes", tool="get_inventory", match={"sku": "P1"}, fields={"stock": "qty"})

        dispatch = MagicMock(return_value='{"items":[{"sku":"P1","qty":7}]}')
        facts = await read_source({
            "kind": "hermes", "tool": "get_inventory", "args": {"catalog": "north"}, "rows_key": "items",
            "match": {"sku": "P1"}, "fields": {"stock": "qty"},
        }, home=self.home, dispatch=dispatch)
        self.assertEqual(facts, {"stock": 7})
        dispatch.assert_called_once_with("get_inventory", {"catalog": "north"})

    async def test_telegram_verifies_product_seller_and_variant_with_catalog_only(self):
        match = {"seller": "Store A", "title": "Example product", "variant": "Mini"}
        options = dict(bot="@SampleCatalogBot", query="Example", match=match, fields={"stock": "stock", "cost": "price"})
        exact = {**match, "stock": 5, "price": 24000}
        listing = {"bot": "SampleCatalogBot", "rows": [
            {**exact, "seller": "Store B", "price": 1},
            {**exact, "title": "Example products", "price": 1},
            {**exact, "variant": "Mini Plus", "price": 1}, exact,
        ]}

        def response(data, *, lookup=True, failed=False, exit_code=0):
            events = [{"type":"tool_result", "name":"terminal", "is_error":failed,
                       "output":json.dumps({"exit_code":exit_code,"output":json.dumps(data)})}] if lookup else []
            events.append({"type":"result", "exit_code":0, "text":json.dumps(data)})
            return subprocess.CompletedProcess([], 0, "\n".join(map(json.dumps, events)), "")

        with patch("subprocess.run", return_value=response(listing)) as run:
            self.assertEqual(await self.read("telegram", **options), {"stock": 5, "cost": 24000})
            command = run.call_args.args[0]
            self.assertEqual(Path(command[0]).name, "hermes")
            self.assertNotIn("shop.py", str(run.call_args))
            with self.assertRaisesRegex(ValueError, "not found"):
                await self.read("telegram", **{**options, "match": {**match, "variant": "Large"}})
            with self.assertRaisesRegex(ValueError, "bot"):
                await self.read("telegram", **{**options, "bot": "OtherCatalogBot"})
            run.return_value = response({"error":"busy"})
            with self.assertRaisesRegex(ValueError, "busy"):
                await self.read("telegram", **options)
            for missing in (response(listing, lookup=False), response(listing, failed=True), response(listing, exit_code=1),
                            response({**listing, "partial":True}), response({**listing, "stale":True}),
                            subprocess.CompletedProcess([], 1, "", "private supplier error")):
                run.return_value = missing
                with self.assertRaises((RuntimeError, ValueError)):
                    await self.read("telegram", **options)
