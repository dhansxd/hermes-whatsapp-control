"""Owner-to-worker fixture with real policy files and a synthetic transport."""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from test_contact_access import PLUGIN, Service, write_json


class ControlFixture(unittest.IsolatedAsyncioTestCase):
    owner = "15550100100"
    a = "15550100101@s.whatsapp.net"
    lid = "4021@lid"
    b = "15550100102@s.whatsapp.net"
    group = "102@g.us"
    mention = {"self_ids": ["901@lid"], "mentions": ["901@lid"]}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "plugin-data" / "hermes-whatsapp-control"
        self.root.mkdir(parents=True)
        write_json(self.root / "setup.json", {"owner": self.owner, "default_account": "shop"})
        write_json(self.root / "accounts.json", {"shop": {}, "other": {}})
        self.sent = []
        self.model = AsyncMock(return_value=SimpleNamespace(parsed={"action":"reply", "text":"Ready."}))
        self.start()

    def start(self):
        self.service = Service(self.root, SimpleNamespace(acomplete_structured=self.model), lambda: True)
        self.addCleanup(self.service.ledger.close)
        self.addCleanup(self.service.bot.close)
        self.service.ready = {name: {"status":"connected"} for name in self.service.accounts}
        self.service.bridge.call = self.transport

    async def transport(self, op, account, args=None):
        if op == "contacts":
            return [{"id": self.lid, "phone": self.a, "name": "A"}]
        if op == "group_list":
            return [{"id": self.group, "subject": "Shop group"}]
        self.assertIn(op, {"send_text", "send_media", "post_status", "forward_message", "react", "edit_text"})
        self.sent.append((op, account, args))
        return {"message_id":args["message_id"], "status":"accepted"}

    async def call(self, action, turn=None, **args):
        self.assertIn(action, PLUGIN.OWNER_ACTIONS)
        turn = turn or str(time.time_ns())
        if action in PLUGIN.READ_ACTIONS:
            return (await self.service.owner(turn, action, args))[args.get("accounts", ["shop"])[0]]
        plan = await self.service.owner(turn, "prepare", {"action":action, **args})
        result = await self.service.owner(turn, "execute", {"operation_id":plan["operation_id"]})
        self.assertTrue(all(r["state"] == "done" for r in result["results"]), result)
        return {"operation_id":plan["operation_id"], **result}

    def event(self, identifier, text, chat=None, **extra):
        chat = chat or self.a
        group = chat.endswith("@g.us")
        return dict({"account":"shop", "chat":chat, "chat_type":"group" if group else "dm",
                     "sender":self.a if group else chat, "id":identifier, "event":"message", "live":True,
                     "timestamp":time.time(), "text":text}, **extra)

    async def receive(self, *args, **kwargs):
        self.service.on_event(self.event(*args, **kwargs))
        if self.service.jobs:
            import asyncio
            await asyncio.gather(*list(self.service.jobs))
