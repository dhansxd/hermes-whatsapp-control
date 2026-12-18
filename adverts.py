"""Saved recipients and traceable activity on published ads, backed by owner receipts."""

import json


class Adverts:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS audiences(account TEXT, name TEXT, chats TEXT,
                PRIMARY KEY(account, name));
            CREATE TABLE IF NOT EXISTS ad_events(account TEXT, chat TEXT, ad TEXT, kind TEXT, id TEXT, buyer TEXT,
                PRIMARY KEY(account,chat,ad,kind,id));
            CREATE INDEX IF NOT EXISTS sent_messages ON operations(account,target,message_id) WHERE state='done';
        """)

    def forget(self, account):
        self.db.execute("DELETE FROM audiences WHERE account=?", (account,))
        self.db.execute("DELETE FROM ad_events WHERE account=?", (account,))

    def audiences(self, account):
        return {name:json.loads(chats) for name, chats in
                self.db.execute("SELECT name,chats FROM audiences WHERE account=?", (account,))}

    def apply(self, account, action, payload):
        if action == "record_sale":
            ad, chat = payload["source_id"], payload["chat"]
            if not self.lookup(account, chat, ad):
                raise ValueError("No accepted ad with that ID in this chat.")
            self.record(account, chat, ad, "sale", payload["sale_id"], "")
            return {"sale_id":payload["sale_id"], "message_id":ad}
        name = payload["audience_name"]
        with self.db:
            if action == "set_audience":
                self.db.execute("INSERT OR REPLACE INTO audiences VALUES (?,?,?)",
                                (account,name,json.dumps(payload["chats"])))
            else:
                self.db.execute("DELETE FROM audiences WHERE account=? AND name=?", (account,name))
        return {"audience_name":name}

    def expand(self, products, account, action, args):
        args = dict(args)
        if name := args.get("audience_name"):
            chats = self.audiences(account).get(name)
            if not chats:
                raise ValueError("No such audience for this account.")
            args["audience" if action == "post_status" else "chats"] = chats
        if key := args.get("product_id"):
            item = products.get(account, key)
            if not item:
                raise ValueError("No such product for this account.")
            if action == "send_text" or (action == "post_status" and args.get("type","text") == "text"):
                args.setdefault("type", "text")
                args.setdefault("text", item.get("ad") or item.get("description"))
            else:
                media = "video" if args.get("type") == "video" else "photo"
                args.setdefault("path", item.get(media))
                if item.get("ad"):
                    args.setdefault("caption", item["ad"])
        return args

    def lookup(self, account, chat, identifier):
        if not identifier:
            return None
        row = self.db.execute("""SELECT json_extract(p.plan,'$.product_id')
            FROM operations o JOIN plans p ON p.id=o.operation_id
            WHERE o.account=? AND o.target=? AND o.message_id=? AND o.state='done'
            AND o.action IN ('send_text','send_media')""", (account, chat, identifier)).fetchone()
        return row[0] if row else None

    def record(self, account, chat, ad, kind, identifier, buyer):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO ad_events VALUES(?,?,?,?,?,?)",
                            (account,chat,ad,kind,identifier,buyer))

    def stats(self, account):
        rows = self.db.execute("""SELECT o.message_id,o.target,json_extract(p.plan,'$.product_id'),
                count(CASE WHEN e.kind='reply' THEN 1 END),
                count(DISTINCT CASE WHEN e.kind='reply' THEN e.buyer END),
                count(CASE WHEN e.kind='sale' THEN 1 END)
            FROM operations o JOIN plans p ON p.id=o.operation_id
            LEFT JOIN ad_events e ON e.account=o.account AND e.chat=o.target AND e.ad=o.message_id
            WHERE o.account=? AND o.state='done' AND json_extract(p.plan,'$.product_id') IS NOT NULL
            GROUP BY o.key ORDER BY 4 DESC""", (account,))
        return [dict(message_id=key, chat=chat, product_id=item, replies=count, buyers=buyers, sales=sales)
                for key,chat,item,count,buyers,sales in rows]
