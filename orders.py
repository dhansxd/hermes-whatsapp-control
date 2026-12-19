"""Durable WhatsApp orders, separate from conversations and customer claims."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import time
import uuid


def public(order):
    """Owner status only. Keep receipts, store settings and digital goods private."""
    keys = ("id", "account", "chat", "product_id", "quantity", "unit_price", "total", "currency",
            "created", "state", "paid", "issue", "supplier_reference", "delivery_id", "payment_message_id",
            "payment_message_status", "delivered_at", "accepted_at", "update_state")
    result = {k: order[k] for k in keys if isinstance(order.get(k), (str, int, float))}
    if "proof" in order:
        result["proof"] = {k: order["proof"][k] for k in ("status", "issues")}
    return result


def _timestamp(value):
    if type(value) in (int, float):
        return value
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is not None:
                return stamp.timestamp()
        except (ValueError, OverflowError, OSError):
            pass
    return None


def _digest(reference):
    return hashlib.sha256(reference.encode()).digest()


def response_issues(fields):
    issues = [flag for flag in ("partial", "stale", "ambiguous") if fields.get(flag)]
    if fields.get("failed") or fields.get("error") or fields.get("success") is False:
        issues.append("failed")
    return issues


def _check(order, fields, *, evidence=False):
    """Compare only transaction facts. A customer claim cannot reserve a payment."""
    if not isinstance(fields, dict):
        fields = {}
    issues = response_issues(fields)
    expected = {"amount": order["total"], "currency": order["currency"],
                "recipient": order["store"].get("recipient"), "status": "paid"}
    if not evidence or "order_id" in fields:
        expected["order_id"] = order["id"]
    for key in ("account", "chat"):
        if key in fields and fields[key] != order[key]:
            issues.append(key)
    facts = {}
    for key, value in expected.items():
        actual = fields.get(key)
        if type(actual) in (str, int):
            facts[key] = actual
        if not value or key not in facts or type(actual) is not type(value) or actual != value:
            issues.append(key)
    reference = fields.get("reference")
    if isinstance(reference, str) and reference.strip():
        facts["reference"] = reference.strip()
        if order["paid"] and facts["reference"] != order["payment"]["reference"]:
            issues.append("reference")
    else:
        issues.append("reference")
    paid_at = _timestamp(fields.get("paid_at"))
    now = time.time()
    if paid_at is None or not order["created"] <= paid_at <= now:
        issues.append("paid_at")
    else:
        facts["paid_at"] = paid_at
        ttl = order["store"].get("proof_ttl_seconds")
        if evidence and ttl is not None and now - paid_at > ttl:
            issues.append("expired")
    if not fields or fields.get("blurry") or fields.get("unreadable") or fields.get("readable") is False:
        issues.append("unreadable")
    return facts, issues


def merchant_receipt(order, receipt):
    facts, issues = _check(order, receipt)
    if issues:
        raise ValueError("Payment mismatch: " + ", ".join(issues))
    return facts


class Orders:
    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS sales_orders(
            id TEXT PRIMARY KEY, account TEXT NOT NULL, chat TEXT NOT NULL, message_id TEXT NOT NULL,
            data TEXT NOT NULL, UNIQUE(account,chat,message_id))""")
        db.execute("CREATE TABLE IF NOT EXISTS debit_sequence(id INTEGER PRIMARY KEY, number INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS used_purchases(digest BLOB PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS used_payments(digest BLOB PRIMARY KEY)")
        db.execute("""CREATE TABLE IF NOT EXISTS sales_proofs(
            account TEXT, digest BLOB, PRIMARY KEY(digest, account))""")

    def mark_proof_message(self, account, chat, message):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO sales_proofs VALUES(?,?)",
                            (account, _digest(f"message:{chat}:{message}")))

    def is_proof_message(self, account, chat, message):
        return self.db.execute("SELECT 1 FROM sales_proofs WHERE account=? AND digest=?",
                               (account, _digest(f"message:{chat}:{message}"))).fetchone() is not None

    def bind_phone(self, account, lid, phone):
        # Attach an unresolved order only on its first known phone mapping.
        with self.db:
            self.db.execute("""UPDATE OR IGNORE sales_orders SET chat=?,data=json_set(data,'$.chat',?)
                               WHERE account=? AND chat=?""",(phone,phone,account,lid))

    def forget(self, account):
        # Unlink discards customer data, keeping only digests of consumed references.
        self.db.execute("DELETE FROM sales_orders WHERE account=?", (account,))
        self.db.execute("DELETE FROM sales_proofs WHERE account=?", (account,))

    def draft(self, account, chat, message_id, product_id, item, quantity, store, *, source_id=""):
        key = account, chat, message_id
        lookup = "SELECT data FROM sales_orders WHERE account=? AND chat=? AND message_id=?"
        row = self.db.execute(lookup, key).fetchone()
        if row:
            return json.loads(row[0])
        price, stock = item.get("price"), item.get("stock")
        if type(quantity) is not int or quantity < 1 or type(price) is not int or price < 1:
            raise ValueError("An order needs a positive quantity and unit price in rupiah.")
        if stock is not None and quantity > stock:
            raise ValueError("Insufficient stock.")
        return {
            "id": uuid.uuid4().hex, "account": account, "chat": chat, "message_id": message_id,
            "product_id": product_id, "item": item, "quantity": quantity, "unit_price": price,
            "total": price * quantity, "currency": "IDR", "created": int(time.time()),
            "store": store, "source_id": source_id, "state": "awaiting_payment", "paid": False,
        }

    def create(self, *args, **kwargs):
        return self.record(self.draft(*args, **kwargs))

    def record(self, order):
        key = order["account"], order["chat"], order["message_id"]
        with self.db:
            self.db.execute("""INSERT INTO sales_orders VALUES(?,?,?,?,?)
                ON CONFLICT(account,chat,message_id) DO NOTHING""", (order["id"], *key, json.dumps(order)))
            return json.loads(self.db.execute(
                "SELECT data FROM sales_orders WHERE account=? AND chat=? AND message_id=?", key).fetchone()[0])

    def get(self, account, order_id):
        row = self.db.execute("SELECT data FROM sales_orders WHERE account=? AND id=?",
                              (account, order_id)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, account, *, chat=None, state=None):
        sql = "SELECT data FROM sales_orders WHERE account=?"
        params = [account]
        if chat is not None:
            sql += " AND chat=?"
            params.append(chat)
        if state is not None:
            sql += " AND json_extract(data,'$.state')=?"
            params.append(state)
        return [json.loads(row[0]) for row in self.db.execute(sql + " ORDER BY rowid DESC", params)]

    def claim_purchase(self, seller, reference):
        """An external reference can only fulfill one order, even across accounts."""
        token = _digest(json.dumps([seller, reference.strip()]))
        return bool(self.db.execute("INSERT OR IGNORE INTO used_purchases VALUES(?)",(token,)).rowcount)

    def next_number(self):
        number, = self.db.execute("""INSERT INTO debit_sequence VALUES(1,1)
            ON CONFLICT(id) DO UPDATE SET number=number+1 RETURNING number""").fetchone()
        return number

    def reserve(self, account, order_id, **details):
        # Sequence follows the debit request, independent of the wall clock or response order.
        with self._edit(account,order_id) as order:
            order.update(state="debit_unknown",issue=None,debit_number=self.next_number(),**details)
            return order

    def reserved(self, storage):
        return self.db.execute("""SELECT COALESCE(SUM(json_extract(data,'$.quantity')),0)
            FROM sales_orders WHERE json_extract(data,'$.state')='debit_unknown'
            AND json_extract(data,'$.storage[0]')=? AND json_extract(data,'$.storage[1]')=?""",
            storage).fetchone()[0]

    @contextmanager
    def _edit(self, account, order_id):
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            order = self.get(account, order_id)
            if order is None:
                raise ValueError("Unknown order for this account.")
            before = order.copy()
            yield order
            if order != before:
                self.db.execute("UPDATE sales_orders SET data=? WHERE account=? AND id=?",
                                (json.dumps(order), account, order_id))

    def update(self, account, order_id, **changes):
        with self._edit(account, order_id) as order:
            order.update(changes)
            return order

    def proof(self, account, order_id, fingerprint, fields):
        with self._edit(account, order_id) as order:
            facts, issues = _check(order, fields, evidence=True)
            reference = facts.get("reference")
            digests = []
            if fingerprint:
                digests.append(_digest("file:" + fingerprint))
            if reference:
                digests.append(_digest("reference:" + reference))
            reused = any(self.db.execute("SELECT 1 FROM sales_proofs WHERE digest=?", (d,)).fetchone()
                         for d in digests)
            if reference and reference != order.get("payment", {}).get("reference"):
                reused = reused or self.db.execute("SELECT 1 FROM used_payments WHERE digest=?",
                                                   (_digest(reference),)).fetchone()
            if reused:
                issues.append("duplicate")
            self.db.executemany("INSERT OR IGNORE INTO sales_proofs VALUES(?,?)", [(account, d) for d in digests])
            order["proof"] = {"status": "review" if issues else "matched", "issues": issues, "fields": facts}
            if order["state"] == "awaiting_payment":
                order["state"] = "awaiting_verification"
            return order

    def payment(self, account, order_id, receipt):
        """Record a merchant-side transaction, including one received before a proof."""
        with self._edit(account, order_id) as order:
            facts = merchant_receipt(order, receipt)
            if order["paid"]:
                return order
            digest = _digest(facts["reference"])
            inserted = self.db.execute("INSERT OR IGNORE INTO used_payments VALUES(?)", (digest,))
            if not inserted.rowcount:
                raise ValueError("Payment reference already used.")
            order.update(state="paid", paid=True, payment=facts)
            rule = order["item"].get("on_sale", order["store"].get("on_sale"))
            if isinstance(rule, dict) and rule.get("when") == "paid":
                order["update_state"] = "pending"
            order.pop("pending_receipt",None)
            if order.get("issue") == "payment_not_verified":
                del order["issue"]
            return order
