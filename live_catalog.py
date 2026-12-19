"""Refresh only owner-mapped fields. Conversations never supply tool arguments."""

import asyncio
import hashlib
import json
import re
import time
from contextlib import nullcontext
from weakref import WeakValueDictionary

from .catalog_sources import read_source, via_agent
from .products import PUBLIC, _public, selling_price


def requested_fields(body, item):
    """Narrow a product read, never decide whether a chat gets a reply."""
    terms = set(re.findall(r"\w+", body.casefold()))
    topics = {
        "price": ("price", "harga", "harganya", "biaya", "how much", "cost"),
        "stock": ("stock", "stok", "stoknya", "ready", "tersedia", "available", "availability"),
        "warranty": ("garansi", "garansinya", "warranty"),
        "color": ("warna", "color"), "quality": ("kualitas", "quality"),
        **item.get("topics", {}),
    }
    needed = {key for key, words in topics.items()
              if any(w.casefold() in terms or (" " in w and w.casefold() in body.casefold()) for w in words)}
    if not needed or terms.intersection({"pesan", "beli", "order", "buy", "checkout"}):
        return None
    if "stock" in needed:
        needed.add("availability")

    pricing = item.get("applied_pricing", {})
    if "fixed" in pricing:
        needed.discard("price")
    elif "price" in needed and pricing:
        needed.update(("cost", "fee"))
    return needed


