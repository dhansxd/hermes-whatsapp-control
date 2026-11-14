"""Lifecycle and account operations for the profile running the plugin."""

import asyncio
import contextlib
import fcntl
import hashlib
import json
import mimetypes
import os
import signal
import sqlite3
import sys
from pathlib import Path

from .chatbot import Chatbot
from .runtime import Bridge, BridgeError, MAX_FRAME, encode_frame, socket_dir
from .settings import JID, account_id, phone_number, policy_patch, private_dir, read_json, write_json


SEND = {"send_text", "send_media"}
MUTATIONS = SEND | {"post_status", "group_create", "group_members", "group_settings"}
READS = {"group_metadata", "group_list", "contacts"}


def whatsapp_id(raw, *, groups=True):
    if number := phone_number(raw):
        return number + "@s.whatsapp.net"
    if not isinstance(raw, str) or not JID.fullmatch(raw) or (not groups and raw.endswith("@g.us")):
        raise ValueError("Use a WhatsApp chat ID or an international phone number.")
    return raw


def results_list(status, key):
    if isinstance(status, list):
        return status
    return status.get(key, []) if isinstance(status, dict) else []


class Service:
    def __init__(self, root, llm, is_active):
        self.root = root
        self.active = is_active
        self.stop = asyncio.Event()
        self.ready = {}
        self.qr_writer = {}
        self.jobs = set()
        self.clients = set()
        self.account_changes = asyncio.Lock()
        self.removing = set()
        self.bridge = Bridge(root, self.on_event)
        self.accounts = read_json(root / "accounts.json")
        self.db = sqlite3.connect(root / "operations.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS operations(key TEXT PRIMARY KEY, account TEXT, state TEXT, value TEXT)")
        self.db.commit()
        self.bot = Chatbot(root / "chatbot.sqlite", llm, self.bot_transport, self.bot_settings,
                           self.is_active, managed_identities=self.identities, media_root=root / "bridge" / "media")

    def is_active(self):
        return not self.stop.is_set() and self.active()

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
        if op not in SEND | {"download_media", "discard_media"}:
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
        return {"running": self.is_active(), "accounts": accounts}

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

    async def unlink(self, account):
        account_id(account)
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
        with self.db:
            self.db.execute("DELETE FROM operations WHERE account=?", (account,))
        self.save_accounts()
        return {"account": account, "local_removed": True,
                "unlink_requested": bool(logout.get("unlink_requested")),
                "remote_unlinked": bool(logout.get("remote_unlink_confirmed"))}

    def targets(self, args):
        accounts = args.get("accounts")
        if not accounts and len(self.accounts) == 1:
            return list(self.accounts)
        if not isinstance(accounts, list) or not accounts:
            raise ValueError("Select the account by label.")
        if accounts == ["*"]:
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

    async def mutation(self, action, account, payload, args):
        self.check_active()
        key_hint = args.get("idempotency_key")
        if not isinstance(key_hint, str) or not key_hint.strip() or len(key_hint) > 120:
            raise ValueError("Supply an idempotency_key for this owner request.")
        stable = json.dumps([action, account, key_hint, payload.get("chat")], sort_keys=True)
        key = hashlib.sha256(stable.encode()).hexdigest()
        signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        prior = self.db.execute("SELECT state,value FROM operations WHERE key=?", (key,)).fetchone()
        if prior:
            recorded = json.loads(prior[1])
            if recorded["signature"] != signature:
                raise ValueError("This operation key is already associated with different arguments.")
            return recorded.get("result") if prior[0] == "done" else {"status": "unconfirmed", "retry_safe": False}
        if self.ready.get(account, {}).get("status") != "connected" or account in self.removing:
            return {"error": "WhatsApp account is offline or being removed.", "retry_safe": True}
        with self.db:
            self.db.execute("INSERT INTO operations VALUES (?,?,?,?)",
                            (key, account, "pending", json.dumps({"signature": signature})))
        self.check_active()
        try:
            result = await self.bridge.call(action, account, payload)
        except BridgeError as error:
            if error.code in {"offline", "unpaired"} and action != "group_settings":
                with self.db:
                    self.db.execute("DELETE FROM operations WHERE key=?", (key,))
                return {"error": str(error), "retry_safe": True}
            return {"status": "unconfirmed", "retry_safe": False}
        except (RuntimeError, OSError):
            return {"status": "unconfirmed", "retry_safe": False}
        with self.db:
            self.db.execute("UPDATE operations SET state=?,value=? WHERE key=?",
                            ("done", json.dumps({"signature": signature, "result": result}), key))
        return result

    async def owner(self, turn, action, args):
        self.check_active()
        if not isinstance(turn, str) or not turn:
            raise ValueError("Verified owner request is required.")
        if action == "status":
            return await self.status()
        if action not in MUTATIONS | READS | {"configure", "pause", "resume"}:
            raise ValueError("Unknown WhatsApp operation.")
        if action == "configure":
            return self.configure(self.targets(args), args.get("policy"), local=False)
        output = {}
        for account in self.targets(args):
            try:
                output[account] = await self.account_action(account, action, args)
            except (ValueError, RuntimeError, OSError) as error:
                output[account] = {"error": str(error)}
        return output

    def configure(self, accounts, patch, *, local):
        self.check_active()
        normalized = policy_patch(patch, local=local)
        for account in accounts:
            self.accounts[account] = {**self.accounts[account], **normalized}
            if "history_limit" in normalized:
                self.bot.trim_history(account, normalized["history_limit"])
        self.save_accounts()
        return {"accounts": accounts, "updated": sorted(normalized)}

    async def account_action(self, account, action, args):
        self.check_active()
        if account in self.removing:
            raise RuntimeError("The account is being removed.")
        if action in {"pause", "resume"}:
            chat = whatsapp_id(args.get("chat"))
            if action == "resume":
                self.bot.resume(account, chat)
                return {"paused": False}
            seconds = args.get("seconds")
            if type(seconds) is not int or seconds < 1:
                raise ValueError("Specify a positive pause duration in seconds.")
            self.bot.pause(account, chat, seconds)
            return {"paused_until": self.bot.paused_until(account, chat)}
        if action in READS:
            payload = {"chat": whatsapp_id(args.get("chat"))} if action == "group_metadata" else {}
            return await self.bridge.call(action, account, payload)
        payload = {key: args[key] for key in ("type", "text", "path", "caption", "subject", "description", "announce", "restrict")
                   if key in args}
        if action == "send_text" and (not isinstance(payload.get("text"), str) or not payload["text"].strip()):
            raise ValueError("Supply message text.")
        if action == "send_media" and not payload.get("path"):
            raise ValueError("Select a file to send.")
        if action == "send_media":
            mime = mimetypes.guess_type(payload["path"])[0] or "application/octet-stream"
            payload.setdefault("type", mime.split("/")[0] if mime.startswith(("image/", "video/", "audio/")) else "document")
            if payload["type"] not in {"image", "video", "audio", "voice", "document"}:
                raise ValueError("Select a supported attachment type.")
            if payload["type"] != "audio" or mime.startswith("audio/"):
                payload["mime"] = mime
        if action in SEND:
            chats = args.get("chats") or ([args["chat"]] if args.get("chat") else None)
            destinations = await self.destinations(account, chats)
            results = {}
            for chat in destinations:
                results[chat] = await self.mutation(action, account, {**payload, "chat": chat}, args)
            return results
        if action == "post_status":
            if payload.get("type") not in {"text", "image", "video"}:
                raise ValueError("Select text, image, or video for Status.")
            if payload["type"] == "text" and (not isinstance(payload.get("text"), str) or not payload["text"].strip()):
                raise ValueError("Supply Status text.")
            if payload["type"] != "text" and not payload.get("path"):
                raise ValueError("Select a file to publish.")
            payload["audience"] = await self.destinations(account, args.get("audience"), groups=False)
        if action in {"group_members", "group_settings"}:
            payload["chat"] = whatsapp_id(args.get("chat"))
            if not payload["chat"].endswith("@g.us"):
                raise ValueError("Select a group chat.")
        if action in {"group_members", "group_create"}:
            participants = args.get("participants", [])
            if not isinstance(participants, list) or (action == "group_members" and not participants):
                raise ValueError("Select group participants using their WhatsApp IDs.")
            payload["participants"] = [whatsapp_id(item, groups=False) for item in participants]
        if action == "group_members":
            payload["action"] = args.get("member_action")
        return await self.mutation(action, account, payload, args)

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
                if action == "pair":
                    async with self.account_changes:
                        result = await self.pair(account_id(args["account"]), writer)
                elif action == "unlink":
                    async with self.account_changes:
                        account = account_id(args["account"])
                        if account not in self.accounts:
                            raise ValueError("Account label is not paired.")
                        result = await self.unlink(account)
                elif action == "purge":
                    async with self.account_changes:
                        result = [await self.unlink(account) for account in list(self.accounts)]
                        finished = True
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
        while self.is_active():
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
            self.db.close()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.remove_signal_handler(sig)


def run_service(root, llm, active):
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
        asyncio.run(Service(root, llm, active).run())
