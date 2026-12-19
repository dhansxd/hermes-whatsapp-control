"""Lifecycle and account operations for the profile running the plugin."""

import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import mimetypes
import os
import signal
import stat
import sys
import time
from pathlib import Path
from uuid import uuid4
from weakref import WeakValueDictionary

from .chatbot import Chatbot, _identities
from .hermes_routing import NativeWhatsApp
from .customers import Customers, customer_job
from .live_catalog import LiveCatalog
from .checkout import Shop
from .orders import public as order_summary
from .followups import Followups
from .operations import DEFERRED_FOR_CONNECTION, OperationLedger
from .reply_schedule import WALL_CLOCK, get_local_time, make_run_time, make_schedule
from .runtime import Bridge, BridgeError, MAX_FRAME, encode_frame, socket_dir
from .scheduled_media import remove_scheduled_attachment, stage_attachment
from .settings import (
    ACCOUNT, ACCOUNT_CHAT_ACTIONS, CUSTOMER_READ, CUSTOMER_WRITE, REPORT_ACTIONS,
    CHAT_RULES, FLOW_ACTIONS, HANDOFF_ACTIONS, JID, PERSONA_ACTIONS, SCHEDULE_ACTIONS, STYLE_ACTIONS,
    account_id, account_name, control_configured, effective_default_account, flow_patch, handoff_patch,
    pause_duration, phone_number, policy_patch, private_dir, read_json, write_json,
)


SEND = {"send_text", "send_media", "forward_message"}
CORRECTIONS = {"react", "edit_text"}
MUTATIONS = SEND | CORRECTIONS | {"post_status", "group_create", "group_members", "group_settings"}
READS = {"group_metadata", "group_list", "contacts", "recent_messages", "pauses", "policy", "get_persona", "learn_style"}
SETTINGS = ({"configure", "set_default", "rename_account", "pause", "extend_pause", "resume", "set_dm_reply"}
            | SCHEDULE_ACTIONS | set(CHAT_RULES) | CUSTOMER_WRITE)
READS |= CUSTOMER_READ | {"report"}
SETTINGS |= REPORT_ACTIONS
logger = logging.getLogger(__name__)


def whatsapp_id(raw, *, groups=True):
    if number := phone_number(raw):
        return number + "@s.whatsapp.net"
    if not isinstance(raw, str) or not JID.fullmatch(raw) or (not groups and raw.endswith("@g.us")):
        raise ValueError("Use a WhatsApp chat ID or an international phone number.")
    return raw


def pause_status(until):
    return "until_resumed" if until == float("inf") else until or None


