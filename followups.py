"""Conditional sends watch only the selected destinations while their schedules are pending."""
from datetime import datetime
import hashlib
import json
import time

from .chatbot import _identities
from .reply_schedule import _zone


class Followups:
    def __init__(self, service):
        self.service = service
        self.db = service.db
        self.synced = set()
        self.db.execute("""CREATE TABLE IF NOT EXISTS followup_watch(
            account TEXT, chat TEXT, operation TEXT, target TEXT, since INTEGER, changed INTEGER DEFAULT 0,
            PRIMARY KEY(account,chat,operation,target))""")

    def watch(self, operation, accounts):
        for account, jobs in accounts.items():
            for job in jobs:
                if condition := job.get("_condition"):
                    self.db.executemany("""INSERT OR IGNORE INTO followup_watch(account,chat,operation,target,since)
                        VALUES (?,?,?,?,?)""", [(account, chat, operation, job["chat"], condition["since"])
                                                  for chat in condition["peers"]])

    def activity(self, account, chats, stamp):
        if not stamp:
            return
        with self.db:
            self.db.executemany("UPDATE followup_watch SET changed=1 WHERE account=? AND chat=? AND since<=? AND changed=0",
                                [(account, chat, stamp) for chat in _identities(chats)])

    def condition(self, account, target, aliases, product):
        peers = self.service.bot.dm_identities(account, target, aliases.get(target))
        peers.update(lid for lid, phone in aliases.items() if phone in peers)
        phone = next((jid for jid in peers if jid.endswith("@s.whatsapp.net")), target)
        customers = self.service.customers
        item = customers.inbox._get((account,phone,""))
        interest, _ = customers.products.interest(account,phone,"")
        return {"since":int(time.time()), "peers":sorted(peers), "phone":phone,
                "last_id":item.get("last_id"), "product":product or interest}

    async def skip_reason(self, account, operation, job):
        if job.get("_owner_reminder"):
            if self.service.bot_settings(account).get("_owner_dm") != job["chat"]:
                return "Owner destination changed."
        rule = job.get("_condition")
        if not rule:
            return
        if job["chat"].endswith("@lid"):
            try:
                current = await self.service.customer_target(account, {"chat":job["chat"]})
            except (OSError, RuntimeError, ValueError):
                return "Unable to verify current buyer."
            if current["chat"] != rule["phone"]:
                return "Buyer identity changed."
        changed, = self.db.execute("""SELECT MAX(changed) FROM followup_watch
            WHERE operation=? AND account=? AND target=?""", (operation, account, job["chat"])).fetchone()
        if changed != 0:
            return "New activity or unavailable follow-up evidence."
        chat = rule["phone"]
        customers = self.service.customers
        if self.service.bot.paused_until(account, chat) > time.time():
            return "Conversation paused."
        current = customers.inbox._get((account,chat,""))
        if current.get("last_id") != rule["last_id"] or current.get("state") == "waiting_owner":
            return "Customer conversation has changed."
        if current.get("state") == "done" and (current.get("last_id") or current.get("closed")):
            return "Customer conversation closed."
        if rule.get("product"):
            item = customers.products.get(account,rule["product"])
            if not item or item.get("availability") in {"sold","unavailable","out_of_stock"}:
                return "Product no longer available."

    def report(self, account, now, timezone):
        local = datetime.fromtimestamp(now, _zone(timezone))
        start = local.replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
        threads = self.service.customers.inbox.list(account)
        new = [row for row in threads if start <= row.get("first_at",0) <= now]
        waiting = [row for row in threads if row["state"] == "waiting_owner"]
        lines = [f"{account} · {local.date()} · Pelanggan baru {len(new)}, menunggu {len(waiting)}"]
        if new:
            lines.append("Baru · " + ", ".join((row["chat"] + " " + row["sender"]).strip() for row in new))
        for row in waiting:
            who = row["chat"] + (" " + row["sender"] if row["sender"] else "")
            topics = ", ".join(row["open_topics"]) or "pertanyaan"
            lines.append(f"{who} · {topics}")
        requests = self.service.bot.human_requests(account)
        if requests:
            lines.append("Minta admin · " + ", ".join(requests))
        holds = sorted(set(self.service.bot.active_pauses(account)) - set(requests))
        if holds:
            lines.append("Jeda · " + ", ".join(holds))
        for stamp, raw in self.db.execute("""SELECT run_at,plan FROM scheduled_operations JOIN plans USING(id)
                WHERE state='queued' AND run_at>=? ORDER BY run_at""", (now,)):
            for job in json.loads(raw)["accounts"].get(account, ()):
                if job.get("_owner_reminder") and job["chat"] == self.service.bot_settings(account).get("_owner_dm"):
                    when = datetime.fromtimestamp(stamp, _zone(timezone))
                    lines.append(f"Janji {when:%d/%m %H:%M} · {job['text']}")
        return "\n".join(lines)

    async def daily(self, now):
        service = self.service
        for account, settings in list(service.accounts.items()):
            rule = settings.get("daily_report")
            if (not rule or account in service.removing or not service.is_active()
                    or service.ready.get(account,{}).get("status") != "connected"):
                continue
            zone = rule.get("timezone")
            local = datetime.fromtimestamp(now, _zone(zone))
            if local.strftime("%H:%M") < rule["time"]:
                continue
            owner = service.bot_settings(account).get("_owner_dm")
            if not owner or owner != rule["owner"]:
                continue
            day = f"report/{account}/{local.date()}"
            operation = hashlib.sha256(day.encode()).hexdigest()[:24]
            if service.ledger.status(operation):
                continue
            payload = {"chat":owner, "text":self.report(account,now,zone)}
            await service.ledger.run("send_text", account, payload, operation, service.bridge.call, turn=day)
