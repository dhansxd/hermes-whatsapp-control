import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from control_fixture import ControlFixture
from test_contact_access import write_json
from wa_contact_access_test import cli, runtime, service


class AccountControlTest(ControlFixture):
    async def test_account_personas_leave_permissions_owner_and_manual_pause_in_effect(self):
        await self.call("save_product", product_id="bag", product={"name": "Canvas bag"})
        await self.call("set_sales", sales_scope="dm", product_ids=["bag"])
        await self.call("set_persona", accounts=["shop"], persona_scope="all", instructions="Store A")
        await self.receive("catalog-setup-permission", "Do you have the Canvas bag?")
        self.model.assert_not_called()
        await self.call("configure", accounts=["shop"], policy={"dm_mode": "all", "group_mode": "off"})
        await self.call("pause", accounts=["shop"], chat="15550100103", until_resumed=True)
        for chat in (self.a, self.b, self.group, self.owner + "@s.whatsapp.net", "15550100103@s.whatsapp.net"):
            await self.receive("permission-" + chat, "Do you have it?", chat=chat)
        self.assertEqual([args["chat"] for _, _, args in self.sent], [self.a, self.b])

    async def test_three_restarted_accounts_handle_identical_messages_concurrently(self):
        write_json(self.root / "accounts.json", {key: {} for key in ("shop", "other", "branch")})
        self.start()
        for name in ("shop", "other", "branch"):
            await self.call("configure", accounts=[name], policy={"dm_mode": "all", "instructions": "Store " + name})
        self.start()
        prompts, all_started = [], asyncio.Event()

        async def model(**kwargs):
            prompts.append(str(kwargs))
            if len(prompts) == 3:
                all_started.set()
            await all_started.wait()
            return SimpleNamespace(parsed={"action": "reply", "text": "Ready."})

        self.model.side_effect = model
        for account in ("shop", "other", "branch"):
            self.service.on_event(self.event("same-id", "Available?", account=account))
        await asyncio.wait_for(asyncio.gather(*self.service.jobs), 2)
        self.assertCountEqual([account for _, account, _ in self.sent], ["shop", "other", "branch"])
        for name in ("shop", "other", "branch"):
            self.assertEqual(sum("Store " + name in prompt for prompt in prompts), 1)

    async def test_distinct_account_chat_lists_for_persona_and_reply_policy(self):
        write_json(self.root / "accounts.json", {key: {} for key in ("shop", "other", "branch")})
        self.start()
        selected = {"shop": [self.lid, self.group], "branch": [self.b]}
        await self.call("set_persona", account_chats=selected, instructions="Answer in Javanese")
        self.assertEqual(set(self.service.accounts["shop"]["personas"]), {self.a, self.lid, self.group})
        self.assertEqual(set(self.service.accounts["branch"]["personas"]), {self.b})
        self.assertEqual(self.service.accounts["other"], {})
        scoped = await self.service.owner("read", "get_persona", {"account_chats": selected})
        self.assertEqual(set(scoped["shop"]), {self.lid, self.group})
        self.assertEqual(set(scoped["branch"]), {self.b})
        await self.call("set_dm_reply", account_chats={"shop": [self.lid], "branch": [self.b]}, enabled=True)
        self.assertEqual(set(self.service.accounts["shop"]["dm_allowlist"]), {self.a, self.lid})
        self.assertEqual(self.service.accounts["branch"]["dm_allowlist"], [self.b])
        self.assertEqual(self.service.accounts["other"], {})
        await self.call("configure", account_chats=selected, policy={"dm_mode": "allowlist", "group_mode": "allowlist"})
        self.assertCountEqual(self.service.accounts["shop"]["dm_allowlist"], [self.a])
        self.assertEqual(self.service.accounts["shop"]["group_allowlist"], [self.group])
        self.assertEqual(self.service.accounts["branch"]["dm_allowlist"], [self.b])
        self.assertEqual(self.service.accounts["branch"]["group_allowlist"], [])
        self.assertEqual(self.service.accounts["other"], {})
        await self.call("set_persona", accounts=["shop", "branch"], chats=[self.group], instructions="Shared rule")
        for account in ("shop", "branch"):
            self.assertEqual(self.service.accounts[account]["personas"][self.group]["instructions"], "Shared rule")

    async def test_owner_can_rename_legacy_label_and_keep_identity_history_and_default(self):
        identity = {"id": "15550100199@s.whatsapp.net"}
        write_json(self.root / "accounts.json", {"shop": {"_identity": identity}})
        self.start()
        await self.call("set_persona", accounts=["shop"], persona_scope="dm", instructions="Legacy persona")
        await self.call("pause", accounts=["shop"], chat=self.a, until_resumed=True)
        await self.call("rename_account", accounts=["shop"], name="Toko Utama 🛒")
        self.start()
        status = await self.service.status()
        self.assertEqual(status["default_account"], "shop")
        self.assertEqual(status["accounts"]["shop"]["name"], "Toko Utama 🛒")
        self.assertEqual(status["accounts"]["shop"]["identity"], identity)
        self.assertEqual(self.service.targets({"accounts": ["Toko Utama 🛒", "shop"]}), ["shop"])
        persona = await self.service.owner("read", "get_persona", {"accounts": ["Toko Utama 🛒"]})
        self.assertEqual(persona["shop"]["dm"]["instructions"], "Legacy persona")
        self.assertGreater(self.service.bot.paused_until("shop", self.a), time.time())

    async def test_slow_account_cannot_delay_other_sends_and_each_account_keeps_order(self):
        write_json(self.root / "accounts.json", {key: {} for key in ("shop", "other", "branch")})
        self.start()
        waiting, sent_other, sent_branch = (asyncio.Event() for _ in range(3))
        entered = []

        async def transport(op, account, args=None):
            if op == "send_text":
                entered.append((account, args["chat"]))
                if account == "shop":
                    await waiting.wait()
                    raise runtime.BridgeError("WhatsApp account disconnected", "offline")
                if args["chat"] == self.b:
                    (sent_other if account == "other" else sent_branch).set()
            return await self.transport(op, account, args)

        self.service.bridge.call = transport
        payload = {"action": "send_text", "accounts": ["*"], "chats": [self.a, self.b], "text": "Hello"}
        plan = await self.service.owner("send", "prepare", payload)
        task = asyncio.create_task(self.service.owner("send", "execute", {"operation_id": plan["operation_id"]}))
        try:
            await asyncio.wait_for(asyncio.gather(sent_other.wait(), sent_branch.wait()), 1)
            self.assertEqual([chat for account, chat in entered if account == "shop"], [self.a])
        finally:
            waiting.set()
            result = await task
        for account in ("shop", "other", "branch"):
            self.assertEqual([chat for label, chat in entered if label == account], [self.a, self.b])
        self.assertEqual({r["account"] for r in result["results"] if r["state"] == "done"}, {"other", "branch"})

    async def test_worker_streams_three_named_qrs_at_once_and_removes_only_duplicate_session(self):
        write_json(self.root / "accounts.json", {})
        linked, release = {}, asyncio.Event()
        expected = {
            "shop": ("QR-1", "15550100111"),
            "branch": ("QR-2", "15550100122"),
            "archive": ("QR-3", "15550100133"),
            "Toko Utama": ("QR-4", "15550100144"),
            "Toko Lama": ("QR-5", "15550100144"),
        }
        scanned = iter(expected.values())
        directory = self.root.parent / "worker"

        class PairingBridge:
            def __init__(self, root, on_event):
                self.on_event = on_event

            async def start(self):
                self.reader = asyncio.create_task(asyncio.Event().wait())

            async def close(self):
                self.reader.cancel()
                await asyncio.gather(self.reader, return_exceptions=True)

            async def call(self, op, account, args=None):
                if op == "ping":
                    return {}
                if op == "pair":
                    terminal, identifier = next(scanned)
                    self.on_event({"event": "qr", "account": account, "terminal": terminal})
                    await release.wait()
                    linked[account] = identifier
                    return {"identity": {"id": identifier + "@s.whatsapp.net"}, "status": "connected"}
                if op == "logout":
                    return {"unlink_requested": True}
                if op == "disconnect":
                    return {}
                if op == "remove_account":
                    linked.pop(account, None)
                    return {"removed": True}
                raise AssertionError(op)

        async def start_pair(name, tasks):
            qr = asyncio.get_running_loop().create_future()
            task = asyncio.create_task(runtime.request_worker(self.root, "pair", {"account": name}, qr.set_result))
            tasks.append(task)
            event = await asyncio.wait_for(qr, 1)
            self.assertEqual((event["name"], event["terminal"]), (name, expected[name][0]))
            self.assertFalse(task.done())
            return task

        with patch.object(service, "Bridge", PairingBridge), patch.object(service, "socket_dir", return_value=directory), \
                patch.object(runtime, "socket_dir", return_value=directory):
            _, stop = await service.start_worker(self.root, None, lambda: True, reconnect=False)
            tasks = []
            try:
                first = [await start_pair(name, tasks) for name in ("shop", "branch", "archive")]
                release.set()
                paired = await asyncio.gather(*first)
                self.assertEqual({item["name"]: linked[item["account"]] for item in paired},
                                 {name: expected[name][1] for name in ("shop", "branch", "archive")})
                self.assertEqual(set(linked), {"shop", "branch", "archive"})

                release.clear()
                duplicate = [await start_pair(name, tasks) for name in ("Toko Utama", "Toko Lama")]
                release.set()
                results = await asyncio.gather(*duplicate, return_exceptions=True)
                winners = [item for item in results if isinstance(item, dict)]
                self.assertEqual(len(winners), 1)
                self.assertEqual(len([item for item in results if isinstance(item, RuntimeError)]), 1)
                self.assertEqual(set(linked), {"shop", "branch", "archive", winners[0]["account"]})
                removed = await runtime.request_worker(self.root, "unlink", {"account": winners[0]["name"]})
                self.assertTrue(removed["local_removed"])
                self.assertEqual(set(linked), {"shop", "branch", "archive"})
                purged = await runtime.request_worker(self.root, "purge")
                self.assertCountEqual([item["account"] for item in purged], ["shop", "branch", "archive"])
                self.assertEqual(linked, {})
            finally:
                release.set()
                await asyncio.gather(*tasks, return_exceptions=True)
                await stop()

    async def test_cold_cli_worker_stays_up_until_the_other_concurrent_scan_finishes(self):
        await self._cold_scans(False)

    async def test_cancelling_first_cli_keeps_second_scan_alive(self):
        await self._cold_scans(True)

    async def _cold_scans(self, cancel):
        directory = self.root.parent / "worker"
        issued = {"first": asyncio.Event(), "second": asyncio.Event()}
        scanned = {"first": asyncio.Event(), "second": asyncio.Event()}

        class PairingBridge:
            def __init__(self, root, on_event):
                self.on_event = on_event

            async def start(self):
                self.reader = asyncio.create_task(asyncio.Event().wait())

            async def close(self):
                self.reader.cancel()
                await asyncio.gather(self.reader, return_exceptions=True)

            async def call(self, op, account, args=None):
                if op == "ping":
                    return {}
                if op == "pair":
                    self.on_event({"event": "qr", "account": account, "terminal": "Synthetic"})
                    issued[account].set()
                    await scanned[account].wait()
                    phone = "15550100111" if account == "first" else "15550100122"
                    return {"identity": {"id": phone + "@s.whatsapp.net"}, "status": "connected"}
                if op in {"logout", "disconnect", "remove_account"}:
                    return {}
                raise AssertionError(op)

        entry = str(Path(cli.__file__).with_name("__init__.py"))
        ctx = SimpleNamespace(llm=None, plugin_id="hermes-whatsapp-control")
        with patch.object(service, "Bridge", PairingBridge), patch.object(service, "socket_dir", return_value=directory), \
                patch.object(runtime, "socket_dir", return_value=directory), patch.object(cli, "prepare"), \
                patch.object(cli, "active_install", return_value=True), patch("builtins.print"):
            first = asyncio.create_task(cli.pair_in_terminal(ctx, entry, self.root, "pair", "first"))
            await asyncio.wait_for(issued["first"].wait(), 1)
            second = asyncio.create_task(cli.pair_in_terminal(ctx, entry, self.root, "pair", "second"))
            await asyncio.wait_for(issued["second"].wait(), 1)
            if cancel:
                first.cancel()
            else:
                scanned["first"].set()
            try:
                done, _ = await asyncio.wait([second], timeout=0.05)
                self.assertEqual(done, set())
                self.assertTrue((directory / "rpc").exists())
            finally:
                scanned["second"].set()
                results = await asyncio.wait_for(asyncio.gather(first, second, return_exceptions=True),2)
        if cancel:
            self.assertIsInstance(results[0],asyncio.CancelledError)
            self.assertEqual(results[1]["account"],"second")
            return
        self.assertEqual([result.get("account") if isinstance(result, dict) else str(result) for result in results],
                         ["first", "second"])

    async def test_scoped_known_lid_follows_phone_on_its_own_account(self):
        await self.call("configure",account_chats={"shop":[self.lid],"other":[self.b]},policy={"dm_mode":"allowlist"})
        await self.receive("dm","Halo",self.a)
        await self.receive("other","Halo",self.a,account="other")
        self.assertEqual([a for _,a,_ in self.sent],["shop"])

    async def test_read_rejects_duplicate_display_alias_scope_like_writes(self):
        await self.call("rename_account",accounts=["shop"],name="Toko Utama")
        with self.assertRaisesRegex(ValueError,"once"):
            await self.service.owner("read","get_persona",{"account_chats":{"shop":[self.a],"Toko Utama":[self.b]}})

    async def test_rename_collision_does_not_block_later_reuse(self):
        await self.call("rename_account",accounts=["other"],name="Central")
        with self.assertRaises(ValueError):
            await self.service.owner("failed","prepare",{"action":"rename_account","name":"Central","accounts":["shop"]})
        await self.call("rename_account",accounts=["other"],name="Elsewhere")
        await self.call("rename_account",accounts=["shop"],name="Central")
        self.assertEqual(self.service.targets({"accounts":["Central"]}),["shop"])

    async def test_purge_cleans_pending_device_before_disconnect(self):
        from unittest.mock import AsyncMock, MagicMock
        import json
        ready=asyncio.Event()
        calls=[]
        async def bridge(op,account,args=None):
            if account=="pending":
                calls.append(op)
                if op=="pair":
                    ready.set()
                    await asyncio.Event().wait()
            return {"unlink_requested":True}
        self.service.bridge.call=bridge
        writer=MagicMock()
        writer.drain=AsyncMock()
        scan=asyncio.create_task(self.service.pair("pending",writer))
        await ready.wait()
        reader=asyncio.StreamReader()
        reader.feed_data(b'{"action":"purge","args":{}}\n')
        try:
            await asyncio.wait_for(self.service.request(reader,writer),.5)
        finally:
            scan.cancel()
            await asyncio.gather(scan,return_exceptions=True)
        self.assertLess(calls.index("logout"),calls.index("disconnect"))
        results=json.loads(writer.write.call_args.args[0])["result"]
        self.assertTrue(any(x["account"]=="pending" and not x["remote_unlinked"] for x in results))

    async def test_scoped_permission_does_not_follow_reassigned_lid(self):
        await self.call("configure", account_chats={"shop": [self.lid]}, policy={"dm_mode": "allowlist"})
        await self.receive("a", "Halo", self.lid)
        self.assertEqual(len(self.sent), 1)
        await self.receive("b", "Halo", self.lid, sender_alt=self.b)
        self.assertEqual(len(self.sent), 1)

    async def test_disconnected_cli_during_purge_still_removes_pending_account(self):
        import json
        from unittest.mock import AsyncMock, MagicMock
        ready, logout, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        calls = []
        async def bridge(op, account, args=None):
            if account == "pending":
                calls.append(op)
                if op == "pair":
                    ready.set()
                    await asyncio.Event().wait()
                if op == "logout":
                    logout.set()
                    await release.wait()
            return {"remote_unlink_confirmed": True}
        self.service.bridge.call = bridge
        def request(action, args):
            reader, writer = asyncio.StreamReader(), MagicMock()
            writer.drain = AsyncMock()
            reader.feed_data((json.dumps({"action": action, "args": args})+"\n").encode())
            return reader, writer, asyncio.create_task(self.service.request(reader, writer))
        reader, _, scan = request("pair", {"account": "pending"})
        await asyncio.wait_for(ready.wait(), 1)
        _, writer, purge = request("purge", {})
        await asyncio.wait_for(logout.wait(), 1)
        reader.feed_eof()
        await asyncio.sleep(.01)
        release.set()
        await asyncio.wait_for(purge, 1)
        await asyncio.gather(scan, return_exceptions=True)
        self.assertEqual(calls[-3:], ["logout", "disconnect", "remove_account"])
        results = json.loads(writer.write.call_args.args[0])["result"]
        self.assertTrue(any(x["account"]=="pending" and x["remote_unlinked"] for x in results))
