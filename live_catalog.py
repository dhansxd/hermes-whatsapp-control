"""Refresh only owner-mapped fields. Conversations never supply tool arguments."""

import asyncio
import json
import time
from contextlib import nullcontext
from weakref import WeakValueDictionary

from .catalog_sources import read_source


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
                # A source error may contain supplier credentials or a private URL.
                return {}, type(exc).__name__

    async def lookup(self, spec):
        key = json.dumps(spec, sort_keys=True)
        if key not in self.requests:
            pending = self.requests[key] = asyncio.create_task(self._read(spec))
            pending.add_done_callback(lambda _: self.requests.pop(key, None))
        return await asyncio.shield(self.requests[key])

    async def refresh(self, account, key, *, mode="live"):
        item = self.products.get(account,key)
        sources = item.get("sources", {})
        if not isinstance(sources, dict) or not sources or not all(
                isinstance(spec,dict) and isinstance(spec.get("fields"),dict) for spec in sources.values()):
            return
        storage = self.products.storage(account,key)
        selected = {}
        now = time.time()
        for name, spec in sources.items():
            interval = spec.get("interval_seconds",0)
            checked = item.get("source_status",{}).get(name,{}).get("at",0)
            due = interval and now >= checked + interval
            if mode == "schedule" and not due:
                continue
            if mode == "live" and not spec.get("live",not interval) and not due:
                continue
            selected[name] = spec
        if not selected:
            return
        results = await asyncio.gather(*(self.lookup(spec) for spec in selected.values()))
        if not self.active() or storage != self.products.storage(account,key):
            return
        latest = self.products.get(account,key)
        if not latest or sources != latest.get("sources"):
            return
        # Do not overwrite a later stock edit or newer completed request.
        edited = {field for spec in selected.values() for field in spec["fields"]
                  if latest.get("provenance",{}).get(field) != item.get("provenance",{}).get(field)}
        item = latest
        statuses = dict(item.get("source_status",{}))
        failed = set(item.get("unverified_fields",[]))
        updates, origins = {}, {}
        owners = {}
        for name, spec in sources.items():
            for field in spec["fields"]:
                owners.setdefault(field,[]).append(name)
        for name, (values, status) in zip(selected, results):
            statuses[name] = {"status":status,"at":time.time()}
            for field in selected[name]["fields"]:
                if field in edited:
                    continue
                preferred = item.get("primary_sources",{}).get(field)
                if len(owners[field]) > 1 and preferred not in owners[field]:
                    failed.add(field)
                    statuses[name]["status"] = "source_conflict"
                    continue
                if preferred and preferred != name:
                    continue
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
