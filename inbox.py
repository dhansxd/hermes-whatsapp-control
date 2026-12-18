"""Owner-selected conversations, searchable source messages and unresolved requests."""

import json
import re

# These are topic hints for the owner. They never decide whether a message may be sent.
_TOPICS = {
    "price": re.compile(r"\b(harga\w*|piro|price|how much|berapa|rp\.?\s*\d+|\d+\s*(?:jt|juta|ribu|rb))\b", re.I),
    "photo": re.compile(r"\b(foto\w*|photo\w*|gambar\w*|picture\w*)\b", re.I),
    "cod": re.compile(r"\b(cod|cash on delivery|bayar di tempat)\b", re.I),
    "location": re.compile(r"\b(lokasi\w*|alamat\w*|location|di mana|dimana)\b", re.I),
    "stock": re.compile(r"\b(stok\w*|ready|masih ada|habis|terjual|sold|available)\b", re.I),
}
_CLOSE = re.compile(r"\W*(?:ok(?:e|ay)?\W*)?(?:terima\s*kasih|makasih|thanks?|thank you|matur nuwun|suwun)\W*|[👍🙏 ]+", re.I)


class Inbox:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS customer_threads (
                account TEXT, chat TEXT, sender TEXT, data TEXT NOT NULL,
                PRIMARY KEY(account, chat, sender));
            CREATE TABLE IF NOT EXISTS customer_messages (
                account TEXT, chat TEXT, sender TEXT, id TEXT, stamp REAL, role TEXT, body TEXT, transcript INTEGER,
                PRIMARY KEY(account, chat, sender, id));
            CREATE INDEX IF NOT EXISTS customer_time ON customer_messages(account, chat, sender, stamp);
        """)

    def forget(self, account):
        self.db.execute("DELETE FROM customer_threads WHERE account=?", (account,))
        self.db.execute("DELETE FROM customer_messages WHERE account=?", (account,))

    def trim(self, account, limit):
        with self.db:
            self.db.execute("""DELETE FROM customer_messages WHERE rowid IN (
                SELECT rowid FROM (SELECT rowid, ROW_NUMBER() OVER (
                    PARTITION BY chat,sender ORDER BY stamp DESC,rowid DESC) AS n
                    FROM customer_messages WHERE account=?) WHERE n>?)""", (account, limit))

    def _get(self, key):
        row = self.db.execute("SELECT data FROM customer_threads WHERE account=? AND chat=? AND sender=?", key).fetchone()
        return json.loads(row[0]) if row else {
            "chat": key[1], "sender": key[2], "state": "done", "waiting_since": None, "open_topics": [],
        }

    def _save(self, key, thread):
        self.db.execute("INSERT OR REPLACE INTO customer_threads VALUES (?,?,?,?)",
                        (*key, json.dumps(thread, ensure_ascii=False)))

    def annotate(self, account, chat, sender, changes):
        key = (account, chat, sender)
        item = self._get(key)
        item.update({k: changes[k] for k in ("labels", "note", "state", "open_topics") if k in changes})
        if "state" in changes:
            item["closed"] = changes["state"] == "done"
        if item["state"] != "waiting_owner":
            item.update(waiting_since=None, open_topics=[])
        elif not item["waiting_since"]:
            item["waiting_since"] = item.get("last_at")
        with self.db:
            self._save(key, item)
        return item

    def record(self, account, chat, sender, identifier, stamp, role, body, *, transcript=False, limit=20):
        if not limit or not body or not identifier:
            return
        key = (account, chat, sender)
        with self.db:
            new = self.db.execute("INSERT OR IGNORE INTO customer_messages VALUES (?,?,?,?,?,?,?,?)",
                                  (*key, identifier, stamp, role, body, transcript)).rowcount
            if not new:
                return
            self.db.execute("""DELETE FROM customer_messages WHERE rowid IN (
                SELECT rowid FROM customer_messages WHERE account=? AND chat=? AND sender=?
                ORDER BY stamp DESC, rowid DESC LIMIT -1 OFFSET ?)""", (*key, limit))
            item = self._get(key)
            if int(stamp) < int(item.get("last_at", 0)):
                return
            item.update(last_at=stamp, last_id=identifier, last_role=role)
            topics = [name for name, pattern in _TOPICS.items() if pattern.search(body)]
            if role == "guest":
                item.setdefault("first_at", stamp)
                if _CLOSE.fullmatch(body.strip()):
                    if item["state"] != "waiting_owner":
                        item["state"] = "done"
                else:
                    if item["state"] != "waiting_owner":
                        item.update(waiting_since=stamp, source_id=identifier)
                    item["state"] = "waiting_owner"
                    item["open_topics"] = list(dict.fromkeys(item["open_topics"] + topics))
            else:
                if re.search(r"\b(cek|check|tunggu|wait|nanti|sebentar)\b", body, re.I):
                    self._save(key, item)
                    return item
                if len(item["open_topics"]) == 1 and re.fullmatch(
                        r"(yes|no|iya|tidak|bisa|belum|ada|nggih|mboten)[.! ]*", body.strip(), re.I):
                    topics = item["open_topics"]
                item["open_topics"] = [topic for topic in item["open_topics"] if topic not in topics]
                if not item["open_topics"]:
                    item.update(state="waiting_customer", waiting_since=None)
            self._save(key, item)
        return item

    def list(self, account, *, state=None, chat=None, since=0):
        rows = self.db.execute("SELECT data FROM customer_threads WHERE account=?", (account,))
        result = []
        for row, in rows:
            item = json.loads(row)
            if (state and item["state"] != state) or (chat and item["chat"] != chat) or item.get("last_at", 0) < since:
                continue
            result.append(item)
        return sorted(result, key=lambda row: (row["waiting_since"] is None, row["waiting_since"] or 0))

    def search(self, account, query="", *, chat=None, since=0, before=None, sender=None, limit=50):
        rows = self.db.execute("""SELECT chat, sender, id, stamp, role, body, transcript FROM customer_messages
            WHERE account=? AND (? IS NULL OR chat=?) AND (? IS NULL OR sender=?) AND stamp>=?
            AND (? IS NULL OR stamp<?) AND instr(lower(body), lower(?))>0 ORDER BY stamp DESC, rowid DESC LIMIT ?""",
            (account, chat, chat, sender, sender, since, before, before, query, limit))
        return [dict(chat=target, sender=peer, id=identifier, timestamp=stamp, role=role, text=text,
                     transcript=bool(voice)) for target, peer, identifier, stamp, role, text, voice in rows]

    def manual(self, account, chats):
        return [dict(id=identifier, timestamp=stamp, chat=chat, text=body)
                for chat in chats for identifier, stamp, body in self.db.execute(
                    "SELECT id, stamp, body FROM customer_messages WHERE account=? AND chat=? AND role='manual'",
                    (account, chat))]