def file_digest(path):
    # Recheck at the point of reading, after the gateway has validated the path.
    with open(path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Select a regular attachment file.")
        return hashlib.file_digest(handle, "sha256").hexdigest()


def target_selection(action, args):
    if action == "set_dm_reply":
        values = args.get("chats", [args.get("chat")])
        if not isinstance(values, list) or not values:
            raise ValueError("Select at least one DM.")
        return sorted({whatsapp_id(value, groups=False) for value in values})
    if action == "post_status":
        values = args.get("audience")
    elif action in SEND:
        values = args.get("chats", [args["chat"]] if args.get("chat") else None)
        if "chats" not in args and values == ["*"]:
            raise ValueError("Select all synced contacts explicitly with chats=['*'].")
    else:
        return None
    if not isinstance(values, list) or not values:
        raise ValueError("Select at least one destination.")
    if values == ["*"]:
        return values
    return sorted({whatsapp_id(value, groups=action != "post_status") for value in values})


def named_targets(targets, entries):
    by_name, selected = {}, {}
    for ids, label in entries:
        if not isinstance(label, str) or not label.strip():
            continue
        aliases = {identifier for identifier in ids if isinstance(identifier, str) and identifier}
        if not aliases:
            continue
        name = " ".join(label.casefold().split())
        matches = by_name.setdefault(name, [])
        separate = []
        for candidate in matches:
            if candidate & aliases:
                aliases.update(candidate)
            else:
                separate.append(candidate)
        by_name[name] = [*separate, aliases]
        for identifier in targets & aliases:
            selected.setdefault(identifier, (label, name))
    labels = {identifier: label for identifier, (label, _) in selected.items()}
    ambiguous = {identifier: sorted(min(other) for other in by_name[name] if identifier not in other)[:3]
                 for identifier, (_, name) in selected.items()}
    return labels, {identifier: matches for identifier, matches in ambiguous.items() if matches}


def recipient_aliases(records, *, selected=()):
    candidates = {}
    for contact in records:
        if not isinstance(contact, dict):
            continue
        ids = {contact.get(field) for field in ("id", "phone", "lid")}
        phones = {item for item in ids if isinstance(item, str) and item.endswith("@s.whatsapp.net")
                  and JID.fullmatch(item)}
        lids = {item for item in ids if isinstance(item, str) and item.endswith("@lid") and JID.fullmatch(item)}
        for lid in lids:
            candidates.setdefault(lid, set()).update(phones)
    if any(len(phones) > 1 and (lid in selected or phones.intersection(selected))
           for lid, phones in candidates.items()):
        raise ValueError("This contact has conflicting phone and LID mappings.")
    return {lid: next(iter(phones)) for lid, phones in candidates.items() if len(phones) == 1}


def conflicting_dm_contact(identities):
    return sum(jid.endswith("@s.whatsapp.net") for jid in identities) > 1


def window_aliases(windows, identities):
    contacts = {windows[jid].get("contact", jid) for jid in identities if jid in windows}
    return identities | {jid for jid, window in windows.items() if window.get("contact", jid) in contacts}


def account_chat_selection(action, args):
    if "account_chats" not in args:
        return {}
    raw = args["account_chats"]
    if (action not in ACCOUNT_CHAT_ACTIONS or args.keys() & {"accounts", "chat", "chats",
            "persona_scope", "handoff_scope", "flow_scope", "schedule_scope", "inbox_scope", "sales_scope"}
            or not isinstance(raw, dict) or not raw):
        raise ValueError("Use account_chats by itself for chat targets on a supported action.")
    result = {}
    for name, chats in raw.items():
        if not isinstance(chats, list) or not chats:
            raise ValueError("Select one or more chats for each account.")
        result[name] = sorted({whatsapp_id(chat, groups=action != "set_dm_reply") for chat in chats})
    return result


def scoped_targets(args, field):
    scope = args.get(field)
    chats = args.get("chats", [args["chat"]] if args.get("chat") else None)
    if scope is not None:
        if scope not in ("dm", "group", "all") or chats is not None:
            raise ValueError("Select either specific chats or one overall scope.")
        return ["dm", "group"] if field == "schedule_scope" and scope == "all" else [scope]
    if not isinstance(chats, list) or not chats:
        raise ValueError("Select the chats or a scope.")
    return sorted({whatsapp_id(chat) for chat in chats})


def without_schedule(rules, mode):
    remaining = {key: value for key, value in rules.items() if key != mode}
    if mode == "active":
        remaining.pop("temporary", None)
    return remaining if remaining.keys() & {"active", "pause", "temporary"} else {}


def unique_recipients(recipients, aliases):
    selected = {}
    for jid in recipients:
        selected.setdefault(aliases.get(jid, jid), jid)
    return selected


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
    def __init__(self, root, llm, is_active, *, stop=None, dispatch=None, native_config=None):
        self.root = root
        self.active = is_active
        self.stop = stop if stop is not None else asyncio.Event()
        self.purging = False
        self.ready = {}
        self.qr_writer = {}
        self.pending_unlinks = []
        self.jobs = set()
        self.chatbot_jobs = {}
        self.active_plans = {}
        self.schedule_changed = asyncio.Event()
        self.scheduled_destinations = WeakValueDictionary()
        self.clients = set()
        self.account_changes = asyncio.Lock()
        self.removing = set()
        self.bridge = Bridge(root, self.on_event)
        self.accounts = read_json(root / "accounts.json")
        for settings in self.accounts.values():
            settings.pop("require_mention", None)
            for rule in settings.get("flows", {}).values():
                rule.pop("allow_silent", None)
        self.ledger = OperationLedger(root / "operations.sqlite")
        self.db = self.ledger.db
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, turn TEXT, plan TEXT, authorized INTEGER DEFAULT 0)")
            self.db.execute("""CREATE TABLE IF NOT EXISTS scheduled_operations(
                id TEXT PRIMARY KEY, run_at INTEGER NOT NULL, state TEXT NOT NULL, error TEXT)""")
        self.native = NativeWhatsApp(root.parent.parent, native_config)
        self.bot = Chatbot(root / "chatbot.sqlite", llm, self.bot_transport, self.bot_settings,
                           self.is_active, managed_identities=self.identities, native_handles=self.native.handles,
                           media_root=root / "bridge" / "media",
                           profile_home=root.parent.parent, persona_directory=self.inbound_persona_aliases)
        self.customers = self.bot.customers = Customers(
            self.bot, self.db, lambda: (jid for label in self.accounts for jid in self.identities(label)))
        self.customers.sources = LiveCatalog(self.customers.products, root.parent.parent, dispatch, self.is_active,
                                             self.cancel_sold_ads)
        self.customers.shop = Shop(self)
        self.followups = Followups(self)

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
        owner_exclusions = [setup[key] for key in ("owner", "owner_chat") if setup.get(key)]
        owner = phone_number(setup.get("owner"))
        return {**settings, "_owner_exclusions": owner_exclusions,
                "_owner_dm": owner + "@s.whatsapp.net" if owner else None}

    async def bot_transport(self, op, account, args):
        self.check_active()
        if account not in self.accounts or account in self.removing:
            raise RuntimeError("This WhatsApp account is unavailable.")
        if op not in {"send_text", "download_media", "discard_media", "mark_read", "presence"}:
            raise ValueError("Unsupported chatbot operation.")
        return await self.bridge.call(op, account, args)

    def on_event(self, event):
        account = event.get("account")
        if event.get("event") == "activity":
            self.followups.activity(account, (event.get("chat"),event.get("sender_alt")),event.get("timestamp"))
            return
        if event.get("event") == "sync_ready":
            self.followups.synced.add(account)
            self.schedule_changed.set()
            return
        if event.get("event") == "connection":
            previous = self.ready.get(account, {})
            status, code = event.get("status"), event.get("code")
            self.ready[account] = event
            if status != "connected":
                self.followups.synced.discard(account)
            if (status, code) != (previous.get("status"), previous.get("code")):
                logger.info("WhatsApp Control account %s is %s%s.", account, status,
                            f" (code {code})" if code is not None else "")
            self.schedule_changed.set()
        elif event.get("event") == "qr" and account in self.qr_writer:
            name, writer, _ = self.qr_writer[account]
            if not writer.is_closing() and event.get("terminal"):
                writer.write(encode_frame({"event": "qr", "account": account, "name": name,
                                           "terminal": event["terminal"]}))
        elif (event.get("event") in {"message", "presence"} and self.is_active()
              and account in self.accounts and account not in self.removing):
            if event["event"] == "presence":
                asyncio.get_running_loop().call_soon(self.bot.handle_presence, event)
                return
            if event.get("chat_type") == "dm":
                self.followups.activity(account, (event.get("chat"),event.get("sender_alt")),event.get("timestamp"))
            if event.get("from_me") and self.accounts[account].get("trackings"):
                try:
                    self.customers.observe(event)
                except Exception:
                    logger.warning("Could not index the selected customer message.")
            if event.get("manual_outbound") is True or event.get("manual_group") is True:
                # Commit the pause before a ready model task can admit its reply.
                try:
                    self.bot.handle_manual_reply(event)
                except Exception:
                    print("WhatsApp Control: could not record the manual reply pause.", file=sys.stderr)
                return
            task = asyncio.create_task(self.bot.handle_event(event))
            self.jobs.add(task)
            self.chatbot_jobs[task] = account
            task.add_done_callback(self.job_done)

    def job_done(self, task):
        self.jobs.discard(task)
        self.chatbot_jobs.pop(task, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            status = getattr(error, "status_code", None)
            if status is None:
                status = getattr(getattr(error, "response", None), "status_code", None)
            http_status = f", HTTP {status}" if type(status) is int and 100 <= status <= 599 else ""
            logger.warning("WhatsApp Control background task failed (%s%s).", type(error).__name__, http_status)

    def save_accounts(self):
        write_json(self.root / "accounts.json", self.accounts)

    async def status(self):
        accounts = {}
        for account, settings in self.accounts.items():
            current = self.ready.get(account, {})
            accounts[account] = {"name": settings.get("_name", account),
                                 "status": current.get("status", "offline"),
                                 "identity": current.get("identity") or settings.get("_identity")}
            if warning := self.native.warning(_identities(self.identities(account))):
                accounts[account]["hermes_warning"] = warning
            if current.get("code") is not None:
                accounts[account]["code"] = current["code"]
        return {"running": self.is_active(), "accounts": accounts,
                "default_account": self.default_account()}

    def default_account(self):
        selected = read_json(self.root / "setup.json").get("default_account")
        return effective_default_account(self.accounts, selected)

    async def connect(self, account):
        try:
            result = await self.bridge.call("connect", account)
            if account in self.accounts and result.get("identity"):
                self.accounts[account]["_identity"] = result["identity"]
                self.save_accounts()
        except BridgeError as error:
            status = {"unpaired": "unpaired", "timeout": "reconnecting"}.get(error.code, "offline")
            if account not in self.ready:
                self.on_event({"event": "connection", "account": account, "status": status, "code": error.code})
        except (RuntimeError, OSError):
            self.ready.setdefault(account, {"status": "offline"})

    def check_account_name(self, name, *, except_account=None):
        if any(name.casefold() in (account.casefold(), settings.get("_name", account).casefold())
               for account, settings in self.accounts.items() if account != except_account) or any(
                   name.casefold() in (account.casefold(), pending.casefold())
                   for account, (pending, _, _) in self.qr_writer.items() if account != except_account):
            raise ValueError("This WhatsApp account name is already in use.")

    async def pair(self, name, writer):
        self.check_active()
        name = account_name(name)
        self.check_account_name(name)
        # Existing CLI labels remain valid IDs. Free-form names get their own transport ID.
        account = name if ACCOUNT.fullmatch(name) else "wa-" + uuid4().hex
        self.qr_writer[account] = (name, writer, asyncio.current_task())
        try:
            result = await self.bridge.call("pair", account)
            self.check_active()
            identity = result.get("identity") or {}
            known = {value for key, value in identity.items() if key in {"id", "phone", "lid"} and value}
            if not known or any(known.intersection(self.identities(other)) for other in self.accounts):
                raise ValueError("This WhatsApp identity is already paired or could not be identified.")
            settings = {"_name": name, "_identity": identity}
            write_json(self.root / "accounts.json", {**self.accounts, account: settings})
            self.accounts[account] = settings
            self.ready[account] = result
            return {"account": account, "name": name, **result}
        except (RuntimeError, ValueError, OSError, asyncio.CancelledError):
            receipt = {}
            with contextlib.suppress(RuntimeError, OSError):
                receipt = await self.bridge.call("logout", account) or {}
            removed = False
            with contextlib.suppress(RuntimeError, OSError):
                await self.bridge.call("disconnect", account)
                await self.bridge.call("remove_account", account)
                removed = True
            if self.purging:
                self.pending_unlinks.append({"account":account, "local_removed":removed,
                    "unlink_requested":bool(receipt.get("unlink_requested")),
                    "remote_unlinked":bool(receipt.get("remote_unlink_confirmed"))})
            self.ready.pop(account, None)
            self.followups.synced.discard(account)
            raise
        finally:
            self.qr_writer.pop(account, None)

    async def repair(self, account, writer):
        self.check_active()
        if account not in self.accounts:
            raise ValueError("This WhatsApp account is not paired.")
        if account in self.removing or account in self.qr_writer:
            raise ValueError("This account is already being repaired or removed.")
        if self.ready.get(account, {}).get("status") == "connected":
            raise ValueError("This account already has a working connection.")
        if any(account in accounts for accounts in self.active_plans.values()):
            raise ValueError("Wait for this account's active WhatsApp operations before repairing it.")
        identity = self.accounts[account].get("_identity")
        name = self.accounts[account].get("_name", account)
        self.qr_writer[account] = (name, writer, asyncio.current_task())
        self.removing.add(account)
        try:
            result = await self.bridge.call("repair", account, {"identity": identity})
            self.accounts[account]["_identity"] = result["identity"]
            self.ready[account] = result
            self.save_accounts()
            return {"account": account, "name": name, **result}
        finally:
            self.qr_writer.pop(account, None)
            self.removing.discard(account)

    async def unlink(self, account):
        account_id(account)
        if account in self.removing:
            raise ValueError("This account is already being repaired or removed.")
        if any(account in accounts for accounts in self.active_plans.values()):
            raise ValueError("Wait for this account's active WhatsApp operations before unlinking it.")
        self.removing.add(account)
        try:
            return await self.remove_account(account)
        finally:
            self.removing.discard(account)

    async def remove_account(self, account):
        tasks = [task for task, label in self.chatbot_jobs.items() if label == account]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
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
            self.ledger.forget_account(account)
            self.customers.forget(account)
            self.followups.synced.discard(account)
            self.db.execute("DELETE FROM followup_watch WHERE account=?", (account,))
            rows = self.db.execute("""SELECT id, authorized, plan FROM plans
                WHERE EXISTS (SELECT 1 FROM json_each(plans.plan, '$.accounts') WHERE key=?)""", (account,)).fetchall()
            for operation_id, authorized, serialized in rows:
                plan = json.loads(serialized)
                # Reserve the original ID so a later prepare cannot reuse an old approval.
                plan["accounts"] = {label: jobs for label, jobs in plan["accounts"].items()
                                    if authorized and label != account}
                plan["lookup"] = {label: detail for label, detail in plan.get("lookup", {}).items()
                                  if label in plan["accounts"]}
                plan["scope_changed"] = True
                self.db.execute("UPDATE plans SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), operation_id))
        setup = read_json(self.root / "setup.json")
        if setup.get("default_account") == account:
            setup.pop("default_account")
            write_json(self.root / "setup.json", setup)
        self.save_accounts()
        return {"account": account, "local_removed": True,
                "unlink_requested": bool(logout.get("unlink_requested")),
                "remote_unlinked": bool(logout.get("remote_unlink_confirmed"))}

    def resolve_account(self, name):
        name = account_name(name)
        if name in self.accounts:
            return name
        for account, settings in self.accounts.items():
            if name.casefold() == settings.get("_name", account).casefold():
                return account
        raise ValueError("Unknown account: " + name)

    def targets(self, args):
        accounts = args.get("accounts")
        if accounts is None:
            if default := self.default_account():
                return [default]
        if not isinstance(accounts, list) or not accounts:
            raise ValueError("Select the account by label or name.")
        if accounts == ["*"]:
            if not self.accounts:
                raise ValueError("No WhatsApp accounts are paired.")
            return list(self.accounts)
        return list(dict.fromkeys(self.resolve_account(name) for name in accounts))

    def synced_recipients(self, contacts):
        normalized = []
        for contact in contacts:
            if not isinstance(contact, dict) or contact.get("saved") is not True:
                continue
            raw = contact.get("id")
            try:
                normalized.append(whatsapp_id(raw, groups=False))
            except ValueError:
                pass
        return list(dict.fromkeys(normalized))

    async def owner(self, turn, action, args):
        self.check_active()
        if not isinstance(turn, str) or not turn:
            raise ValueError("Verified owner request is required.")
        if action == "status":
            return await self.status()
        if action == "local_time":
            return get_local_time(args.get("timezone"))
        if action == "scheduled_operations":
            rows = self.db.execute("""SELECT scheduled_operations.id, run_at, state, error, plans.plan
                FROM scheduled_operations JOIN plans USING (id) WHERE state='queued' ORDER BY run_at, id""")
            return [{"operation_id": operation, "run_at": run_at, "state": state, "error": error,
                     "action": json.loads(plan)["action"]} for operation, run_at, state, error, plan in rows]
        if action == "cancel_scheduled":
            return await self.cancel_scheduled(args.get("operation_id"))
        if action == "operation_status":
            return await self.operation_status(args.get("operation_id"))
        if action == "prepare":
            return await self.prepare_operation(turn, args)
        if action == "execute":
            return await self.execute_operation(turn, args["operation_id"], retry=args.get("retry") is True)
        if action in READS:
            output = {}
            scoped = account_chat_selection(action, args)
            selections = ([(self.resolve_account(name), {**args, "chats": chats}) for name, chats in scoped.items()]
                          if scoped else [(account, args) for account in self.targets(args)])
            for account, selection in selections:
                if account in output:
                    raise ValueError("Select each WhatsApp account once.")
                try:
                    output[account] = await self.account_read(account, action, selection)
                except (RuntimeError, ValueError, OSError) as error:
                    output[account] = {"error": str(error)}
            return output
        raise ValueError("Unknown WhatsApp operation.")

    def configure(self, accounts, patch, *, local):
        self.check_active()
        normalized = policy_patch(patch, local=local)
        updates = {}
        for account in accounts:
            settings = {**self.accounts[account], **normalized}
            if normalized.keys() & {"exclude_chats", "add_exclude_chats", "remove_exclude_chats"}:
                additions = settings.pop("add_exclude_chats", [])
                removals = _identities(settings.pop("remove_exclude_chats", []))
                excluded = {whatsapp_id(jid): jid for jid in [*settings.get("exclude_chats", []), *additions]}
                settings["exclude_chats"] = [raw for jid, raw in excluded.items() if jid not in removals]
                # A newly excluded sender cancels even a more specific earlier DM reopening.
                changed = self.bot.dm_identities(account, *additions, *normalized.get("exclude_chats", []), *removals)
                if "_dm_reopened" in settings:
                    settings["_dm_reopened"] = sorted(set(settings["_dm_reopened"]) - changed)
            schedules = settings.get("reply_schedules", {})
            if schedules and (normalized.get("group_mode") == "off" or normalized.get("dm_mode") == "off"):
                remaining = {}
                for target, rules in schedules.items():
                    scope = "group" if target == "group" or target.endswith("@g.us") else "dm"
                    if normalized.get(f"{scope}_mode") == "off":
                        rules = without_schedule(rules, "active")
                    if rules:
                        remaining[target] = rules
                settings["reply_schedules"] = remaining
            windows = settings.get("dm_reply_windows", {})
            if windows:
                replaced = set()
                if "dm_contact_replies" in normalized:
                    choices = {}
                    for target, flag in normalized["dm_contact_replies"].items():
                        aliases = window_aliases(windows, self.bot.dm_identities(account, target))
                        if conflicting_dm_contact(aliases):
                            raise ValueError("This contact has conflicting phone and LID mappings.")
                        for jid in aliases:
                            choices[jid] = choices.get(jid, True) and flag
                        replaced.update(aliases)
                    settings["dm_contact_replies"] = choices
                if normalized.get("dm_mode") == "off":
                    replaced.update(windows)
                elif settings.get("dm_mode") == "allowlist" and normalized.keys() & {"dm_mode", "dm_allowlist"}:
                    allowed = self.bot.dm_identities(account, *settings.get("dm_allowlist", []))
                    replaced.update(windows.keys() - window_aliases(windows, allowed))
                settings["dm_reply_windows"] = {jid: rule for jid, rule in windows.items() if jid not in replaced}
            if normalized.get("dm_contact_replies"):
                changed = self.bot.dm_identities(account, *normalized["dm_contact_replies"])
                prior = self.accounts[account].get("dm_contact_replies", {})
                settings["dm_contact_replies"] = {
                    **{k:v for k,v in prior.items() if whatsapp_id(k) not in changed},
                    **settings["dm_contact_replies"],
                }
                for target in changed & schedules.keys():
                    # A later contact choice supersedes an older active window, preserving pauses.
                    remaining = without_schedule(settings.get("reply_schedules", {}).get(target, {}), "active")
                    updated = dict(settings.get("reply_schedules", {}))
                    updated.pop(target, None)
                    if remaining:
                        updated[target] = remaining
                    settings["reply_schedules"] = updated
            updates[account] = settings
        write_json(self.root / "accounts.json", {**self.accounts, **updates})
        for account, settings in updates.items():
            # A pairing keeps its object identity until unlink, even when its policy changes.
            self.accounts[account].update(settings)
            if "history_limit" in normalized:
                self.bot.trim_history(account, normalized["history_limit"])
                self.customers.inbox.trim(account, normalized["history_limit"])
        return {"accounts": accounts, "updated": sorted(normalized)}

    async def customer_target(self, account, args):
        selected = {key: whatsapp_id(args[key]) for key in ("chat", "sender") if args.get(key)}
        lids = {jid for jid in selected.values() if jid.endswith("@lid")}
        if not lids:
            return args
        directory = results_list(await self.bridge.call("contacts", account), "contacts")
        aliases = recipient_aliases(directory, selected=lids)
        return {**args, **{key:aliases.get(jid, jid) for key,jid in selected.items()}}

    async def account_read(self, account, action, args):
        if action == "report":
            return self.followups.report(account, time.time(), args.get("timezone"))
        if action == "store":
            return self.customers.shop.settings(account)
        if action == "orders":
            chat = whatsapp_id(args["chat"], groups=False) if args.get("chat") else None
            if chat:
                chat = self.bot._resolve_chat(account,chat)
            return [order_summary(order) for order in self.customers.shop.orders.list(
                account,chat=chat,state=args.get("order_state")) if not args.get("order_id") or order["id"]==args["order_id"]]
        if action == "refresh_products":
            keys = args.get("product_ids") or ["*"]
            if keys == ["*"]:
                keys = list(self.customers.products.list(account))
            for key in keys:
                await self.customers.sources.refresh(account,key,mode="manual")
            return {key:self.customers.products.get(account,key).get("source_status",{}) for key in keys}
        if action in CUSTOMER_READ:
            return self.customers.read(account, action, await self.customer_target(account, args), whatsapp_id)
        if action == "learn_style":
            from .style import describe_style
            targets = scoped_targets(args, "source_scope")
            now = time.time()
            start = now - args["days"] * 86400 if args.get("days") else 0
            if self.accounts[account].get("history_limit") == 0:
                return {target: describe_style([], start, now) for target in targets}
            aliases = await self.resolve_dm_targets(account, targets, {})
            selected = {target: set(aliases.get(target, [target])) for target in targets}
            chats = set.union(*selected.values())
            rows = self.customers.inbox.manual(account, chats)
            with contextlib.suppress(RuntimeError, OSError):
                rows.extend(await self.bridge.call("style_samples", account, {"chats": sorted(chats)}))
            return {target: describe_style((row for row in rows if row["chat"] in ids
                                            and (not row.get("phone") or row["phone"] in ids)), start, now)
                    for target, ids in selected.items()}
        if action == "get_persona":
            settings = self.accounts[account]
            if not args.keys() & {"chat", "chats", "persona_scope"}:
                saved = {key: rule for key, rule in settings.get("personas", {}).items()
                         if rule.get("contact", key) == key}
                if settings.get("instructions"):
                    saved["all"] = {"instructions": settings["instructions"]}
                saved.update({"style/" + key: rule for key, rule in settings.get("styles", {}).items()
                              if rule.get("contact", key) == key})
                return saved
            targets = scoped_targets(args, "persona_scope")
            aliases = await self.resolve_persona_targets(account, targets, {})
            return {target: self.bot.effective_persona(account, settings, target, aliases.get(target, ()))
                    for target in targets}
        if action == "pauses":
            if args.get("chat"):
                return {"paused_until": pause_status(self.bot.paused_until(account, whatsapp_id(args["chat"])))}
            return {chat: pause_status(until) for chat, until in self.bot.active_pauses(account).items()}
        if action == "policy":
            return {key: value for key, value in self.accounts[account].items()
                    if not key.startswith("_") and key not in {"stt_command", "tts_command", "reply_mode"}}
        payload = {"chat": whatsapp_id(args.get("chat"))} if action in {"group_metadata", "recent_messages"} else {}
        if action == "recent_messages" and args.get("limit") is not None:
            payload["limit"] = args["limit"]
        return await self.bridge.call(action, account, payload)

    def operation_jobs(self, action, args, targets):
        if action in REPORT_ACTIONS:
            if action == "clear_report":
                return [{}]
            zone = args.get("timezone")
            get_local_time(zone)
            if not WALL_CLOCK.fullmatch(args.get("report_time", "")):
                raise ValueError("Use a daily local report time in HH:MM.")
            return [{"time":args["report_time"],"timezone":zone}]
        if action == "set_store":
            patch = dict(args["store"])
            if "qris" in patch:
                patch["qris_digest"] = file_digest(patch["qris"]) if patch["qris"] else None
            return [patch]
        if action == "clear_store":
            return [{}]
        if action in {"record_payment","process_order"}:
            return [{"order_id":args["order_id"], "receipt":args["receipt"] if action=="record_payment" else None}]
        if action in CUSTOMER_WRITE:
            return [customer_job(action, args, whatsapp_id)]
        if action in {"set_inbox", "clear_inbox"}:
            return [{"tracking_targets": scoped_targets(args, "inbox_scope"),
                     "tracking": {"enabled": args.get("enabled", True)} if action == "set_inbox" else {}}]
        if action in {"set_sales", "clear_sales"}:
            return [{"sale_targets": scoped_targets(args, "sales_scope"),
                     "sale": {k: args[k] for k in ("product_ids", "notify_on", "ad_only", "lookup") if k in args}
                     if action == "set_sales" else {}}]
        if action in CORRECTIONS:
            if not args.get("source_id") or not isinstance(args.get("text"), str):
                raise ValueError("Select the original message and the reaction or corrected text.")
            return [{"chat": whatsapp_id(args.get("chat")), "source_id": args["source_id"], "text": args["text"]}]
        if action == "configure":
            return [{"policy": policy_patch(args.get("policy"))}]
        if action == "set_default":
            return [{}]
        if action == "rename_account":
            return [{"name": account_name(args.get("name"))}]
        if action in FLOW_ACTIONS:
            return [{"flow_targets": scoped_targets(args, "flow_scope"),
                     "flow": flow_patch(args) if action == "set_flow" else {}}]
        if action in STYLE_ACTIONS:
            text = args.get("instructions") if action == "set_style" else ""
            if not isinstance(text, str) or (action == "set_style" and not text.strip()):
                raise ValueError("Supply the style description.")
            return [{"style_targets": scoped_targets(args, "persona_scope"), "instructions": text}]
        if action in HANDOFF_ACTIONS:
            selected = scoped_targets(args, "handoff_scope")
            if any(target != "dm" and not target.endswith(("@lid", "@s.whatsapp.net")) for target in selected):
                raise ValueError("Handoff settings apply to DMs only.")
            return [{"handoff_targets": selected, "handoff": handoff_patch(args) if action == "set_handoff" else {}}]
        if action in PERSONA_ACTIONS:
            job = {"persona_targets": scoped_targets(args, "persona_scope")}
            if action == "set_persona":
                if args.get("source_chat"):
                    job["source_chat"] = whatsapp_id(args["source_chat"])
                else:
                    if not isinstance(args.get("instructions"), str) or not args["instructions"].strip():
                        raise ValueError("Provide persona instructions or a source chat.")
                    job.update(instructions=args["instructions"], persona_mode=args.get("persona_mode", "inherit"))
            return [job]
        if action in SCHEDULE_ACTIONS:
            mode = args.get("schedule_mode")
            if mode not in ("active", "pause") and (action == "set_reply_schedule" or mode is not None):
                raise ValueError("Select an active or pause schedule.")
            job = {"schedule_targets": scoped_targets(args, "schedule_scope"), "schedule_mode": mode}
            if action == "set_reply_schedule":
                job["window"] = make_schedule(args)
                if mode == "active" and args.get("temporary"):
                    job["schedule_mode"] = "temporary"
            return [job]
        if action == "set_dm_reply":
            enabled = args.get("enabled")
            if type(enabled) is not bool:
                raise ValueError("Enable or disable automatic replies with a boolean enabled value.")
            job = {"chat": targets[0], "enabled": enabled}
            if "start_after_seconds" in args or "duration_seconds" in args:
                sent = args.get("_command_sent_at")
                delay = args.get("start_after_seconds", 0)
                duration = args.get("duration_seconds")
                if not enabled or type(sent) is not int or sent <= 0:
                    raise ValueError("A timed reply permission requires its original command time.")
                if type(delay) is not int or delay < 0:
                    raise ValueError("The start delay must be a nonnegative whole number of seconds.")
                if "duration_seconds" in args and (type(duration) is not int or duration <= 0):
                    raise ValueError("The reply duration must be a positive whole number of seconds.")
                start = sent + delay
                job.update(start_after_seconds=delay, duration_seconds=duration,
                           starts_at=start, ends_at=start + duration if duration is not None else None)
            return [{**job, "chat": target} for target in targets]
        if action in {"pause", "extend_pause", "resume"}:
            chat = whatsapp_id(args.get("chat"))
            return [{"chat": chat} if action == "resume" else {"chat": chat, "seconds": pause_duration(args)}]
        payload = {}
        if action == "send_text":
            if not isinstance(args.get("text"), str) or not args["text"].strip():
                raise ValueError("Supply message text.")
            payload = {"text": args["text"]}
            if "quote_id" in args:
                if not isinstance(args["quote_id"], str) or not args["quote_id"].strip():
                    raise ValueError("Select the recent WhatsApp message to quote.")
                if len(targets) != 1 or targets == ["*"]:
                    raise ValueError("Select one destination chat for a quoted reply.")
                payload["quote_id"] = args["quote_id"]
        if action == "send_media":
            if not args.get("path"):
                raise ValueError("Select a file to send.")
            payload = {key: args[key] for key in ("type", "path", "caption") if key in args}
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
            return [{**payload, "chat": chat} for chat in targets]
        if action == "post_status":
            content_type = args.get("type")
            if content_type not in {"text", "image", "video", "voice"}:
                raise ValueError("Select text, image, video, or voice for Status.")
            if content_type == "text":
                if not isinstance(args.get("text"), str) or not args["text"].strip():
                    raise ValueError("Supply Status text.")
                return [{"type": content_type, "text": args["text"], "audience": targets}]
            if not args.get("path"):
                raise ValueError("Select a file to publish.")
            payload = {key: args[key] for key in ("type", "path", "caption") if key in args}
            return [{**payload, "audience": targets}]
        if action in {"group_members", "group_settings"}:
            payload["chat"] = whatsapp_id(args.get("chat"))
            if not payload["chat"].endswith("@g.us"):
                raise ValueError("Select a group chat.")
        if action in {"group_members", "group_create"}:
            participants = args.get("participants", [])
            if not isinstance(participants, list) or (action == "group_members" and not participants):
                raise ValueError("Select group participants using their WhatsApp IDs.")
            payload["participants"] = sorted({whatsapp_id(item, groups=False) for item in participants})
        if action == "group_create":
            if not isinstance(args.get("subject"), str) or not args["subject"].strip():
                raise ValueError("Supply a group subject.")
            payload["subject"] = args["subject"]
        if action == "group_members":
            if args.get("member_action") not in {"add", "remove", "promote", "demote"}:
                raise ValueError("Select a supported group member action.")
            return [{"chat": payload["chat"], "participants": [participant], "action": args["member_action"]}
                    for participant in payload["participants"]]
        if action == "group_settings":
            fields = {key: args[key] for key in ("subject", "description", "announce", "restrict") if key in args}
            if not fields:
                raise ValueError("Select at least one group setting.")
            return [{"chat": payload["chat"], key: value} for key, value in fields.items()]
        return [payload]

    async def prepare_operation(self, turn, args):
        action = args.get("action")
        reminder = action == "remind_owner"
        if reminder:
            owner = self.bot_settings(self.targets(args)[0]).get("_owner_dm")
            if not owner:
                raise ValueError("No WhatsApp owner is configured for reminders.")
            args = {**{k:args[k] for k in ("accounts","text","run_at_local","run_after_seconds",
                                           "_command_sent_at","timezone") if k in args}, "chat":owner, "action":"send_text"}
            action = "send_text"
        conditional = args.get("if_unanswered") is True
        if action not in SETTINGS | MUTATIONS:
            raise ValueError("Unknown WhatsApp action.")
        scope = args.get("accounts")
        if scope is not None:
            if not isinstance(scope, list) or not scope:
                raise ValueError("Select the account by label or name.")
            if scope != ["*"]:
                scope = sorted({account_name(account) for account in scope})
        scoped = account_chat_selection(action, args)
        destination_scope = args.get("destination_scope")
        saved_content = action in {"send_text", "send_media", "post_status"} and (
            args.get("product_id") or args.get("audience_name"))
        if destination_scope is None:
            targets = None if scoped or (saved_content and args.get("audience_name")) else target_selection(action, args)
        else:
            if (action not in SEND or destination_scope not in ("groups", "all_chats")
                    or args.keys() & {"chat", "chats", "audience_name"}):
                raise ValueError("Select either specific chat destinations or one overall destination scope.")
            targets = ["*"]
        jobs = [] if scoped else [args] if saved_content else self.operation_jobs(action, args, targets)
        scoped_jobs = {}
        for name, chats in scoped.items():
            if action == "set_dm_reply":
                scoped_jobs[name] = [self.operation_jobs(action, args, [chat])[0] for chat in chats]
            elif action == "configure":
                policy = policy_patch(args.get("policy"))
                allowlists = {kind + "_allowlist": [] for kind in ("dm", "group")
                              if policy.get(kind + "_mode") == "allowlist"}
                if policy.keys() & {"dm_allowlist", "group_allowlist"}:
                    raise ValueError("Use account_chats as the allowlist targets for configure.")
                for chat in chats:
                    field = "group_allowlist" if chat.endswith("@g.us") else "dm_allowlist"
                    if field not in allowlists:
                        raise ValueError("Set the reply mode to allowlist for each selected chat type.")
                    allowlists[field].append(chat)
                scoped_jobs[name] = [{"policy": {**policy, **allowlists}}]
            else:
                scoped_jobs[name] = self.operation_jobs(action, {**args, "chats": chats}, None)
        run_at = None
        if args.keys() & {"run_at_local", "run_after_seconds"}:
            if action not in MUTATIONS or action in CORRECTIONS:
                raise ValueError("Use an outbound WhatsApp action to schedule a send or group change.")
            run_at = make_run_time(args)
        # Hash action-specific normalized inputs before resolving a wildcard or
        # default. Repeating a turn cannot rescope an already prepared send.
        signature = [turn, action, scope, scoped_jobs or jobs]
        if conditional or reminder:
            if run_at is None or action != "send_text" or destination_scope is not None:
                raise ValueError("Select a time and DM destinations for the scheduled text.")
            signature.append("followup" if conditional else "reminder")
        if run_at is not None:
            signature.append(run_at)
        if destination_scope is not None:
            signature.append(destination_scope)
        operation_id = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()[:24]
        _, _, saved = self.get_plan(operation_id, required=False)
        if saved:
            if saved.get("scope_changed"):
                raise ValueError("An account from this operation was unlinked. Use a new request to send again.")
            return self.preview(operation_id, saved)
        if run_at is not None and run_at < int(time.time()):
            raise ValueError("The scheduled time has already passed.")
        account_jobs = {self.resolve_account(name): jobs for name, jobs in scoped_jobs.items()}
        if len(account_jobs) != len(scoped_jobs):
            raise ValueError("Select each WhatsApp account once.")
        accounts = list(account_jobs) if scoped else self.targets({"accounts": scope})
        default_account = self.default_account()
        if jobs and "quote_id" in jobs[0] and (len(accounts) != 1 or scope == ["*"]):
            raise ValueError("Select one account for a quoted reply.")
        pairings = {account: self.accounts[account] for account in accounts}
        if action in {"set_default", "rename_account"} and (len(accounts) != 1 or scope == ["*"]):
            raise ValueError("Select one WhatsApp account.")
        if action == "rename_account":
            self.check_account_name(jobs[0]["name"], except_account=accounts[0])
        if action == "set_default" and scope is None:
            raise ValueError("Select the WhatsApp account to use by default.")
        if any(account in self.removing for account in accounts):
            raise ValueError("The account is being removed or repaired.")
        if jobs and not saved_content and (path := jobs[0].get("path")):
            digest = await asyncio.to_thread(file_digest, path)
            jobs = [{**job, "expected_sha256": digest} for job in jobs]
        all_contacts = targets == ["*"] and destination_scope != "groups"
        operations, contact_lists = {}, {}
        for account in accounts:
            if scoped:
                jobs = account_jobs[account]
                if action == "configure" and (targets_dm := jobs[0]["policy"].get("dm_allowlist")):
                    aliases = await self.resolve_dm_targets(account, targets_dm, contact_lists)
                    jobs[0]["policy"]["dm_allowlist"] = sorted({
                        next((jid for jid in ids if jid.endswith("@s.whatsapp.net")), target)
                        for target, ids in aliases.items()})
            if action == "update_customer":
                operations[account] = [await self.customer_target(account, jobs[0])]
                continue
            if saved_content:
                expanded = self.customers.ads.expand(self.customers.products, account, action, args)
                targets = target_selection(action, expanded) if destination_scope is None else ["*"]
                jobs = self.operation_jobs(action, expanded, targets)
                if path := jobs[0].get("path"):
                    digest = await asyncio.to_thread(file_digest, path)
                    jobs = [{**job, "expected_sha256":digest} for job in jobs]
            if action in SCHEDULE_ACTIONS or action in CHAT_RULES:
                job = dict(jobs[0])
                if action in SCHEDULE_ACTIONS:
                    aliases = await self.resolve_dm_targets(account, job["schedule_targets"], contact_lists,
                                                            self.accounts[account].get("reply_schedules", {}))
                    if aliases:
                        job["schedule_aliases"] = aliases
                else:
                    name = CHAT_RULES[action]
                    source = job.get("source_chat")
                    selected = job[name + "_targets"] + ([source] if source else [])
                    aliases = await self.resolve_persona_targets(account, selected, contact_lists)
                    job[name + "_aliases"] = aliases
                    if source:
                        snapshot = self.bot.effective_persona(account, self.accounts[account], source,
                                                              aliases.get(source, ()))
                        job.update(instructions=snapshot["system_prompt"], persona_mode="only")
                operations[account] = [job]
                continue
            if scoped and action == "set_dm_reply":
                targets = [job["chat"] for job in jobs]
            groups = set()
            if destination_scope is not None:
                for group in await self.bridge.call("group_list", account):
                    jid = group.get("id")
                    if isinstance(jid, str) and JID.fullmatch(jid) and jid.endswith("@g.us"):
                        groups.add(jid)
            if destination_scope == "groups":
                if not groups:
                    raise ValueError("No WhatsApp groups are available for this account.")
                operations[account] = [{**jobs[0], "chat": jid} for jid in sorted(groups)]
                continue
            if conditional and any(jid.endswith("@g.us") for jid in targets):
                raise ValueError("A conditional buyer follow-up needs the buyer's DM.")
            if not targets or not any(not target.endswith("@g.us") for target in targets):
                operations[account] = jobs
                continue
            records = []
            try:
                options = {"saved_only": True} if all_contacts else None
                records = results_list(await self.bridge.call("contacts", account, options), "contacts")
            except (RuntimeError, OSError):
                if all_contacts:
                    raise
            contact_lists[account] = records
            recipients = self.synced_recipients(records) if all_contacts else targets
            if groups:
                recipients = sorted(set(recipients) | groups)
            if not recipients:
                raise ValueError("No synced contacts are available for this account.")
            aliases = recipient_aliases(records)
            if action == "set_dm_reply":
                operations[account] = []
                for job in jobs:
                    chat = job["chat"]
                    identities = self.bot.dm_identities(account, chat, aliases.get(chat))
                    identities.update(lid for lid, phone in aliases.items() if phone in identities)
                    identities = self.bot.dm_identities(account, *identities)
                    directory_phones = {aliases[lid] for lid in identities if lid in aliases}
                    if conflicting_dm_contact(identities | directory_phones):
                        raise ValueError("This contact has conflicting phone and LID mappings.")
                    owner_exclusions = self.bot_settings(account).get("_owner_exclusions", ())
                    if identities & self.bot.dm_identities(account, *owner_exclusions):
                        raise ValueError("The owner command conversation does not use automatic DM replies.")
                    operations[account].append({**job, "aliases": sorted(identities - {chat})})
                continue
            if saved_content or conditional:
                for target in recipients:
                    if target.endswith("@lid"):
                        resolved = self.bot._resolve_chat(account,target)
                        if resolved != target:
                            aliases.setdefault(target,resolved)
            selected = unique_recipients(recipients, aliases)
            if action == "post_status":
                operations[account] = [{**jobs[0], "audience": list(selected.values()), "_effect": sorted(selected)}]
            else:
                operations[account] = [{**jobs[0], "chat": jid, "_effect": canonical}
                                       for canonical, jid in selected.items()]
                for job in operations[account]:
                    if conditional:
                        job["_condition"] = self.followups.condition(account, job["chat"], aliases, args.get("product_id"))
                    if reminder:
                        job["_owner_reminder"] = True
        names = await self.target_names(operations, action, all_contacts, contact_lists)
        if jobs and "quote_id" in jobs[0]:
            account, = accounts
            quote = names[account]["quote"]
            operations[account][0]["quote_key"] = {"from_me": quote["from_me"], "participant": quote.get("participant")}
        plan = {"action": action, "accounts": operations,
                "uses_default": scope is None and not scoped,
                "default_account": default_account,
                "all_accounts": scope == ["*"],
                "all_contacts": all_contacts,
                "saved_contacts_only": all_contacts,
                "lookup": names}
        if run_at is not None:
            plan["run_at"] = run_at
        if saved_content and args.get("product_id") and not conditional:
            plan["product_id"] = args["product_id"]
        if destination_scope is not None:
            plan["destination_scope"] = destination_scope
        self.check_active()
        if any(self.accounts.get(account) is not pairing for account, pairing in pairings.items()):
            raise ValueError("An account was unlinked while preparing this operation.")
        if self.removing.intersection(accounts):
            raise ValueError("An account from this operation is being repaired or removed.")
        with self.db:
            self.db.execute("""INSERT OR IGNORE INTO plans(id,turn,plan) SELECT ?,?,?
                WHERE NOT EXISTS (SELECT 1 FROM operations WHERE operation_id=?)""",
                            (operation_id, turn, json.dumps(plan, ensure_ascii=False), operation_id))
            if conditional:
                self.followups.watch(operation_id, operations)
        _, _, saved = self.get_plan(operation_id, required=False)
        if saved is None:
            raise ValueError("The original plan is unavailable. Only receipt status can be checked.")
        if saved.get("scope_changed"):
            raise ValueError("An account from this operation was unlinked. Use a new request to send again.")
        return self.preview(operation_id, saved)

    async def inbound_persona_aliases(self, account, target, has_alternate, *, group=False):
        if group:
            # Group membership can outlive the address a participant previously used for DMs.
            with contextlib.suppress(RuntimeError, OSError):
                directory = results_list(await self.bridge.call("contacts", account), "contacts")
                phone = recipient_aliases(directory, selected=[target]).get(target)
                if phone:
                    return (phone,)
            phone = self.native.phone(_identities(self.identities(account)), target)
            return (phone,) if phone else ()
        settings = self.accounts.get(account, {})
        needs_phone = target.endswith("@lid") and not has_alternate
        if not needs_phone and not (not has_alternate and settings.get("handoffs")) and not any(
                key.endswith("@lid") and rule.get("contact") == key
                   for name in ("personas", "handoffs", "styles", "flows", "sales") for key, rule in settings.get(name, {}).items()):
            return ()
        # The bridge can receive a single ID before it has a reverse contact record.
        targets = [] if has_alternate else [target]
        aliases = await self.resolve_persona_targets(account, targets, {})
        resolved = aliases.get(target, ())
        if needs_phone and not any(jid.endswith("@s.whatsapp.net") for jid in resolved):
            phone = self.native.phone(_identities(self.identities(account)), target)
            if phone:
                return (*resolved, phone)
        return resolved

    async def resolve_persona_targets(self, account, targets, contact_lists):
        settings = self.accounts[account]
        aliases = await self.resolve_dm_targets(account, targets, contact_lists)
        if self.accounts.get(account) is not settings or account in self.removing:
            return aliases
        # Bind initially LID-only rules once, before a future owner of the LID can inherit them.
        directory = recipient_aliases(contact_lists.get(account, ()))
        updates = {}
        for name in ("personas", "handoffs", "styles", "flows", "sales", "trackings"):
            rules = settings.get(name, {})
            bound = dict(rules)
            for lid, rule in rules.items():
                if not lid.endswith("@lid") or rule.get("contact") != lid:
                    continue
                phone = self.bot.first_phone(account, lid) or directory.get(lid)
                if phone:
                    bound[lid] = bound.setdefault(phone, {**rule, "contact": phone})
            if bound != rules:
                updates[name] = bound
        if updates:
            write_json(self.root / "accounts.json", {**self.accounts, account: {**settings, **updates}})
            settings.update(updates)
        return aliases

    async def resolve_dm_targets(self, account, targets, contact_lists, schedules=None):
        dm_targets = [target for target in targets
                      if "@" in target and not target.endswith("@g.us")]
        if not dm_targets:
            return {}
        records = []
        with contextlib.suppress(RuntimeError, OSError):
            records = results_list(await self.bridge.call("contacts", account), "contacts")
        contact_lists[account] = records
        aliases = recipient_aliases(records, selected=dm_targets)
        identities_by_target = {}
        for target in dm_targets:
            identities = self.bot.dm_identities(account, target, aliases.get(target))
            identities.update(lid for lid, phone in aliases.items() if phone in identities)
            identities = self.bot.dm_identities(account, *identities)
            if schedules:
                identities = window_aliases(schedules, identities)
            directory_phones = {aliases[lid] for lid in identities if lid in aliases}
            if conflicting_dm_contact(identities | directory_phones):
                raise ValueError("This contact has conflicting phone and LID mappings.")
            identities_by_target[target] = sorted(identities)
        return identities_by_target

    async def target_names(self, operations, action, all_contacts, contact_lists):
        lookup = {}
        for account, jobs in operations.items():
            entries = []
            targets = {job[field] for job in jobs for field in ("chat", "source_chat") if job.get(field)}
            targets.update(jid for job in jobs for field in ("participants", "audience", "aliases") for jid in job.get(field, []))
            if action in SCHEDULE_ACTIONS:
                targets.update(chat for chat in jobs[0]["schedule_targets"] if "@" in chat)
            if action in CHAT_RULES:
                targets.update(chat for chat in jobs[0][CHAT_RULES[action] + "_targets"] if "@" in chat)
            if all_contacts:
                targets = {job["source_chat"] for job in jobs if "source_chat" in job}
            if action == "configure":
                policy = jobs[0]["policy"]
                fields = ("dm_allowlist", "dm_contact_replies", "group_allowlist", "exclude_chats",
                          "add_exclude_chats", "remove_exclude_chats")
                targets.update(whatsapp_id(jid) for field in fields for jid in policy.get(field, []))
            if any(not target.endswith("@g.us") for target in targets):
                with contextlib.suppress(RuntimeError, OSError):
                    contacts = contact_lists.get(account)
                    if contacts is None:
                        contacts = results_list(await self.bridge.call("contacts", account), "contacts")
                    for contact in contacts:
                        if isinstance(contact, dict):
                            entries.append(((contact.get("id"), contact.get("phone"), contact.get("lid")), contact.get("name")))
            if any(target.endswith("@g.us") for target in targets):
                with contextlib.suppress(RuntimeError, OSError):
                    groups = await self.bridge.call("group_list", account)
                    entries.extend(((group.get("id"),), group.get("subject")) for group in groups)
            names, ambiguous = named_targets(targets, entries)
            details = {"targets": names}
            if ambiguous:
                details["ambiguous_names"] = ambiguous
            if action == "forward_message":
                source = jobs[0]
                cached = await self.bridge.call("recent_messages", account, {"chat": source["source_chat"],
                                                                                "message_id": source["source_id"]})
                details["source"] = next((message for message in cached if message.get("id") == source["source_id"]), None)
                if details["source"] is None:
                    raise ValueError("The selected source message is unavailable in this account's recent messages.")
            if jobs and "quote_id" in jobs[0]:
                chat, quote_id = jobs[0]["chat"], jobs[0]["quote_id"]
                cached = await self.bridge.call("recent_messages", account, {"chat": chat, "message_id": quote_id})
                quote = next((message for message in cached if message.get("id") == quote_id), None)
                if quote is None or (chat.endswith("@g.us") and not quote["from_me"] and not quote.get("participant")):
                    raise ValueError("The quoted message is unavailable in this account and destination chat.")
                details["quote"] = quote
            lookup[account] = details
        return lookup

    def get_plan(self, operation_id, *, required=True):
        if not isinstance(operation_id, str) or not operation_id:
            raise ValueError("Select the WhatsApp operation ID.")
        row = self.db.execute("SELECT turn,authorized,plan FROM plans WHERE id=?", (operation_id,)).fetchone()
        if not row:
            if required:
                raise ValueError("WhatsApp operation ID was not found.")
            return None, False, None
        return row[0], bool(row[1]), json.loads(row[2])

    def preview(self, operation_id, plan):
        action = plan["action"]
        counts = {account: len(jobs[0]["audience"]) if action == "post_status" else len(jobs)
                  for account, jobs in plan["accounts"].items()}
        accounts = {account: [{key: value for key, value in job.items()
                               if key not in {"expected_sha256", "_effect", "quote_key"}}
                              for job in jobs]
                    for account, jobs in plan["accounts"].items()}
        if plan["all_contacts"] and action in SEND:
            accounts = {account: [{field: data for field, data in jobs[0].items() if field != "chat"}]
                        for account, jobs in accounts.items()}
        elif plan["all_contacts"] and action == "post_status":
            accounts = {account: [{field: data for field, data in jobs[0].items() if field != "audience"}]
                        for account, jobs in accounts.items()}
        preview = {"operation_id": operation_id, "action": action, "accounts": accounts, "counts": counts,
                   "all_contacts": plan["all_contacts"], "all_accounts": plan["all_accounts"],
                   "uses_default": plan["uses_default"], "default_account": plan.get("default_account"),
                   "lookup": plan.get("lookup", {})}
        if plan.get("scope_changed"):
            preview.update(all_accounts=False, scope_changed=True)
        if "run_at" in plan:
            preview["run_at"] = plan["run_at"]
        if "destination_scope" in plan:
            preview["destination_scope"] = plan["destination_scope"]
        return preview

    async def reconcile(self, operation_id):
        pairings = dict(self.accounts)

        async def call(action, account, payload):
            if account not in pairings or self.accounts.get(account) is not pairings[account] or account in self.removing:
                raise RuntimeError("An account from this operation is unavailable.")
            return await self.bridge.call(action, account, payload)

        return await self.ledger.reconcile(operation_id, call)

    async def operation_status(self, operation_id):
        results = await self.reconcile(operation_id)
        _, authorized, plan = self.get_plan(operation_id, required=False)
        if plan is None and not results:
            raise ValueError("WhatsApp operation ID was not found.")
        status = {"operation": self.preview(operation_id, plan) if plan else None, "authorized": authorized,
                  "running": operation_id in self.active_plans, "results": results}
        if schedule := self.schedule_status(operation_id):
            status["schedule"] = schedule
        return status

    def schedule_status(self, operation_id):
        row = self.db.execute("SELECT run_at, state, error FROM scheduled_operations WHERE id=?",
                              (operation_id,)).fetchone()
        if row:
            run_at, state, error = row
            return {"run_at": run_at, "state": state, "error": error}
        return None

    async def cancel_scheduled(self, operation_id):
        if operation_id in self.active_plans:
            raise ValueError("This scheduled action is already running.")
        with self.db:
            changed = self.db.execute("""UPDATE scheduled_operations SET state='cancelled'
                WHERE id=? AND state='queued'""", (operation_id,)).rowcount
            if changed:
                self.db.execute("DELETE FROM followup_watch WHERE operation=?", (operation_id,))
        if not changed:
            raise ValueError("This operation has no queued schedule to cancel.")
        self.schedule_changed.set()
        _, _, plan = self.get_plan(operation_id)
        await self.release_scheduled_inputs(operation_id, plan["accounts"])
        return await self.operation_status(operation_id)

    async def stage_scheduled_inputs(self, operation_id, plan):
        copies, staged_messages = {}, set()
        accounts = {}
        for account, jobs in plan["accounts"].items():
            accounts[account] = []
            for original in jobs:
                self.check_active()
                job = dict(original)
                if path := job.get("path"):
                    if path not in copies:
                        copies[path] = await asyncio.to_thread(stage_attachment, self.root, operation_id,
                                                                path, job["expected_sha256"])
                    job["path"] = copies[path]
                reference = None
                if plan["action"] == "forward_message":
                    reference = (account, job["source_chat"], job["source_id"])
                elif job.get("quote_id"):
                    reference = (account, job["chat"], job["quote_id"])
                if reference:
                    if reference not in staged_messages:
                        await self.bridge.call("stage_message", account, {
                            "schedule_id": operation_id, "chat": reference[1], "id": reference[2],
                        })
                        staged_messages.add(reference)
                    job["schedule_id"] = operation_id
                accounts[account].append(job)
        return {**plan, "accounts": accounts}

    async def release_scheduled_inputs(self, operation_id, accounts):
        with contextlib.suppress(OSError):
            await asyncio.to_thread(remove_scheduled_attachment, self.root, operation_id)
        for account, jobs in accounts.items():
            if any(job.get("source_id") or job.get("quote_id") for job in jobs):
                with contextlib.suppress(OSError, RuntimeError):
                    await self.bridge.call("release_scheduled_messages", account, {"schedule_id": operation_id})

    async def execute_operation(self, turn, operation_id, *, retry):
        self.check_active()
        prepared_turn, authorized, plan = self.get_plan(operation_id)
        if not plan["accounts"]:
            raise ValueError("An account from this operation was unlinked.")
        if (not retry and turn != prepared_turn) or (retry and not authorized):
            raise ValueError("This operation must be authorized in its owner turn.")
        schedule = self.schedule_status(operation_id)
        if retry and schedule and schedule["state"] in {"queued", "cancelled"}:
            return await self.operation_status(operation_id)
        if operation_id in self.active_plans or (authorized and not retry):
            return await self.operation_status(operation_id)
        if plan["all_contacts"] and plan.get("saved_contacts_only") is not True:
            raise ValueError("This operation used an older contact list. Check its receipt status and select recipients in a new request.")
        action = plan["action"]
        if not plan["accounts"].keys() <= self.accounts.keys():
            raise ValueError("An account from this operation was unlinked.")
        if self.removing.intersection(plan["accounts"]):
            raise ValueError("An account from this operation is being repaired or removed.")
        if "run_at" in plan and not retry:
            pairings = {account: self.accounts[account] for account in plan["accounts"]}
            self.active_plans[operation_id] = set(plan["accounts"])
            try:
                staged = await self.stage_scheduled_inputs(operation_id, plan)
                self.check_active()
                _, _, current = self.get_plan(operation_id)
                if (current.get("scope_changed") or self.removing.intersection(pairings)
                        or any(self.accounts.get(account) is not pairing for account, pairing in pairings.items())):
                    raise ValueError("An account changed while securing the scheduled action.")
                with self.db:
                    self.db.execute("UPDATE plans SET plan=?, authorized=1 WHERE id=?",
                                    (json.dumps(staged, ensure_ascii=False), operation_id))
                    self.db.execute("INSERT INTO scheduled_operations VALUES (?, ?, 'queued', NULL)",
                                    (operation_id, plan["run_at"]))
            except (OSError, RuntimeError, ValueError):
                await self.release_scheduled_inputs(operation_id, plan["accounts"])
                raise
            finally:
                self.active_plans.pop(operation_id, None)
            self.schedule_changed.set()
            return await self.operation_status(operation_id)
        self.active_plans[operation_id] = set(plan["accounts"])
        try:
            if retry:
                await self.reconcile(operation_id)
            for account in plan["accounts"]:
                if account in self.removing:
                    raise ValueError("An account from this operation is being repaired or removed.")
            self.check_active()
            with self.db:
                self.db.execute("UPDATE plans SET authorized=1 WHERE id=?", (operation_id,))
            task = asyncio.create_task(self.run_plan(operation_id if schedule else turn, operation_id, action,
                                                    plan["accounts"]))
        except BaseException:
            self.active_plans.pop(operation_id, None)
            raise
        self.jobs.add(task)
        task.add_done_callback(self.job_done)
        try:
            return await asyncio.wait_for(asyncio.shield(task), 55)
        except TimeoutError:
            return await self.operation_status(operation_id)

    async def run_plan(self, turn, operation_id, action, accounts, *, scheduled=False):
        try:
            schedule = self.schedule_status(operation_id)
            async def run_account(account, jobs):
                waiting = False
                for job in jobs:
                    payload = {key: value for key, value in job.items() if key not in {"_effect","_owner_reminder","_condition"}}
                    effect = job.get("_effect")
                    if effect is not None:
                        field = "audience" if action == "post_status" else "chat"
                        effect = {**payload, field: effect}
                    target = job_target(action, payload)
                    call = self.apply_setting if action in SETTINGS else self.bridge.call
                    lock = (self.scheduled_destinations.setdefault((account, target), asyncio.Lock())
                            if schedule else contextlib.nullcontext())
                    async with lock:
                        self.check_active()
                        connection = self.ready.get(account, {}).get("status")
                        available = account not in self.removing and (action in SETTINGS or
                                     connection == "connected")
                        recovering = connection in (None, "connecting", "reconnecting")
                        if job.get("_condition") and account not in self.followups.synced and (recovering or available):
                            waiting = True
                            continue
                        skip = await self.followups.skip_reason(account, operation_id, job)
                        result = await self.ledger.run(action, account, payload, operation_id, call,
                                                       skip_reason=skip,
                                                       available=available, target=target, turn=turn,
                                                       effect_payload=effect, retry_failures=not scheduled,
                                                       defer_unavailable=scheduled and (recovering or available))
                        if result is DEFERRED_FOR_CONNECTION:
                            waiting = True
                        elif action == "edit_text" and result.get("status") == "accepted":
                            with self.db:
                                self.db.execute("""UPDATE customer_messages SET role='edited', body=?
                                    WHERE account=? AND chat=? AND id=? AND role!='guest'""",
                                    (payload["text"], account, self.bot._resolve_chat(account,target), payload["source_id"]))
                        elif action in {"send_text", "send_media"} and result.get("status") == "accepted":
                            self.followups.activity(account, (target, job.get("_effect")), time.time())
                            if self.accounts.get(account, {}).get("trackings"):
                                peer = (payload.get("quote_key") or {}).get("participant") if target.endswith("@g.us") else target
                                self.customers.sent(account, job.get("_effect") or target, peer, result["message_id"],
                                                    payload.get("text") or payload.get("caption"), "owner")
                return waiting

            completed = await asyncio.gather(*(run_account(account, jobs) for account, jobs in accounts.items()),
                                             return_exceptions=True)
            for result in completed:
                if isinstance(result, BaseException):
                    raise result
            waiting = any(completed)
            results = self.ledger.status(operation_id)
            if scheduled and not waiting:
                if any(receipt["state"] in {"unconfirmed", "partial"} for receipt in results):
                    results = await self.reconcile(operation_id)
                with self.db:
                    self.db.execute("UPDATE scheduled_operations SET state='dispatched' WHERE id=?", (operation_id,))
                    self.db.execute("DELETE FROM followup_watch WHERE operation=?", (operation_id,))
            if schedule and not waiting and results and all(receipt["state"] == "done" for receipt in results):
                await self.release_scheduled_inputs(operation_id, accounts)
            return {"operation_id": operation_id, "running": False, "results": results}
        except (OSError, RuntimeError, ValueError) as error:
            if not scheduled or not self.is_active():
                raise
            with self.db:
                self.db.execute("UPDATE scheduled_operations SET state='failed', error=? WHERE id=?",
                                (str(error), operation_id))
            return {"operation_id": operation_id, "running": False, "results": self.ledger.status(operation_id)}
        finally:
            self.active_plans.pop(operation_id, None)

    async def dispatch_scheduled(self, now, *, wait=True):
        tasks = []
        await self.followups.daily(now)
        rows = self.db.execute("""SELECT scheduled_operations.id, plans.plan
            FROM scheduled_operations JOIN plans USING (id)
            WHERE scheduled_operations.state='queued' AND run_at<=? AND plans.authorized=1
            ORDER BY run_at, scheduled_operations.id""", (now,)).fetchall()
        for operation_id, serialized in rows:
            if not self.is_active() or operation_id in self.active_plans:
                continue
            plan = json.loads(serialized)
            accounts = plan["accounts"]
            if not accounts or not accounts.keys() <= self.accounts.keys():
                with self.db:
                    self.db.execute("UPDATE scheduled_operations SET state='cancelled', error=? WHERE id=?",
                                    ("The scheduled accounts are no longer available.", operation_id))
                continue
            if self.removing.intersection(accounts):
                continue
            self.active_plans[operation_id] = set(accounts)
            task = asyncio.create_task(self.run_plan(operation_id, operation_id, plan["action"], accounts, scheduled=True))
            self.jobs.add(task)
            task.add_done_callback(self.job_done)
            tasks.append(task)
        if tasks and wait:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def watch_schedules(self):
        while self.is_active():
            self.schedule_changed.clear()
            await self.dispatch_scheduled(time.time(), wait=False)
            if self.schedule_changed.is_set():
                continue
            next_run, = self.db.execute("SELECT MIN(run_at) FROM scheduled_operations WHERE state='queued'").fetchone()
            delay = 30 if next_run is None else min(30, max(1, next_run - time.time()))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.schedule_changed.wait(), delay)

    async def apply_setting(self, action, account, payload):
        self.check_active()
        if action in REPORT_ACTIONS:
            settings = self.accounts[account]
            if action == "clear_report":
                settings.pop("daily_report", None)
            else:
                owner = self.bot_settings(account).get("_owner_dm")
                if not owner:
                    raise ValueError("No WhatsApp owner is configured for reports.")
                settings["daily_report"] = {**payload, "owner":owner}
            self.save_accounts()
            self.schedule_changed.set()
            return {"daily_report":settings.get("daily_report")}
        if action in {"set_store","clear_store"}:
            return self.customers.shop.configure(account,payload if action=="set_store" else None)
        if action in {"record_payment","process_order"}:
            return await self.customers.shop.process(account,payload["order_id"],payload["receipt"])
        if action in CUSTOMER_WRITE:
            result = self.customers.apply(account, action, payload)
            if action == "save_product":
                key = payload["product_id"]
                cancelled = await self.cancel_sold_ads(account,key)
                if cancelled is not None:
                    result["cancelled"] = cancelled
            return result
        if action == "configure":
            return self.configure([account], payload["policy"], local=False)
        if action == "rename_account":
            name = payload["name"]
            try:
                self.check_account_name(name, except_account=account)
            except ValueError as error:
                raise BridgeError(str(error),"invalid") from error
            settings = self.accounts[account]
            write_json(self.root / "accounts.json", {**self.accounts, account: {**settings, "_name": name}})
            settings["_name"] = name
            return {"account": account, "name": name}
        if action == "set_default":
            setup = read_json(self.root / "setup.json")
            write_json(self.root / "setup.json", {**setup, "default_account": account})
            return {"default_account": account}
        if action in SCHEDULE_ACTIONS:
            return self.apply_schedule(account, payload)
        if action in CHAT_RULES:
            return self.apply_chat_rules(account, payload, CHAT_RULES[action])
        if action == "set_dm_reply":
            settings = self.accounts[account]
            enabled, chat = payload["enabled"], payload["chat"]
            identities = self.bot.dm_identities(account, chat, *payload["aliases"])
            current_windows = settings.get("dm_reply_windows", {})
            # Keep all saved aliases together even before this account receives its first DM.
            identities = window_aliases(current_windows, identities)
            schedules = settings.get("reply_schedules", {})
            identities = window_aliases(schedules, identities)
            if conflicting_dm_contact(identities):
                raise BridgeError("This contact has conflicting phone and LID mappings.", "invalid")
            windows = {jid: rule for jid, rule in current_windows.items() if jid not in identities}
            schedule_patch = {}
            if identities & _identities(settings.get("exclude_chats")):
                reopened = set(settings.get("_dm_reopened", ())) - identities
                if enabled:
                    reopened.update([jid for jid in identities if jid.endswith("@s.whatsapp.net")] or [chat])
                schedule_patch["_dm_reopened"] = sorted(reopened)
            if schedules.keys() & identities:
                remaining = {jid: without_schedule(rules, "active") if jid in identities else rules
                             for jid, rules in schedules.items()}
                schedule_patch["reply_schedules"] = {jid: rules for jid, rules in remaining.items() if rules}
            if "starts_at" in payload:
                window = {"starts_at": payload["starts_at"], "ends_at": payload["ends_at"]}
                if len(identities) > 1:
                    window["contact"] = next((jid for jid in sorted(identities) if jid.endswith("@s.whatsapp.net")), chat)
                windows.update(dict.fromkeys(identities, window))
                patch = {**schedule_patch, "dm_reply_windows": windows}
                write_json(self.root / "accounts.json", {**self.accounts, account: {**settings, **patch}})
                settings.update(patch)
                return {"chat": chat, "enabled": True, "starts_at": window["starts_at"], "ends_at": window["ends_at"]}
            overrides = {whatsapp_id(target, groups=False): choice
                         for target, choice in settings.get("dm_contact_replies", {}).items()}
            # LIDs can be reassigned. Keep the permanent choice on its known phone.
            for jid in identities:
                overrides.pop(jid,None)
            contacts = sorted(jid for jid in identities if jid.endswith("@s.whatsapp.net")) or [chat]
            overrides.update(dict.fromkeys(contacts, enabled))
            patch = {**schedule_patch, "dm_contact_replies": overrides}
            if current_windows:
                patch["dm_reply_windows"] = windows
            mode = settings.get("dm_mode", "off")
            if enabled and mode == "off":
                patch.update(dm_mode="allowlist", dm_allowlist=contacts)
            elif mode == "allowlist":
                allowlist = [target for target in settings.get("dm_allowlist", []) if whatsapp_id(target) not in identities]
                if enabled:
                    allowlist.extend(contacts)
                patch["dm_allowlist"] = allowlist
            write_json(self.root / "accounts.json", {**self.accounts, account: {**settings, **patch}})
            settings.update(patch)
            return {"chat": chat, "enabled": enabled, "dm_mode": settings.get("dm_mode", "off")}
        chat, seconds = payload["chat"], payload.get("seconds")
        if action == "resume":
            self.bot.resume(account, chat)
            return {"paused_until": None}
        pause = self.bot.extend_pause if action == "extend_pause" else self.bot.pause
        return {"paused_until": pause_status(pause(account, chat, seconds))}

    async def cancel_sold_ads(self, account, key):
        products = self.customers.products
        if products.get(account,key).get("availability") in {"sold","out_of_stock"}:
            cancelled = []
            for reader, local_key in products.readers(account, key):
                cancelled.extend(await self.cancel_product_ads(reader, local_key))
            return list(dict.fromkeys(cancelled))

    async def cancel_product_ads(self, account, identifier):
        rows = self.db.execute("""SELECT id,plan FROM scheduled_operations JOIN plans USING(id)
            WHERE state='queued' AND json_extract(plan,'$.product_id')=?""", (identifier,)).fetchall()
        cancelled = []
        for operation, raw in rows:
            plan = json.loads(raw)
            if account not in plan["accounts"] or operation in self.active_plans:
                continue
            if len(plan["accounts"]) == 1:
                await self.cancel_scheduled(operation)
            else:
                del plan["accounts"][account]
                plan.get("lookup", {}).pop(account, None)
                plan["scope_changed"] = True
                with self.db:
                    self.db.execute("UPDATE plans SET plan=? WHERE id=?", (json.dumps(plan), operation))
            cancelled.append(operation)
        return cancelled

    def apply_chat_rules(self, account, payload, name):
        settings = self.accounts[account]
        rules = dict(settings.get(name + "s", {}))
        updates = {}
        seen = set()
        for target in payload[name + "_targets"]:
            aliases = payload[name + "_aliases"].get(target)
            ids = self.bot.dm_identities(account, *aliases) if aliases else {target}
            previous = self.bot.contact_persona(account, ids, rules) if aliases else rules.get(target, {})
            if aliases and previous.get("contact"):
                ids.update(window_aliases(rules, {previous["contact"]}))
            if conflicting_dm_contact(ids):
                raise BridgeError("This contact has conflicting phone and LID mappings.", "invalid")
            canonical = next((jid for jid in ids if jid.endswith("@s.whatsapp.net")), target)
            if canonical in seen:
                continue
            seen.add(canonical)
            text = payload.get("instructions", "")
            mode = payload.get("persona_mode")
            if target == "all" and name == "persona":
                if mode == "append" and settings.get("instructions"):
                    text = settings["instructions"] + "\n\n" + text
                updates["instructions"] = text
                continue
            rule = {}
            if name in {"handoff", "flow", "tracking", "sale"} and payload[name]:
                rule = {**previous, **payload[name]}
            elif text:
                if mode == "append" and previous:
                    text = previous["instructions"] + "\n\n" + text
                rule = {"instructions": text}
                if mode == "only" or (mode == "append" and previous.get("only")):
                    rule["only"] = True
            if rule and aliases:
                rule["contact"] = canonical
            for identifier in ids:
                if rule:
                    rules[identifier] = rule
                else:
                    rules.pop(identifier, None)
            updates[name + "s"] = rules
        write_json(self.root / "accounts.json", {**self.accounts, account: {**settings, **updates}})
        settings.update(updates)
        return {name + "_targets": sorted(seen)}

    def apply_schedule(self, account, payload):
        settings = self.accounts[account]
        schedules = dict(settings.get("reply_schedules", {}))
        mode, window = payload["schedule_mode"], payload.get("window")
        for target in payload["schedule_targets"]:
            aliases = payload.get("schedule_aliases", {}).get(target)
            identities = window_aliases(schedules, self.bot.dm_identities(account, *aliases)) if aliases else {target}
            if conflicting_dm_contact(identities):
                raise BridgeError("This contact has conflicting phone and LID mappings.", "invalid")
            canonical = next((jid for jid in identities if jid.endswith("@s.whatsapp.net")), target)
            rules = {}
            for identifier in sorted(identities - {canonical}):
                rules.update(schedules.get(identifier, {}))
            rules.update(schedules.get(canonical, {}))
            if window is not None:
                rules = {**rules, mode: window}
                if aliases:
                    rules["contact"] = canonical
            else:
                rules = without_schedule(rules, mode) if mode else {}
            for identifier in identities:
                if rules:
                    schedules[identifier] = rules
                else:
                    schedules.pop(identifier, None)
        write_json(self.root / "accounts.json", {**self.accounts, account: {**settings, "reply_schedules": schedules}})
        settings["reply_schedules"] = schedules
        return {"schedule_targets": payload["schedule_targets"], "schedule_mode": mode, "window": window}

    def accept(self, reader, writer):
        if self.stop.is_set():
            writer.close()
            return
        task = asyncio.create_task(self.request(reader, writer))
        self.clients.add(task)

        def client_done(completed):
            self.clients.discard(completed)
            writer.close()

        task.add_done_callback(client_done)

    async def request(self, reader, writer):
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
                if action in {"pair","repair"}:
                    client = asyncio.current_task()
                    async def cancel_when_closed():
                        try:
                            await reader.read(1)
                        except OSError:
                            pass
                        if not client.cancelling():
                            client.cancel()
                    monitor = asyncio.create_task(cancel_when_closed())
                    try:
                        if action == "pair":
                            result = await self.pair(args["account"], writer)
                        else:
                            result = await self.repair(self.resolve_account(args["account"]), writer)
                    finally:
                        monitor.cancel()
                        await asyncio.gather(monitor, return_exceptions=True)
                elif action == "unlink":
                    async with self.account_changes:
                        self.check_active()
                        result = await self.unlink(self.resolve_account(args["account"]))
                elif action == "purge":
                    async with self.account_changes:
                        self.purging = True
                        pending_jobs = list(self.jobs)
                        for job in pending_jobs:
                            job.cancel()
                        await asyncio.gather(*pending_jobs, return_exceptions=True)
                        try:
                            pending = list(self.qr_writer.items())
                            for _, (_, _, task) in pending:
                                if not task.cancelling():
                                    task.cancel()
                            await asyncio.gather(*(task for _, (_, _, task) in pending), return_exceptions=True)
                            result = [await self.unlink(account) for account in list(self.accounts)]
                            result.extend(self.pending_unlinks)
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
                if finished:
                    self.stop.set()

    async def watch(self):
        while not self.stop.is_set() and self.active():
            await asyncio.sleep(0.5)
        self.stop.set()

    async def run(self, *, started=None, reconnect=True):
        directory = private_dir(socket_dir(self.root))
        socket_path = directory / "rpc"
        # The profile lock is held before unlinking a socket left by a prior process.
        socket_path.unlink(missing_ok=True)
        server = None
        background = []
        transport_lost = False
        try:
            self.check_active()
            await self.bridge.start()
            await self.bridge.call("ping", None)
            server = await asyncio.start_unix_server(self.accept, socket_path, limit=MAX_FRAME)
            socket_path.chmod(0o600)

            async def stop_on_transport_exit():
                nonlocal transport_lost
                try:
                    await asyncio.shield(self.bridge.reader)
                finally:
                    transport_lost = self.is_active()
                    self.stop.set()

            background = [asyncio.create_task(self.watch()), asyncio.create_task(stop_on_transport_exit())]
            if reconnect:
                background += [asyncio.create_task(self.connect(account)) for account in self.accounts]
            background.append(asyncio.create_task(self.watch_schedules()))
            if reconnect:
                background.append(asyncio.create_task(self.customers.sources.watch(self.accounts)))
                background.append(asyncio.create_task(self.customers.shop.watch()))
            if started is not None:
                started.set_result(self)
            await self.stop.wait()
        finally:
            self.stop.set()
            if server:
                server.close()
            tasks = list(self.jobs | self.clients) + background
            for task in tasks:
                if not task.cancelling():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if server:
                await server.wait_closed()
            try:
                await self.bridge.close()
            except Exception:
                if not transport_lost:
                    raise
                print("WhatsApp Control: transport cleanup failed after disconnection.", file=sys.stderr)
            finally:
                socket_path.unlink(missing_ok=True)
                self.bot.close()
                self.ledger.close()
        return transport_lost


class WorkerBusy(RuntimeError):
    pass


async def run_worker(root, llm, active, *, started=None, stop=None, reconnect=True, signals=False, dispatch=None, native_config=None):
    # This lock also serializes state cleanup against startup.
    lock_dir = private_dir(socket_dir(root))
    with (lock_dir / "lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkerBusy("The WhatsApp Control service is already running or starting.") from error
        if not (lock_dir / "lock").exists() or not os.path.samestat(os.fstat(lock.fileno()), (lock_dir / "lock").stat()):
            raise RuntimeError("The worker lock changed during cleanup. Run setup or retry serve.")
        if reconnect and not control_configured(root):
            raise RuntimeError("Run hermes whatsapp-control setup first.")
        private_dir(root)
        worker = Service(root, llm, active, stop=stop, dispatch=dispatch, native_config=native_config)
        loop = asyncio.get_running_loop()
        handlers = (signal.SIGINT, signal.SIGTERM) if signals else ()
        for sig in handlers:
            loop.add_signal_handler(sig, worker.stop.set)
        try:
            return await worker.run(started=started, reconnect=reconnect)
        finally:
            for sig in handlers:
                loop.remove_signal_handler(sig)


async def start_worker(root, llm, active, *, reconnect=True, dispatch=None, native_config=None):
    started = asyncio.get_running_loop().create_future()
    stop = asyncio.Event()
    worker = asyncio.create_task(run_worker(root, llm, active, started=started, stop=stop, reconnect=reconnect,
                                            dispatch=dispatch, native_config=native_config))
    try:
        await asyncio.wait((worker, started), return_when=asyncio.FIRST_COMPLETED)
        if worker.done():
            await worker
            raise RuntimeError("The WhatsApp Control service stopped during startup.")
    except BaseException:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        raise

    async def shutdown(*, finish_pairing=False):
        service = started.result()
        if finish_pairing:
            while service.qr_writer and not stop.is_set():
                await asyncio.gather(*(task for _, _, task in service.qr_writer.values()), return_exceptions=True)
        stop.set()
        await asyncio.shield(worker)

    return worker, shutdown


def run_service(root, llm, active, *, dispatch=None):
    asyncio.run(run_worker(root, llm, active, signals=True, dispatch=dispatch))
