import json
import sqlite3
import unittest

from products import Products, signals


class ProductTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.items = Products(self.db)
        self.products = {"product_ids": ["vh", "vp"]}
        self.key = "shop", "123@lid", ""
        for identifier, color, price in (("vh", "Hitam", 18000000), ("vp", "Putih", 17000000)):
            self.items.save("shop", identifier, {
                "name": "Vario", "color": color, "price": price, "availability": "available",
                "private": "supplier X", "cost": 13000000, "photo": "/private/foto.jpg", "ad": "SALE"})

    def ask(self, body, **opts):
        return self.items.context(*self.key, self.products, body, **opts)

    def test_product_public_facts_and_current_availability(self):
        info = self.ask("Vario yang HITAM berapa?")
        self.assertEqual([item["price"] for item in info["products"]], [18000000])
        self.assertNotRegex(json.dumps(info), "supplier|private|13000000|SALE|17000000")
        self.assertEqual(self.ask("Masih ada?"), info)
        self.items.save("shop", "vh", {"availability": "sold"})
        updated, = self.ask("Masih ready?")["products"]
        self.assertEqual(updated["availability"], "sold")
        self.assertEqual(updated["color"], "Hitam")
        self.assertEqual(self.ask("kalau yang putih?")["products"][0]["price"], 17000000)
        self.assertEqual(self.items.get("shop", "vh")["cost"], 13000000)
        self.assertEqual(self.items.list("other"), {})

    def test_product_agreement_does_not_cross_buyer_or_item(self):
        self.items.remember(*self.key, "vh", "DP 2 juta")
        self.assertEqual(self.ask("deal?")["agreement"], "DP 2 juta")
        self.assertNotIn("agreement", self.ask("Putih?"))
        self.assertEqual(self.ask("Hitam?")["agreement"], "DP 2 juta")
        self.assertNotIn("agreement", self.items.context("shop", "group", "2", self.products, "Hitam?"))
        self.assertEqual(self.items.context(*self.key, {}, "Vario"), {})
        self.items.forget("shop")
        self.assertEqual(self.items.list("shop"), {})
        self.assertEqual(self.items.context(*self.key, self.products, "Hitam?"), {})

    def test_product_customer_reports_and_intent_are_not_payment_receipts(self):
        self.assertEqual(signals("Saya siap COD"), ["cod"])
        self.assertEqual(signals("Mau bayar DP sekarang"), ["payment"])
        self.assertEqual(signals("sudah sampai di depan"), ["arrival"])
        self.assertEqual(signals("sudah saya transfer"), ["payment"])
        self.assertEqual(signals("harga?"), [])