class LiveCatalog:
    def __init__(self, products, home, dispatch, active, on_change=None):
        self.products, self.home = products, home
        self.dispatch, self.active = dispatch, active
        self.on_change = on_change
        self.reader = read_source
        self.requests = {}
        self.menus = WeakValueDictionary()

    def menu(self, tool):
        return self.menus.setdefault(tool, asyncio.Lock()) if tool else nullcontext()

    async def _read(self, spec):
        tool = "telegram" if spec.get("kind") == "telegram" else spec.get("tool")
        async with self.menu(tool):
            try:
                values = await self.reader(spec, home=self.home, dispatch=self.dispatch)
                return values, "ok"
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                fallback = spec.get("fallback")
                if not via_agent(spec) and isinstance(fallback, dict):
                    fallback = {**spec, **fallback, "access": "dyra", "fields": spec["fields"]}
                    try:
                        return await self.reader(fallback, home=self.home, dispatch=self.dispatch), "ok"
                    except (OSError, ValueError, RuntimeError, TimeoutError) as failure:
                        return {}, type(failure).__name__
                # A source error may contain supplier credentials or a private URL.
                return {}, type(exc).__name__

    async def lookup(self, spec):
        key = json.dumps(spec, sort_keys=True)
        if key not in self.requests:
            pending = self.requests[key] = asyncio.create_task(self._read(spec))
            pending.add_done_callback(lambda _: self.requests.pop(key, None))
        return await asyncio.shield(self.requests[key])

    async def discover(self, rule, name, event, sales_rule):
        spec = {"access": "dyra", **rule, "product": {"name": name}}
        if not via_agent(spec):
            spec["match"] = {**spec.get("match", {}), spec.get("name_column", "name"): name}
        values, status = await self.lookup(spec)
        if status != "ok":
            return {"lookup_status": status, "products": []}
        public = rule.get("public", {})
        item = {"name": name, **values, **{k:v for k,v in public.items() if k in PUBLIC},
                "public": {k:v for k,v in public.items() if k not in PUBLIC}}
        if rule.get("pricing"):
            item["price"] = selling_price(item, rule["pricing"])
        # An unlisted offer lives only on the original inbound event and its order.
        # Never give the customer model the private product record.
        if "price" in item:
            key = "lookup-" + hashlib.sha256(name.casefold().encode()).hexdigest()
            event["_catalog_offer"] = (key, {**item, "_discovered": True})
            event["_catalog_rule"] = sales_rule
        return {"products": [_public(item)]}

    async def refresh(self, account, key, *, mode="live", body=""):
        item = self.products.get(account,key)
        sources = item.get("sources", {})
        if not isinstance(sources, dict) or not sources or not all(
                isinstance(spec,dict) and isinstance(spec.get("fields"),dict) for spec in sources.values()):
            return
        storage = self.products.storage(account,key)
        needed = requested_fields(body, item) if body and mode == "live" else None
        owners = {}
        for name, spec in sources.items():
            for field in spec["fields"]:
                owners.setdefault(field, []).append(name)
        selected, conflicts = {}, set()
        now = time.time()
        for name, spec in sources.items():
            interval = spec.get("interval_seconds",0)
            last = item.get("source_status", {}).get(name, {})
            fields = {}
            wanted = needed
            # A stock row can include the cost for the same quote without opening a second source.
            if (needed and "stock" in needed and "stock" in spec["fields"]
                    and item.get("applied_pricing") and "fixed" not in item["applied_pricing"]
                    and item.get("primary_sources", {}).get("stock", name) == name):
                wanted = needed | {"cost", "fee"}
            for field, column in spec["fields"].items():
                checked = last.get("checked", {}).get(field, 0) if "checked" in last else last.get("at", 0)
                due = interval and now >= checked + interval
                if mode == "schedule" and not due:
                    continue
                if mode == "live" and not spec.get("live", not interval) and not due:
                    continue
                if wanted is not None and field not in wanted:
                    continue
                preferred = item.get("primary_sources", {}).get(field)
                if preferred and preferred not in owners[field] or not preferred and len(owners[field]) > 1:
                    conflicts.add(field)
                elif not preferred or preferred == name:
                    fields[field] = column
            if fields:
                selected[name] = {**spec, "fields": fields}
                if via_agent(spec) or spec.get("fallback"):
                    selected[name]["product"] = {k: item[k] for k in ("name", "sku", "variant") if k in item}
        if not selected and not conflicts:
            return
        results = await asyncio.gather(*(self.lookup(spec) for spec in selected.values()))
        if not self.active() or storage != self.products.storage(account,key):
            return
        latest = self.products.get(account,key)
        if not latest or any(item.get(k) != latest.get(k) for k in
                             ("sources", "primary_sources", "name", "sku", "variant", "topics")):
            return
        # Do not overwrite a later stock edit or newer completed request.
        edited = {field for spec in selected.values() for field in spec["fields"]
                  if latest.get("provenance",{}).get(field) != item.get("provenance",{}).get(field)}
        item = latest
        statuses = dict(item.get("source_status",{}))
        failed = set(item.get("unverified_fields",[]))
        updates, origins = {}, {}
        failed.update(conflicts)
        for field in conflicts:
            for name in owners[field]:
                statuses[name] = {"status":"source_conflict","at":now}
        for name, (values, status) in zip(selected, results):
            checked = dict(statuses.get(name, {}).get("checked", {}))
            stamp = time.time()
            checked.update(dict.fromkeys(selected[name]["fields"], stamp))
            statuses[name] = {"status":status,"at":stamp,"checked":checked}
            for field in selected[name]["fields"]:
                if field in edited:
                    continue
                guard = item.get("stock_guard")
                if guard and field == "stock" and field in values:
                    if values[field] > guard["current"]:
                        statuses[name]["status"] = "stock_not_reconciled"
                        continue
                    updates["stock_guard"] = None
                if field not in values:
                    failed.add(field)
                else:
                    failed.discard(field)
                    updates[field] = values[field]
                    origins[field] = name
        self.products.save(account,key,{**updates,"source_status":statuses,"unverified_fields":sorted(failed)},
                           source=origins)
        if self.on_change:
            await self.on_change(account,key)

    async def due(self, accounts):
        seen = set()
        scheduled = []
        for account in list(accounts):
            for key, item in self.products.list(account).items():
                specs = item.get("sources")
                if not isinstance(specs,dict) or not any(isinstance(spec,dict) and spec.get("interval_seconds")
                                                         for spec in specs.values()):
                    continue
                real = self.products.storage(account,key)
                if real not in seen:
                    scheduled.append(self.refresh(account,key,mode="schedule"))
                    seen.add(real)
        if scheduled:
            await asyncio.gather(*scheduled)

    async def watch(self, accounts):
        try:
            while self.active():
                try:
                    await self.due(accounts)
                except (ValueError, OSError, RuntimeError):
                    # A changed link or an offline feed must not stop later refreshes.
                    pass
                await asyncio.sleep(1)
        finally:
            for task in list(self.requests.values()):
                task.cancel()
            await asyncio.gather(*self.requests.values(),return_exceptions=True)
