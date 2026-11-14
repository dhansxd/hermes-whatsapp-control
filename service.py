"""Lifecycle and account operations for the profile running the plugin."""

import asyncio
import contextlib
import fcntl
import hashlib
import json
import mimetypes
import os
import signal
import sys
from pathlib import Path

from .chatbot import Chatbot
from .operations import OperationLedger
from .runtime import Bridge, MAX_FRAME, encode_frame, socket_dir
from .settings import JID, account_id, phone_number, policy_patch, private_dir, read_json, write_json


SEND = {"send_text", "send_media", "forward_message"}
MUTATIONS = SEND | {"post_status", "group_create", "group_members", "group_settings"}
READS = {"group_metadata", "group_list", "contacts", "recent_messages", "pauses", "policy"}
SETTINGS = {"configure", "set_default", "pause", "extend_pause", "resume"}


def whatsapp_id(raw, *, groups=True):
    if number := phone_number(raw):
        return number + "@s.whatsapp.net"
    if not isinstance(raw, str) or not JID.fullmatch(raw) or (not groups and raw.endswith("@g.us")):
        raise ValueError("Use a WhatsApp chat ID or an international phone number.")
    return raw


def file_digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def target_selection(action, args):
    if action == "post_status":
        return args.get("audience")
    if action in SEND:
        if "chats" in args:
            return args["chats"]
        if args.get("chat"):
            if args["chat"] == "*":
                raise ValueError("Select all synced contacts explicitly with chats=['*'].")
            return [args["chat"]]
    return None


def job_target(action, payload):
    chat = payload.get("chat")
    if action == "group_members":
        return f"{chat}/{payload['participants'][0]}"
    if action == "group_settings":
        field = next(key for key in payload if key != "chat")
        return f"{chat}/{field}"
    return chat


def results_list(status, key):
    if isinstance(status, list):
        return status
    return status.get(key, []) if isinstance(status, dict) else []


