"""Account catalogue and chat-local public sales context. Private fields stay with the owner."""
import json
import re

PUBLIC = ("name", "year", "color", "mileage", "condition", "location", "price", "availability", "description")
_SIGNALS = {
    "cod": r"\b(cod|cash on delivery|bayar di tempat)\b",
    "arrival": r"\b((sudah|udah|sdh|wis|sampun|baru) (sampai|nyampe|samp[eé]|tekan|tiba)|arrived|i.m here)\b",
    "payment": r"\b(dp|uang muka|transfer|tf|bayar|pembayaran|paid|payment|deposit)\b",
}


def signals(text):
    return [key for key, pattern in _SIGNALS.items() if re.search(pattern, text, re.I)]


def _score(product, words):
    return len(words & set(re.findall(r"\w+", " ".join(str(product.get(field, ""))
                                                       for field in ("name", "color", "year")).casefold())))


class Products:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS products(
                account TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY(account,id));
            CREATE TABLE IF NOT EXISTS interests(
                account TEXT, chat TEXT, sender TEXT, product TEXT,
                PRIMARY KEY(account,chat,sender));
            CREATE TABLE IF NOT EXISTS agreements(
                account TEXT, chat TEXT, sender TEXT, product TEXT, agreement TEXT,
                PRIMARY KEY(account,chat,sender,product));
        """)

    def forget(self, account):
        self.db.execute("DELETE FROM products WHERE account=?", (account,))
        self.db.execute("DELETE FROM interests WHERE account=?", (account,))
        self.db.execute("DELETE FROM agreements WHERE account=?", (account,))

    def list(self, account):
        return {key: json.loads(data) for key, data in self.db.execute(
            "SELECT id,data FROM products WHERE account=?", (account,))}

    def get(self, account, identifier):
        row = self.db.execute("SELECT data FROM products WHERE account=? AND id=?", (account, identifier)).fetchone()
        return json.loads(row[0]) if row else {}

    def save(self, account, identifier, updates):
        data = {**self.get(account, identifier), **updates}
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO products VALUES(?,?,?)",
                            (account, identifier, json.dumps(data, ensure_ascii=False)))
        return data

    def remove(self, account, identifier):
        with self.db:
            self.db.execute("DELETE FROM products WHERE account=? AND id=?", (account, identifier))
            self.db.execute("DELETE FROM interests WHERE account=? AND product=?", (account, identifier))
            self.db.execute("DELETE FROM agreements WHERE account=? AND product=?", (account, identifier))

    def remember(self, account, chat, sender, identifier, agreement=None):
        with self.db:
            if identifier:
                self.db.execute("INSERT OR REPLACE INTO interests VALUES(?,?,?,?)",
                                (account, chat, sender, identifier))
                if agreement is not None:
                    self.db.execute("INSERT OR REPLACE INTO agreements VALUES(?,?,?,?,?)",
                                    (account, chat, sender, identifier, agreement))
            else:
                self.db.execute("DELETE FROM interests WHERE account=? AND chat=? AND sender=?", (account, chat, sender))
                self.db.execute("DELETE FROM agreements WHERE account=? AND chat=? AND sender=?", (account, chat, sender))

    def interest(self, account, chat, sender):
        return self.db.execute("""SELECT product,agreement FROM interests LEFT JOIN agreements
                               USING(account,chat,sender,product) WHERE account=? AND chat=? AND sender=?""",
                               (account, chat, sender)).fetchone() or (None, None)

    def context(self, account, chat, sender, rule, body, quoted=None, *, retain=True):
        ids = rule.get("product_ids", [])
        if not ids and not quoted:
            return {}
        items = self.list(account)
        if ids != ["*"]:
            items = {key: items[key] for key in ids if key in items}
        if quoted:
            items = {quoted: items[quoted]} if quoted in items else {}
        if not items:
            return {}
        key = account, chat, sender
        previous, _ = self.interest(*key)
        words = set(re.findall(r"\w+", body.casefold()))
        scores = {name: _score(value, words) for name, value in items.items()}
        best = max(scores.values())
        selected = [name for name in items if scores[name] == best]
        if not best and previous in selected:
            selected = [previous]
        result = {"products": [{k: items[name][k] for k in PUBLIC
                                if isinstance(items[name].get(k), (str, int, float))} for name in selected]}
        if len(selected) == 1:
            product = selected[0]
            terms = self.db.execute("SELECT agreement FROM agreements WHERE account=? AND chat=? AND sender=? AND product=?",
                                    (*key, product)).fetchone()
            if terms and terms[0]:
                result["agreement"] = terms[0]
            if retain and previous != product and (best or quoted):
                self.remember(*key, product)
        return result
