import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from orders import Orders, public


class OrderTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "operations.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.orders = Orders(self.db)
        self.item = {"name": "Voucher", "variant": "Mini", "price": 36000, "stock": 2,
                     "supplier": "S", "cost": 26000, "applied_pricing": {"add": 10000}}
        self.store = {"recipient": "Shop A", "proof_ttl_seconds": 90, "qris": "shop.png"}

    def create(self, account="a", chat="one", message="m1", quantity=2):
        return self.orders.create(account, chat, message, "mini", self.item, quantity, self.store, source_id="ad1")

    def reopen(self):
        self.db.close()
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.orders = Orders(self.db)

    def test_replay_after_restart_preserves_original_terms(self):
        order = self.create()
        self.item["applied_pricing"]["add"] = 1
        self.item.update(price=9000, stock=0)
        self.store.update(recipient="Shop B")
        self.reopen()
        self.assertEqual(self.create(quantity=1), order)
        self.assertEqual((order["account"], order["chat"], order["source_id"], order["product_id"]),
                         ("a", "one", "ad1", "mini"))
        self.assertEqual((order["quantity"], order["unit_price"], order["total"], order["currency"]),
                         (2, 36000, 72000, "IDR"))
        self.assertEqual(order["item"]["applied_pricing"], {"add": 10000})
        self.assertEqual(order["store"]["recipient"], "Shop A")
        self.assertFalse(order["paid"])
        self.assertEqual(order["state"], "awaiting_payment")
        self.assertEqual(self.orders.list("a"), [order])

    def test_scope_message_identity_and_status_to_account_and_chat(self):
        first = self.create()
        second = self.create(chat="two")
        other = self.create(account="b")
        self.assertEqual(len({o["id"] for o in [first, second, other]}), 3)
        self.assertIsNone(self.orders.get("b", first["id"]))
        with self.assertRaises(ValueError):
            self.orders.update("b", first["id"], state="cancelled")
        updated = self.orders.update("a", first["id"], state="held")
        self.assertEqual(self.orders.list("a"), [second, updated])
        self.assertEqual(self.orders.list("a", chat="one", state="held"), [updated])
        self.assertEqual(self.orders.list("a", chat="two", state="held"), [])
        self.assertEqual(self.orders.list("b"), [other])

    def test_invalid_quantity_price_or_unavailable_stock_does_not_open_an_order(self):
        for quantity, price, stock in [(True, 100, 1), (0, 100, 1), (1.25, 100, 2), (3, 100, 2),
                                       (1, 100, 0), (1, None, 1), (1, True, 1), (1, -1, 1)]:
            with self.subTest(quantity=quantity, price=price, stock=stock), self.assertRaises(ValueError):
                self.item.update(price=price, stock=stock)
                self.create(quantity=quantity)
        self.assertEqual(self.orders.list("a"), [])
        self.item.pop("stock")
        self.item.update(price=36000)
        self.assertEqual(self.create()["total"], 72000)

    def receipt(self, order, **changes):
        return {"order_id": order["id"], "amount": 72000, "recipient": "Shop A", "currency": "IDR",
                "paid_at": order["created"], "reference": "TX-123", "status": "paid", **changes}

    def test_notification_requires_exact_order_merchant_reference_amount_status_and_time(self):
        order = self.create()
        key = "a", order["id"]
        receipt = self.receipt(order)
        for field in receipt:
            with self.subTest(missing=field), self.assertRaises(ValueError):
                self.orders.payment(*key, {k: v for k, v in receipt.items() if k != field})
        for changes in ({"amount": 36000}, {"amount": 72000.1}, {"amount": "72000"}, {"currency": "USD"},
                        {"recipient": "Shop B"}, {"reference": " "}, {"reference": ["TX-123", "TX-456"]},
                        {"paid_at": "2026-12-19T08:30:00"}, {"paid_at": "?"}, {"paid_at": float("nan")},
                        {"paid_at": order["created"] - 1}, {"paid_at": order["created"] + 3600},
                        {"status": "pending"}, {"account": "b"}, {"chat": "two"}, {"ambiguous": True},
                        {"partial": True}, {"stale": True}, {"failed": True}, {"success": False}, {"error": "offline"}):
            with self.subTest(**changes), self.assertRaises(ValueError):
                self.orders.payment(*key, {**receipt, **changes})
        self.assertEqual(self.orders.get(*key), order)
        with self.assertRaises(ValueError):
            self.orders.payment("b", order["id"], receipt)
        self.assertTrue(self.orders.payment(*key, receipt)["paid"])

    def test_one_transaction_can_only_pay_one_of_two_equal_totals(self):
        first, second = self.create(), self.create(chat="two")
        receipt = self.receipt(second)
        with self.assertRaises(ValueError):
            self.orders.payment("a", first["id"], receipt)
        paid = self.orders.payment("a", second["id"], receipt)
        self.assertEqual(paid["state"], "paid")
        self.assertEqual(paid["payment"]["reference"], "TX-123")
        self.reopen()
        with self.assertRaises(ValueError):
            self.orders.payment("a", first["id"], self.receipt(first))
        self.assertFalse(self.orders.get("a", first["id"])["paid"])
        self.assertEqual(self.orders.list("a", state="paid"), [paid])

    def test_an_ambiguous_recipient_cannot_match_even_if_a_tool_echoes_the_query(self):
        self.store["recipient"] = ["Shop A", "Shop B"]
        order = self.create()
        with self.assertRaises(ValueError):
            self.orders.payment("a", order["id"], self.receipt(order, recipient=self.store["recipient"]))
        self.assertFalse(self.orders.get("a", order["id"])["paid"])

    @patch("orders.time.time", return_value=1704067200)
    def test_delayed_zoned_receipt_and_replay_after_fulfilment(self, clock):
        order = self.create()
        key = "a", order["id"]
        clock.return_value += 3600
        receipt = self.receipt(order, paid_at="2024-01-01T07:00:01+07:00")
        self.assertTrue(self.orders.payment(*key, receipt)["paid"])
        sent = self.orders.update(*key, state="delivered", delivery_id="wa-1")
        self.reopen()
        writes = self.db.total_changes
        self.assertEqual(self.orders.payment(*key, receipt), sent)
        self.assertEqual(self.orders.payment(*key, self.receipt(order, paid_at=1704067201)), sent)
        self.assertEqual(self.orders.payment(*key, self.receipt(order, paid_at=1704067202)), sent)
        self.assertEqual(self.db.total_changes, writes)
        with self.assertRaises(ValueError):
            self.orders.payment(*key, {**receipt, "reference": "TX-456"})
        self.assertEqual(self.orders.get(*key), sent)

    def test_forget_purges_only_selected_account_without_releasing_paid_reference(self):
        order = self.create()
        other = self.create(account="b")
        self.orders.proof("a", order["id"], "img1", self.receipt(order))
        self.orders.payment("a", order["id"], self.receipt(order))
        with self.db:
            self.orders.forget("a")
        self.reopen()
        self.assertEqual(self.orders.list("a"), [])
        self.assertEqual(self.orders.list("b"), [other])
        self.assertNotIn("TX-123", " ".join(self.db.iterdump()))
        new = self.create()
        self.assertNotEqual(new["id"], order["id"])
        fresh = self.orders.proof("a", new["id"], "img1", self.receipt(new, reference="new-reference"))
        self.assertNotIn("duplicate", fresh["proof"]["issues"])
        for candidate in (other, new):
            with self.assertRaises(ValueError):
                self.orders.payment(candidate["account"], candidate["id"], self.receipt(candidate))

    def test_claim_matching_every_field_cannot_pay_or_store_raw_media(self):
        order = self.create()
        key = "a", order["id"]
        fields = self.receipt(order, image=b"image-data", raw="photo-data", text="OCR raw", paid=True)
        fields.pop("order_id")
        result = self.orders.proof(*key, "fingerprint", fields)
        self.assertEqual(result["proof"]["status"], "matched")
        self.assertEqual(result["proof"]["issues"], [])
        self.assertEqual(result["proof"]["fields"]["amount"], 72000)
        self.assertEqual(result["state"], "awaiting_verification")
        self.assertFalse(result["paid"])
        self.assertNotIn("payment", result)
        self.reopen()
        self.assertEqual(self.orders.get(*key), result)
        self.assertNotRegex(" ".join(self.db.iterdump()), "image-data|photo-data|OCR raw")
        self.assertTrue(self.orders.payment(*key, self.receipt(order))["paid"])

    @patch("orders.time.time", return_value=1704067200)
    def test_proof_issues_are_distinct_from_funds(self, clock):
        order = self.create()
        key = "a", order["id"]
        receipt = self.receipt(order)
        for issue, fields in [
            ("unreadable", {}), ("unreadable", {"blurry": True}), ("ambiguous", {"ambiguous": True}),
            ("amount", {"amount": 1}), ("recipient", {"recipient": "B"}), ("currency", {"currency": "USD"}),
            ("order_id", {"order_id": "other"}), ("status", {"status": "pending"}),
            ("paid_at", {"paid_at": "2024-01-01T00:00:00"}), ("paid_at", {"paid_at": 1704067199}),
        ]:
            with self.subTest(issue=issue, fields=fields):
                evidence = {**receipt, **fields} if fields else {}
                result = self.orders.proof(*key, str(fields), evidence)
                self.assertEqual(result["proof"]["status"], "review")
                self.assertIn(issue, result["proof"]["issues"])
                self.assertFalse(result["paid"])
        clock.return_value += 91
        expired = self.orders.proof(*key, "old", self.receipt(order, reference="old"))
        self.assertIn("expired", expired["proof"]["issues"])
        self.assertFalse(expired["paid"])
        self.assertTrue(self.orders.payment(*key, receipt)["paid"])

    def test_duplicate_fingerprint_or_claimed_reference_cannot_reserve_funds(self):
        first, second = self.create(), self.create(chat="two")
        self.orders.proof("a", first["id"], "img1", self.receipt(first))
        self.reopen()
        key = "a", second["id"]
        for fingerprint, reference in [("img1", "new-reference"), ("img2", "TX-123")]:
            result = self.orders.proof(*key, fingerprint, self.receipt(second, reference=reference))
            self.assertIn("duplicate", result["proof"]["issues"])
            self.assertFalse(result["paid"])
        self.assertTrue(self.orders.payment(*key, self.receipt(second))["paid"])
        self.assertFalse(self.orders.get("a", first["id"])["paid"])

    def test_claiming_a_reference_already_paid_elsewhere_requires_review_even_without_prior_image(self):
        first, second = self.create(), self.create(chat="two")
        self.orders.payment("a", first["id"], self.receipt(first))
        result = self.orders.proof("a", second["id"], "img1", self.receipt(second))
        self.assertIn("duplicate", result["proof"]["issues"])
        self.assertFalse(result["paid"])

    def test_new_verified_receipt_resolves_earlier_failed_payment_lookup(self):
        order = self.create()
        key = "a", order["id"]
        self.orders.update(*key, issue="payment_not_verified")
        paid = self.orders.payment(*key, self.receipt(order))
        self.assertFalse(public(paid).get("issue"))

    def test_failed_downloads_do_not_prove_an_image_was_reused(self):
        for chat in ("one", "two"):
            order = self.create(chat=chat)
            result = self.orders.proof("a", order["id"], "", {})
            self.assertIn("unreadable", result["proof"]["issues"])
            self.assertNotIn("duplicate", result["proof"]["issues"])

    def test_payment_before_proof_cannot_be_downgraded_by_later_customer_media(self):
        order = self.create()
        key = "a", order["id"]
        receipt = self.receipt(order)
        self.orders.payment(*key, receipt)
        self.orders.update(*key, state="purchased")
        result = self.orders.proof(*key, "img1", receipt)
        self.assertEqual(result["proof"]["status"], "matched")
        result = self.orders.proof(*key, "img3", self.receipt(order, reference="different"))
        self.assertIn("reference", result["proof"]["issues"])
        result = self.orders.proof(*key, "img2", {})
        self.assertEqual(result["state"], "purchased")
        self.assertTrue(result["paid"])
        self.assertEqual(result["payment"]["reference"], "TX-123")

    def test_public_status_omits_internal_terms_claims_and_digital_secrets(self):
        order = self.create()
        key = "a", order["id"]
        self.orders.proof(*key, "img1", self.receipt(order))
        self.orders.payment(*key, self.receipt(order))
        progress = {"issue": "retry_delivery", "supplier_reference": "S-1", "delivery_id": "wa-1",
                    "payment_message_id": "wa-0", "payment_message_status": "accepted",
                    "delivered_at": 1234, "accepted_at": 1233}
        result = self.orders.update(*key, state="purchased", result={"code": "secret123"}, file="private-path",
                                    **progress)
        status = public(result)
        self.assertEqual({k: status[k] for k in progress}, progress)
        self.assertEqual(status["id"], order["id"])
        self.assertEqual(status["state"], "purchased")
        self.assertTrue(status["paid"])
        self.assertEqual(status["proof"], {"status": "matched", "issues": []})
        self.assertNotRegex(json.dumps(status), "item|store|cost|shop.png|Shop A|TX-123|secret123|private-path")
        malformed = self.orders.update(*key, supplier_reference={"code": "secret123"})
        self.assertNotIn("secret123", json.dumps(public(malformed)))
