"""Account catalogue and chat-local public sales context. Private fields stay with the owner."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import re
import time

PUBLIC = ("name", "year", "color", "mileage", "condition", "location", "price", "availability", "description",
          "sku", "variant", "stock", "unit", "warranty", "quality", "specs")
_SIGNALS = {
    "cod": r"\b(cod|cash on delivery|bayar di tempat)\b",
    "arrival": r"\b((sudah|udah|sdh|wis|sampun|baru) (sampai|nyampe|samp[eé]|tekan|tiba)|arrived|i.m here)\b",
    "payment": r"\b(dp|uang muka|transfer|tf|bayar|pembayaran|paid|payment|deposit)\b",
}


def signals(text):
    return [key for key, pattern in _SIGNALS.items() if re.search(pattern, text, re.I)]


def _money(value):
    if isinstance(value, bool):
        raise ValueError("Expected a rupiah amount.")
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Expected a rupiah amount.") from None
    if not amount.is_finite() or amount < 0:
        raise ValueError("Invalid amount.")
    return amount


def selling_price(item, rule):
    """Compute a unit price once from supplier cost and applicable fee."""
    if set(rule) == {"fixed"}:
        price = _money(rule["fixed"])
    elif set(rule) in ({"add"}, {"percent"}):
        if item.get("cost") is None:
            return None
        base = _money(item["cost"]) + _money(item.get("fee") or 0)
        price = base + (_money(rule["add"]) if "add" in rule else base * _money(rule["percent"]) / 100)
    else:
        raise ValueError("Choose one of fixed, add or percent.")
    return int(price.to_integral_value(rounding=ROUND_HALF_UP))


def public_field(key):
    return key in PUBLIC or (key.startswith("public.") and bool(key[7:].strip()))


_PRIVATE_FIELDS = {"private", "cost", "fee", "supplier", "margin", "balance", "minimum",
                   "sources", "pricing", "password", "token", "api_key", "fulfillment", "on_sale"}


def _customer_value(value):
    if isinstance(value, list):
        return [_customer_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _customer_value(v) for k,v in value.items() if k.casefold() not in _PRIVATE_FIELDS}
    return value


def _public(item):
    data = {k: item[k] for k in PUBLIC if isinstance(item.get(k), (str, int, float))}
    if isinstance(item.get("specs"), dict):
        data["specs"] = {k:v for k,v in item["specs"].items() if isinstance(v, (str, int, float))
                         and k.casefold() not in _PRIVATE_FIELDS}
    # Only the owner's explicitly public attributes can extend the standard fields.
    public = dict(item.get("public") or {})
    public.update({k[7:]:v for k,v in item.items() if k.startswith("public.")})
    missing = set(item.get("unverified_fields",()))
    for key in missing:
        if key.startswith("public."):
            public.pop(key[7:],None)
    if public:
        data["public"] = _customer_value(public)
    if item.get("applied_pricing"):
        missing.discard("price")  # A computed price replaces a redundant raw price column.
    for field in missing:
        data.pop(field,None)
    if missing & {"stock","availability"}:
        data["availability"] = "unverified"
    if missing & {"cost","fee"} and "fixed" not in item.get("applied_pricing",{}):
        data.pop("price",None)
    return data


def _words(text):
    return re.findall(r"\w+", str(text).casefold())


def _score(item, words, body):
    sku = str(item.get("sku") or "").strip().casefold()
    exact = bool(sku and re.search(r"(?<![\w-])" + re.escape(sku) + r"(?![\w-])", body.casefold()))
    fields = [item.get(k, "") for k in ("name", "variant", "color", "year")]
    aliases = item.get("aliases", [])
    fields.extend(aliases if isinstance(aliases, list) else [aliases])
    variant = str(item.get("variant") or "").strip().casefold()
    length = len(variant) if variant and re.search(r"(?<!\w)" + re.escape(variant) + r"(?!\w)",body.casefold()) else 0
    return len(sku) if exact else 0, length, len(words.intersection(word for field in fields for word in _words(field)))


# A short elliptical question can refer to the last item. Never treat an
# unrecognised product name as evidence for a previously selected product.
_FOLLOWUP = set(_words("masih ada ready stok stock berapa harga harganya garansi garansinya deal "
                       "yang itu ini nya kak bang ya bisa beli pesan mau saya ambil order bayar "
                       "gimana kalau tersisa sisa apa untuk dong berapa hargane piro is it available price how much"))


class Products:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS products(
                account TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY(account,id));
            CREATE TABLE IF NOT EXISTS catalog_links(
                account TEXT, catalog TEXT, PRIMARY KEY(account,catalog));
            CREATE TABLE IF NOT EXISTS product_origins(
                account TEXT, id TEXT, catalog TEXT, PRIMARY KEY(account,id));
            CREATE TABLE IF NOT EXISTS price_rules(
                account TEXT, scope TEXT, rule TEXT, PRIMARY KEY(account,scope));
            CREATE TABLE IF NOT EXISTS interests(
                account TEXT, chat TEXT, sender TEXT, product TEXT,
                PRIMARY KEY(account,chat,sender));
            CREATE TABLE IF NOT EXISTS agreements(
                account TEXT, chat TEXT, sender TEXT, product TEXT, agreement TEXT,
                PRIMARY KEY(account,chat,sender,product));
        """)

    def forget(self, account):
        for table in ("catalog_links", "product_origins", "price_rules", "products", "interests", "agreements"):
            self.db.execute(f"DELETE FROM {table} WHERE account=?", (account,))

    def catalogs(self, account):
        return [r[0] for r in self.db.execute("SELECT catalog FROM catalog_links WHERE account=?", (account,))]

    def link(self, account, catalog, *, remove=False, pricing=None, share=()):
        if not isinstance(catalog, str) or not catalog.strip() or "/" in catalog:
            raise ValueError("Use a catalogue name without a slash.")
        with self.db:
            if remove:
                removed = self.db.execute("DELETE FROM catalog_links WHERE account=? AND catalog=?", (account,catalog))
                if not removed.rowcount:
                    return {"catalogs":self.catalogs(account)}
                for key, in self.db.execute("SELECT id FROM product_origins WHERE account=? AND catalog=?",
                                            (account,catalog)).fetchall():
                    self._forget_item(account,key)
                for table, column in (("interests","product"),("agreements","product"),("price_rules","scope")):
                    self.db.execute(f"DELETE FROM {table} WHERE account=? AND instr({column},?)=1",
                                    (account, catalog + "/"))
            else:
                if any(self.db.execute(f"SELECT 1 FROM {table} WHERE account=? AND instr(id,?)=1",
                                       (account,catalog + "/")).fetchone()
                       for table in ("products", "product_origins")):
                    raise ValueError("This prefix is already used by a private product.")
                self.db.execute("INSERT OR IGNORE INTO catalog_links VALUES(?,?)", (account,catalog))
                for key in share:
                    if self.db.execute("SELECT 1 FROM product_origins WHERE account=? AND id=? AND catalog=?",
                                       (account,key,catalog)).fetchone():
                        continue
                    destination = ":"+catalog, catalog+"/"+key
                    if self.db.execute("SELECT 1 FROM products WHERE account=? AND id=?",destination).fetchone():
                        raise ValueError("A product with this ID already exists in the selected catalogue.")
                    moved = self.db.execute("UPDATE products SET account=?, id=? WHERE account=? AND id=?",
                                            (*destination,account,key))
                    if not moved.rowcount:
                        raise ValueError("Select private products on their original account.")
                    # Move the hold with the row, leaving the buyer's original product ID intact.
                    if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='sales_orders'").fetchone():
                        self.db.execute("""UPDATE sales_orders SET data=json_set(data,'$.storage',json_array(?,?))
                            WHERE account=? AND json_extract(data,'$.state')='debit_unknown'
                            AND json_extract(data,'$.storage[0]')=? AND json_extract(data,'$.storage[1]')=?""",
                            (*destination,account,account,key))
                    self.db.execute("INSERT INTO product_origins VALUES(?,?,?)",(account,key,catalog))
                if pricing is not None:
                    self._rule(":"+catalog, "", pricing)
        return {"catalogs":self.catalogs(account)}

    def _rule(self, account, scope, pricing):
        if pricing:
            selling_price({"cost":0}, pricing)
            self.db.execute("INSERT OR REPLACE INTO price_rules VALUES(?,?,?)",
                            (account, scope, json.dumps(pricing)))
        else:
            self.db.execute("DELETE FROM price_rules WHERE account=? AND scope=?", (account,scope))

    def price(self, account, payload):
        catalog = payload.get("catalog")
        if catalog and catalog not in self.catalogs(account):
            raise ValueError("Catalogue not linked to this account.")
        scope = payload.get("product_id") or (catalog + "/" if catalog else "")
        with self.db:
            self._rule(account, scope, payload["pricing"])
        return {"scope":scope, "pricing":payload["pricing"]}

    def origins(self, account):
        return dict(self.db.execute("SELECT id,catalog FROM product_origins WHERE account=?", (account,)))

    def storage(self, account, identifier):
        origin = self.origins(account).get(identifier)
        if origin:
            return ":"+origin, origin+"/"+identifier
        prefix, sep, _ = identifier.partition("/")
        if sep and prefix in self.catalogs(account):
            return ":"+prefix, identifier
        return account, identifier

    def readers(self, account, identifier):
        store, key = self.storage(account,identifier)
        if store == account:
            return [(account, identifier)]
        readers = []
        for reader, in self.db.execute("SELECT account FROM catalog_links WHERE catalog=?", (store[1:],)):
            suffix = key.partition("/")[2]
            local = suffix if self.origins(reader).get(suffix) == store[1:] else key
            readers.append((reader,local))
        return readers

    def list(self, account):
        stores = [account] + [":"+key for key in self.catalogs(account)]
        rules = {(a,k): json.loads(v) for store in stores for a,k,v in self.db.execute(
            "SELECT account,scope,rule FROM price_rules WHERE account=?", (store,))}
        result = {}
        origins = {catalog+"/"+key:key for key,catalog in self.origins(account).items()}
        for store in stores:
            for key, data in self.db.execute("SELECT id,data FROM products WHERE account=?", (store,)):
                key = origins.get(key,key)
                item = json.loads(data)
                candidates = [("product", rules.get((account,key)))]
                if store != account:
                    candidates.append(("account_catalog", rules.get((account,store[1:]+"/"))))
                candidates.extend([("account",rules.get((account,""))), ("item",item.get("pricing")),
                                   ("catalog",rules.get((store,"")))])
                for source, rule in candidates:
                    if rule:
                        try:
                            item["price"] = selling_price(item, rule)
                        except (ValueError, ArithmeticError, TypeError):
                            # Old catalogues may contain a free-form cost like "ask".
                            item["price"] = None
                        item["price_source"] = source
                        item["applied_pricing"] = rule
                        break
                if item.get("stock") == 0 and item.get("availability") != "sold":
                    item["availability"] = "out_of_stock"
                result[key] = item
        return result

    def get(self, account, identifier):
        return self.list(account).get(identifier, {})

    def save(self, account, identifier, updates, *, source="owner", checked=None):
        store, identifier = self.storage(account, identifier)
        row = self.db.execute("SELECT data FROM products WHERE account=? AND id=?", (store, identifier)).fetchone()
        previous = json.loads(row[0]) if row else {}
        facts = dict(previous.get("provenance", {}))
        when = time.time() if checked is None else checked
        for name in updates:
            if not public_field(name) and name not in {"fee","cost","public"}:
                continue
            facts[name] = {"source":source[name] if isinstance(source,dict) else source, "at":when}
        data = {**previous, **updates, "provenance":facts}
        if "public" in updates:
            data["public"] = {**previous.get("public",{}), **(updates["public"] or {})}
            for name in updates["public"] or {}:
                key = "public." + name
                data.pop(key,None)
                facts[key] = facts["public"]
        if "sources" in updates:
            sources = data["sources"]
            if not isinstance(sources,dict) or any(not isinstance(spec,dict) or
                    not isinstance(spec.get("fields"),dict) or not spec["fields"] or
                    any(not public_field(k) and k not in {"cost","fee"} for k in spec["fields"]) or
                    not isinstance(spec.get("interval_seconds",0),(int,float)) or spec.get("interval_seconds",0)<0
                    for spec in sources.values()):
                raise ValueError("Map source fields to public product facts, fee or cost.")
            data["unverified_fields"] = sorted({k for spec in sources.values() for k in spec["fields"]})
            data["source_status"] = {}
            if previous.get("sources") != sources:
                data.pop("stock_guard", None)
        if source == "owner":
            if "stock" in updates:
                data.pop("stock_guard", None)
            supplied = set(updates) | {"public." + key for key in updates.get("public") or {}}
            missing = set(data.get("unverified_fields", ()))
            if "primary_sources" in updates:
                priorities = data.get("primary_sources") or {}
                old = previous.get("primary_sources") or {}
                if old.get("stock") != priorities.get("stock"):
                    data.pop("stock_guard", None)
                missing.update(k for k in old.keys() | priorities.keys() if old.get(k) != priorities.get(k))
                data["source_status"] = {}
            if missing:
                data["unverified_fields"] = sorted(missing - supplied)
        if data.get("pricing"):
            selling_price(data, data["pricing"])
        for key in ("cost", "fee", "stock"):
            if key in updates and data.get(key) is not None:
                data[key] = int(_money(data[key]))
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO products VALUES(?,?,?)",
                            (store, identifier, json.dumps(data, ensure_ascii=False)))
        return data

    def consume(self, order, remaining):
        """Use the supplier result or move local stock once inside the order transaction."""
        rule = order["item"].get("on_sale", order["store"].get("on_sale"))
        if rule == "manual":
            order["update_state"] = "manual"
            return
        if isinstance(rule, dict):
            order.setdefault("update_state", "pending")
        storage = tuple(order["storage"])
        row = self.db.execute("SELECT data FROM products WHERE account=? AND id=?",storage).fetchone()
        if not row:
            return
        item = json.loads(row[0])
        for field in ("supplier","sku","variant"):
            if order["item"].get(field)!=item.get(field):
                return
        if item.get("on_sale") != order["item"].get("on_sale"):
            order["update_state"] = "rule_changed"
            return
        current = item.get("provenance",{}).get("stock")
        checked = order["stock_check"]
        # Local deductions share the same absolute count. A newer stock reading supersedes it.
        base = (current or {}).get("base",current)
        if base != (checked or {}).get("base",checked):
            return
        # An absolute supplier count already includes earlier requests, regardless
        # of the order in which their receipts reach us after a restart.
        number = order.get("debit_number",0)
        previous = (current or {}).get("latest_debit",0)
        covered = (current or {}).get("counted_through",0)
        if covered and number <= covered:
            return
        movement = {"source":"purchase","at":time.time(),"base":base,
                    "latest_debit":max(number,previous),"counted_through":covered}
        before = item.get("stock")
        if number >= previous and type(remaining) is int and remaining>=0:
            item["stock"] = remaining
            movement["counted_through"] = number
        elif type(item.get("stock")) is int:
            item["stock"] = max(0,item["stock"] - order["quantity"])
        else:
            return
        order.setdefault("update_state", "local")
        order["updated_stock"] = item["stock"]
        if item.get("sources") and before != item["stock"]:
            item["stock_guard"] = {"previous":before, "current":item["stock"]}
        item.setdefault("provenance",{})["stock"] = movement
        self.db.execute("UPDATE products SET data=? WHERE account=? AND id=?",(json.dumps(item),*storage))

    def _forget_item(self, account, identifier):
        for table, column in (("interests","product"), ("agreements","product"),
                              ("price_rules","scope"), ("product_origins","id")):
            self.db.execute(f"DELETE FROM {table} WHERE account=? AND {column}=?", (account, identifier))

    def remove(self, account, identifier):
        with self.db:
            self.db.execute("DELETE FROM products WHERE account=? AND id=?", self.storage(account,identifier))
            for reader, key in self.readers(account, identifier):
                self._forget_item(reader, key)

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

    def select(self, account, chat, sender, rule, body, quoted=None, *, retain_empty=False):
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
        if quoted:
            return items
        words = set(_words(body))
        scores = {name: _score(value, words, body) for name, value in items.items()}
        best = max(scores.values())
        if not any(best):
            if (not words and not retain_empty) or (words and words <= {"kak","bang","ya","dong"}) or words - _FOLLOWUP - {w for w in words if w.isdecimal()}:
                return {}
            previous, _ = self.interest(account, chat, sender)
            if previous in items:
                return {previous:items[previous]}
            return {} if rule.get("lookup") else items
        return {name:items[name] for name in items if scores[name] == best}

    def context(self, account, chat, sender, rule, body, quoted=None, *, retain=True):
        key = account, chat, sender
        items = self.select(*key, rule, body, quoted, retain_empty=not retain)
        if not items:
            return {}
        selected = list(items)
        result = {"products": [_public(item) for item in items.values()]}
        if len(selected) == 1:
            product = selected[0]
            terms = self.db.execute("SELECT agreement FROM agreements WHERE account=? AND chat=? AND sender=? AND product=?",
                                    (*key, product)).fetchone()
            if terms and terms[0]:
                result["agreement"] = terms[0]
            if retain and self.interest(*key)[0] != product:
                self.remember(*key, product)
        return result