class Service:
    def __init__(self, root, llm, is_active, *, tts_dispatch=None):
        self.root = root
        self.active = is_active
        self.stop = asyncio.Event()
        self.purging = False
        self.ready = {}
        self.qr_writer = {}
        self.jobs = set()
        self.active_plans = {}
        self.clients = set()
        self.account_changes = asyncio.Lock()
        self.removing = set()
        self.bridge = Bridge(root, self.on_event)
        self.accounts = read_json(root / "accounts.json")
        self.ledger = OperationLedger(root / "operations.sqlite")
        self.db = self.ledger.db
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, turn TEXT, plan TEXT, authorized INTEGER DEFAULT 0)")
        self.bot = Chatbot(root / "chatbot.sqlite", llm, self.bot_transport, self.bot_settings,
                           self.is_active, managed_identities=self.identities, media_root=root / "bridge" / "media",
                           tts_dispatch=tts_dispatch)

    def is_active(self):
        return not self.stop.is_set() and not self.purging and self.active()

    def check_active(self):
        if not self.is_active():
            raise RuntimeError("WhatsApp Control is disabled or shutting down.")

    def identities(self, account):
        identity = self.ready.get(account, {}).get("identity") or self.accounts.get(account, {}).get("_identity", {})
        return [identity[key] for key in ("id", "lid", "phone") if identity.get(key)]

    def bot_settings(self, account):
        if account in self.removing:
            return {}
        setup = read_json(self.root / "setup.json")
        settings = self.accounts.get(account, {})
        exclude = list(settings.get("exclude_chats", []))
        exclude += [number for number in (setup.get("owner"), setup.get("command_account")) if number]
        if setup.get("owner_chat"):
            exclude.append(setup["owner_chat"])
        return {**settings, "exclude_chats": exclude}

    async def bot_transport(self, op, account, args):
        self.check_active()
        if account not in self.accounts or account in self.removing:
            raise RuntimeError("This WhatsApp account is unavailable.")
        if op not in {"send_text", "send_media", "download_media", "discard_media"}:
            raise ValueError("Unsupported chatbot operation.")
        return await self.bridge.call(op, account, args)

    def on_event(self, event):
        account = event.get("account")
        if event.get("event") == "connection":
            self.ready[account] = event
        elif event.get("event") == "qr" and account in self.qr_writer:
            writer = self.qr_writer[account]
            if not writer.is_closing() and event.get("terminal"):
                writer.write(encode_frame({"event": "qr", "terminal": event["terminal"]}))
        elif event.get("event") == "message" and self.is_active() and account in self.accounts:
            task = asyncio.create_task(self.bot.handle_event(event))
            self.jobs.add(task)
            task.add_done_callback(self.job_done)

    def job_done(self, task):
        self.jobs.discard(task)
        if not task.cancelled() and task.exception() is not None:
            print("WhatsApp Control: chatbot processing failed.", file=sys.stderr)

    def save_accounts(self):
        write_json(self.root / "accounts.json", self.accounts)

    async def status(self):
        accounts = {}
        for account, settings in self.accounts.items():
            current = self.ready.get(account, {})
            accounts[account] = {"status": current.get("status", "offline"),
                                 "identity": current.get("identity") or settings.get("_identity")}
        return {"running": self.is_active(), "accounts": accounts,
                "default_account": self.default_account()}

    def default_account(self):
        selected = read_json(self.root / "setup.json").get("default_account")
        return selected if selected in self.accounts else None

    async def connect(self, account):
        try:
            result = await self.bridge.call("connect", account)
            if account in self.accounts and result.get("identity"):
                self.accounts[account]["_identity"] = result["identity"]
                self.save_accounts()
        except (RuntimeError, OSError):
            self.ready.setdefault(account, {"status": "offline"})

    async def pair(self, account, writer):
        self.check_active()
        if account in self.accounts or account in self.qr_writer:
            raise ValueError("This account label is already in use.")
        self.qr_writer[account] = writer
        try:
            result = await self.bridge.call("pair", account)
            self.check_active()
            identity = result.get("identity") or {}
            known = {value for key, value in identity.items() if key in {"id", "phone", "lid"} and value}
            if not known or any(known.intersection(self.identities(other)) for other in self.accounts):
                await self.unlink(account)
                raise ValueError("This WhatsApp identity is already paired or could not be identified.")
            self.accounts[account] = {"_identity": identity}
            self.ready[account] = result
            self.save_accounts()
            return {"account": account, **result}
        except (RuntimeError, OSError):
            if account not in self.accounts:
                with contextlib.suppress(RuntimeError, OSError):
                    await self.bridge.call("disconnect", account)
                    await self.bridge.call("remove_account", account)
                self.ready.pop(account, None)
            raise
        finally:
            self.qr_writer.pop(account, None)

    async def repair(self, account, writer):
        self.check_active()
        if account not in self.accounts:
            raise ValueError("Account label is not paired.")
        if self.ready.get(account, {}).get("status") == "connected":
            raise ValueError("This account already has a working connection.")
        if any(account in accounts for accounts in self.active_plans.values()):
            raise ValueError("Wait for this account's active WhatsApp operations before repairing it.")
        identity = self.accounts[account].get("_identity")
        self.qr_writer[account] = writer
        self.removing.add(account)
        try:
            result = await self.bridge.call("repair", account, {"identity": identity})
            self.accounts[account]["_identity"] = result["identity"]
            self.ready[account] = result
            self.save_accounts()
            return {"account": account, **result}
        finally:
            self.qr_writer.pop(account, None)
            self.removing.discard(account)

    async def unlink(self, account):
        account_id(account)
        if any(account in accounts for accounts in self.active_plans.values()):
            raise ValueError("Wait for this account's active WhatsApp operations before unlinking it.")
        self.removing.add(account)
        try:
            return await self.remove_account(account)
        finally:
            self.removing.discard(account)

    async def remove_account(self, account):
        try:
            logout = await self.bridge.call("logout", account)
        except (RuntimeError, OSError):
            logout = {}
        await self.bridge.call("disconnect", account)
        await self.bridge.call("remove_account", account)
        self.accounts.pop(account, None)
        self.ready.pop(account, None)
        self.bot.forget_account(account)
        self.ledger.forget_account(account)
        with self.db:
            self.db.execute("DELETE FROM plans WHERE EXISTS (SELECT 1 FROM json_each(plans.plan, '$.accounts') WHERE key=?)",
                            (account,))
        setup = read_json(self.root / "setup.json")
        if setup.get("default_account") == account:
            setup.pop("default_account")
            write_json(self.root / "setup.json", setup)
        self.save_accounts()
        return {"account": account, "local_removed": True,
                "unlink_requested": bool(logout.get("unlink_requested")),
                "remote_unlinked": bool(logout.get("remote_unlink_confirmed"))}

    def targets(self, args):
        accounts = args.get("accounts")
        if accounts is None:
            if default := self.default_account():
                return [default]
            if len(self.accounts) == 1:
                return list(self.accounts)
        if not isinstance(accounts, list) or not accounts:
            raise ValueError("Select the account by label.")
        if accounts == ["*"]:
            if not self.accounts:
                raise ValueError("No WhatsApp accounts are paired.")
            return list(self.accounts)
        names = list(dict.fromkeys(account_id(account) for account in accounts))
        if unknown := [name for name in names if name not in self.accounts]:
            raise ValueError("Unknown account: " + ", ".join(unknown))
        return names

    async def contacts(self, account):
        response = await self.bridge.call("contacts", account)
        normalized = []
        for contact in results_list(response, "contacts"):
            raw = contact if isinstance(contact, str) else contact.get("phone") or contact.get("id")
            try:
                normalized.append(whatsapp_id(raw, groups=False))
            except ValueError:
                pass
        return list(dict.fromkeys(normalized))

    async def destinations(self, account, values, *, groups=True):
        if not isinstance(values, list) or not values:
            raise ValueError("Select at least one destination.")
        if values == ["*"]:
            values = await self.contacts(account)
        if not values:
            raise ValueError("No synced contacts are available for this account.")
        return list(dict.fromkeys(whatsapp_id(value, groups=groups) for value in values))

    async def owner(self, turn, action, args):
        self.check_active()
        if not isinstance(turn, str) or not turn:
            raise ValueError("Verified owner request is required.")
        if action == "status":
            return await self.status()
        if action == "operation_status":
            return await self.operation_status(args.get("operation_id"))
        if action == "prepare":
            return await self.prepare_operation(turn, args)
        if action == "execute":
            return await self.execute_operation(turn, args["operation_id"], retry=args.get("retry") is True)
        if action in READS:
            output = {}
            for account in self.targets(args):
                try:
                    output[account] = await self.account_read(account, action, args)
                except (RuntimeError, ValueError, OSError) as error:
                    output[account] = {"error": str(error)}
            return output
        raise ValueError("Unknown WhatsApp operation.")

    def configure(self, accounts, patch, *, local):
        self.check_active()
        normalized = policy_patch(patch, local=local)
        for account in accounts:
            self.accounts[account] = {**self.accounts[account], **normalized}
            if "history_limit" in normalized:
                self.bot.trim_history(account, normalized["history_limit"])
        self.save_accounts()
        return {"accounts": accounts, "updated": sorted(normalized)}

    async def account_read(self, account, action, args):
        if action == "pauses":
            if args.get("chat"):
                return {"paused_until": self.bot.paused_until(account, whatsapp_id(args["chat"])) or None}
            return self.bot.active_pauses(account)
        if action == "policy":
            return {key: value for key, value in self.accounts[account].items()
                    if not key.startswith("_") and key not in {"stt_command", "tts_command"}}
        payload = {"chat": whatsapp_id(args.get("chat"))} if action in {"group_metadata", "recent_messages"} else {}
        if action == "recent_messages" and args.get("limit") is not None:
            payload["limit"] = args["limit"]
        return await self.bridge.call(action, account, payload)

    async def plan_account(self, account, action, args, targets):
        if account in self.removing:
            raise ValueError("The account is being removed or repaired.")
        if action == "configure":
            return [{"policy": policy_patch(args.get("policy"))}]
        if action == "set_default":
            return [{}]
        if action in {"pause", "extend_pause", "resume"}:
            chat = whatsapp_id(args.get("chat"))
            seconds = args.get("seconds")
            if action != "resume" and (type(seconds) is not int or seconds < 1):
                raise ValueError("Specify a positive pause duration in seconds.")
            return [{"chat": chat, "seconds": seconds}]
        payload = {key: args[key] for key in ("type", "text", "path", "caption", "subject", "description", "announce", "restrict")
                   if key in args}
        if action == "send_text":
            if not isinstance(payload.get("text"), str) or not payload["text"].strip():
                raise ValueError("Supply message text.")
            payload = {"text": payload["text"]}
        if action == "send_media":
            if not payload.get("path"):
                raise ValueError("Select a file to send.")
            mime = mimetypes.guess_type(payload["path"])[0] or "application/octet-stream"
            payload.setdefault("type", mime.split("/")[0] if mime.startswith(("image/", "video/", "audio/")) else "document")
            if payload["type"] not in {"image", "video", "audio", "voice", "document"}:
                raise ValueError("Select a supported attachment type.")
            if payload["type"] != "audio" or mime.startswith("audio/"):
                payload["mime"] = mime
        if action == "forward_message":
            if not isinstance(args.get("source_id"), str) or not args["source_id"]:
                raise ValueError("Select the recent WhatsApp message to forward.")
            payload = {"source_chat": whatsapp_id(args.get("source_chat")), "source_id": args["source_id"]}
        if action in SEND:
            return [{**payload, "chat": chat} for chat in await self.destinations(account, targets)]
        if action == "post_status":
            if payload.get("type") not in {"text", "image", "video", "voice"}:
                raise ValueError("Select text, image, video, or voice for Status.")
            if payload["type"] == "text" and (not isinstance(payload.get("text"), str) or not payload["text"].strip()):
                raise ValueError("Supply Status text.")
            if payload["type"] != "text" and not payload.get("path"):
                raise ValueError("Select a file to publish.")
            payload["audience"] = await self.destinations(account, targets, groups=False)
        if action in {"group_members", "group_settings"}:
            payload["chat"] = whatsapp_id(args.get("chat"))
            if not payload["chat"].endswith("@g.us"):
                raise ValueError("Select a group chat.")
        if action in {"group_members", "group_create"}:
            participants = args.get("participants", [])
            if not isinstance(participants, list) or (action == "group_members" and not participants):
                raise ValueError("Select group participants using their WhatsApp IDs.")
            payload["participants"] = list(dict.fromkeys(whatsapp_id(item, groups=False) for item in participants))
        if action == "group_members":
            if args.get("member_action") not in {"add", "remove", "promote", "demote"}:
                raise ValueError("Select a supported group member action.")
            return [{"chat": payload["chat"], "participants": [participant], "action": args["member_action"]}
                    for participant in payload["participants"]]
        if action == "group_settings":
            fields = {key: payload[key] for key in ("subject", "description", "announce", "restrict") if key in payload}
            if not fields:
                raise ValueError("Select at least one group setting.")
            return [{"chat": payload["chat"], key: value} for key, value in fields.items()]
        return [payload]

    async def prepare_operation(self, turn, args):
        action = args.get("action")
        if action not in SETTINGS | MUTATIONS:
            raise ValueError("Unknown WhatsApp action.")
        # Resolving the wildcard again during a retry could add new recipients.
        proposal = {key: value for key, value in args.items() if key != "idempotency_key"}
        operation_id = hashlib.sha256(json.dumps([turn, proposal], sort_keys=True).encode()).hexdigest()[:24]
        row = self.db.execute("SELECT plan FROM plans WHERE id=?", (operation_id,)).fetchone()
        if row:
            return self.preview(operation_id, json.loads(row[0]))
        accounts = self.targets(args)
        if action == "set_default" and (len(accounts) != 1 or args.get("accounts") == ["*"] or not args.get("accounts")):
            raise ValueError("Select exactly one account label to use by default.")
        targets = target_selection(action, args)
        operations = {account: await self.plan_account(account, action, args, targets) for account in accounts}
        path = args.get("path")
        if path and action in {"send_media", "post_status"}:
            digest = await asyncio.to_thread(file_digest, path)
            for jobs in operations.values():
                for payload in jobs:
                    if payload.get("path"):
                        payload["expected_sha256"] = digest
        all_contacts = targets == ["*"]
        names = await self.target_names(operations, action, all_contacts)
        plan = {"action": action, "accounts": operations,
                "uses_default": args.get("accounts") is None,
                "all_accounts": args.get("accounts") == ["*"],
                "all_contacts": all_contacts,
                "lookup": names}
        self.check_active()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO plans(id,turn,plan) VALUES (?,?,?)",
                            (operation_id, turn, json.dumps(plan, ensure_ascii=False)))
        return self.preview(operation_id, self.get_plan(operation_id)[2])

    async def target_names(self, operations, action, all_contacts):
        lookup = {}
        for account, jobs in operations.items():
            names = {}
            targets = {job[field] for job in jobs for field in ("chat", "source_chat") if job.get(field)}
            targets.update(jid for job in jobs for field in ("participants", "audience") for jid in job.get(field, []))
            if action == "configure":
                targets.update(whatsapp_id(jid) for field in ("dm_allowlist", "group_allowlist", "exclude_chats")
                               for jid in jobs[0]["policy"].get(field, []))
            if (not all_contacts or action == "forward_message") and any(not target.endswith("@g.us") for target in targets):
                with contextlib.suppress(RuntimeError, OSError):
                    contacts = await self.bridge.call("contacts", account)
                    for contact in results_list(contacts, "contacts"):
                        for identifier in (contact.get("id"), contact.get("phone"), contact.get("lid")):
                            if identifier in targets and contact.get("name"):
                                names[identifier] = contact["name"]
            if any(target.endswith("@g.us") for target in targets):
                with contextlib.suppress(RuntimeError, OSError):
                    groups = await self.bridge.call("group_list", account)
                    names.update({group["id"]: group["subject"] for group in groups
                                  if group.get("id") in targets and group.get("subject")})
            details = {"targets": names}
            if action == "forward_message":
                source = jobs[0]
                cached = await self.bridge.call("recent_messages", account, {"chat": source["source_chat"],
                                                                                "message_id": source["source_id"]})
                details["source"] = next((message for message in cached if message.get("id") == source["source_id"]), None)
                if details["source"] is None:
                    raise ValueError("The selected source message is unavailable in this account's recent messages.")
            lookup[account] = details
        return lookup

    def get_plan(self, operation_id):
        if not isinstance(operation_id, str) or not operation_id:
            raise ValueError("Select the WhatsApp operation ID.")
        row = self.db.execute("SELECT turn,authorized,plan FROM plans WHERE id=?", (operation_id,)).fetchone()
        if not row:
            raise ValueError("WhatsApp operation ID was not found.")
        return row[0], bool(row[1]), json.loads(row[2])

    def preview(self, operation_id, plan):
        action = plan["action"]
        counts = {account: len(jobs[0]["audience"]) if action == "post_status" else len(jobs)
                  for account, jobs in plan["accounts"].items()}
        accounts = {account: [{key: value for key, value in job.items() if key != "expected_sha256"} for job in jobs]
                    for account, jobs in plan["accounts"].items()}
        if plan["all_contacts"] and action in SEND:
            accounts = {account: [{field: data for field, data in jobs[0].items() if field != "chat"}]
                        for account, jobs in accounts.items()}
        elif plan["all_contacts"] and action == "post_status":
            accounts = {account: [{field: data for field, data in jobs[0].items() if field != "audience"}]
                        for account, jobs in accounts.items()}
        return {"operation_id": operation_id, "action": action, "accounts": accounts, "counts": counts,
                "all_contacts": plan["all_contacts"], "all_accounts": plan["all_accounts"],
                "uses_default": plan["uses_default"],
                "lookup": plan.get("lookup", {})}

    async def operation_status(self, operation_id):
        _, authorized, plan = self.get_plan(operation_id)
        return {"operation": self.preview(operation_id, plan), "authorized": authorized,
                "running": operation_id in self.active_plans,
                "results": await self.ledger.reconcile(operation_id, self.bridge.call)}

    async def execute_operation(self, turn, operation_id, *, retry):
        self.check_active()
        prepared_turn, authorized, plan = self.get_plan(operation_id)
        if (not retry and turn != prepared_turn) or (retry and not authorized):
            raise ValueError("This operation must be authorized in its owner turn.")
        if operation_id in self.active_plans or (authorized and not retry):
            return await self.operation_status(operation_id)
        action = plan["action"]
        if not plan["accounts"].keys() <= self.accounts.keys():
            raise ValueError("An account from this operation was unlinked.")
        self.active_plans[operation_id] = set(plan["accounts"])
        try:
            if retry:
                await self.ledger.reconcile(operation_id, self.bridge.call)
            for account in plan["accounts"]:
                if account in self.removing:
                    raise ValueError("An account from this operation is being repaired or removed.")
            self.check_active()
            with self.db:
                self.db.execute("UPDATE plans SET authorized=1 WHERE id=?", (operation_id,))
            task = asyncio.create_task(self.run_plan(operation_id, action, plan["accounts"]))
        except BaseException:
            self.active_plans.pop(operation_id, None)
            raise
        self.jobs.add(task)
        task.add_done_callback(self.job_done)
        try:
            return await asyncio.wait_for(asyncio.shield(task), 55)
        except TimeoutError:
            return await self.operation_status(operation_id)

    async def run_plan(self, operation_id, action, accounts):
        try:
            for account, jobs in accounts.items():
                for payload in jobs:
                    self.check_active()
                    target = job_target(action, payload)
                    call = self.apply_setting if action in SETTINGS else self.bridge.call
                    available = account not in self.removing and (action in SETTINGS or
                                 self.ready.get(account, {}).get("status") == "connected")
                    await self.ledger.run(action, account, payload, operation_id, call,
                                          available=available, target=target)
            return {"operation_id": operation_id, "running": False, "results": self.ledger.status(operation_id)}
        finally:
            self.active_plans.pop(operation_id, None)

    async def apply_setting(self, action, account, payload):
        self.check_active()
        if action == "configure":
            return self.configure([account], payload["policy"], local=False)
        if action == "set_default":
            setup = read_json(self.root / "setup.json")
            write_json(self.root / "setup.json", {**setup, "default_account": account})
            return {"default_account": account}
        chat, seconds = payload["chat"], payload.get("seconds")
        if action == "resume":
            self.bot.resume(account, chat)
            return {"paused_until": None}
        pause = self.bot.extend_pause if action == "extend_pause" else self.bot.pause
        return {"paused_until": pause(account, chat, seconds)}

    async def request(self, reader, writer):
        task = asyncio.current_task()
        self.clients.add(task)
        finished = False
        try:
            frame = json.loads(await asyncio.wait_for(reader.readline(), 5))
            action, args = frame["action"], frame["args"]
            if action == "status":
                result = await self.status()
            elif action == "stop":
                result = {"stopping": True}
                finished = True
            else:
                self.check_active()
                if action in {"pair", "repair"}:
                    async with self.account_changes:
                        method = self.pair if action == "pair" else self.repair
                        result = await method(account_id(args["account"]), writer)
                elif action == "unlink":
                    async with self.account_changes:
                        account = account_id(args["account"])
                        if account not in self.accounts:
                            raise ValueError("Account label is not paired.")
                        result = await self.unlink(account)
                elif action == "purge":
                    async with self.account_changes:
                        self.purging = True
                        pending_jobs = list(self.jobs)
                        for job in pending_jobs:
                            job.cancel()
                        await asyncio.gather(*pending_jobs, return_exceptions=True)
                        try:
                            result = [await self.unlink(account) for account in list(self.accounts)]
                            finished = True
                        finally:
                            if not finished:
                                self.purging = False
                elif action == "configure":
                    result = self.configure(self.targets(args), args["policy"], local=True)
                elif action == "owner":
                    result = await self.owner(args["turn"], args["action"], args["args"])
                else:
                    raise ValueError("Unknown service operation.")
            writer.write(encode_frame({"ok": True, "result": result}))
        except (KeyError, ValueError, RuntimeError, OSError, TimeoutError) as error:
            writer.write(encode_frame({"ok": False, "error": str(error)[:300]}))
        finally:
            try:
                with contextlib.suppress(OSError):
                    await writer.drain()
            finally:
                writer.close()
                self.clients.discard(task)
                if finished:
                    self.stop.set()

    async def watch(self):
        while not self.stop.is_set() and self.active():
            await asyncio.sleep(0.5)
        self.stop.set()

    async def run(self):
        self.check_active()
        directory = private_dir(socket_dir(self.root))
        socket_path = directory / "rpc"
        # The profile lock is held before unlinking a socket left by a prior process.
        socket_path.unlink(missing_ok=True)
        server = None
        background = []
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.stop.set)
        try:
            await self.bridge.start()
            await self.bridge.call("ping", None)
            server = await asyncio.start_unix_server(self.request, socket_path, limit=MAX_FRAME)
            socket_path.chmod(0o600)
            async def stop_on_transport_exit():
                await asyncio.shield(self.bridge.reader)
                self.stop.set()

            background = [asyncio.create_task(self.watch()), asyncio.create_task(stop_on_transport_exit())]
            background += [asyncio.create_task(self.connect(account)) for account in self.accounts]
            await self.stop.wait()
        finally:
            self.stop.set()
            if server:
                server.close()
                await server.wait_closed()
            tasks = list(self.jobs | self.clients) + background
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.bridge.close()
            socket_path.unlink(missing_ok=True)
            self.bot.close()
            self.ledger.close()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.remove_signal_handler(sig)


def run_service(root, llm, active, *, tts_dispatch=None):
    # This lock also serializes state cleanup against startup.
    lock_dir = private_dir(socket_dir(root))
    with (lock_dir / "lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("The WhatsApp Control service is already running.") from error
        if not (lock_dir / "lock").exists() or not os.path.samestat(os.fstat(lock.fileno()), (lock_dir / "lock").stat()):
            raise RuntimeError("The worker lock changed during cleanup. Run setup or retry serve.")
        if not read_json(root / "setup.json").get("owner"):
            raise RuntimeError("Run hermes whatsapp-control setup first.")
        asyncio.run(Service(root, llm, active, tts_dispatch=tts_dispatch).run())
