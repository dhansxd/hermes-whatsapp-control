"""Connect the opt-in customer features to the existing owner and chatbot paths."""
import time

from .adverts import Adverts
from .chatbot import _chat_key, _identities, _jid, _limit
from .inbox import Inbox
from .products import Products, signals


def customer_job(action, args, whatsapp_id):
    if action in {"set_audience", "delete_audience"}:
        return {"audience_name": args["audience_name"], "chats": sorted({whatsapp_id(jid) for jid in args.get("chats", [])})}
    if action == "record_sale":
        return {"chat":whatsapp_id(args["chat"]), "source_id":args["source_id"], "sale_id":args["sale_id"]}
    if action == "update_customer":
        chat = whatsapp_id(args.get("chat"))
        sender = whatsapp_id(args.get("sender"), groups=False) if chat.endswith("@g.us") else ""
        return {"chat": chat, "sender": sender, **{k: args[k] for k in (
            "labels", "note", "state", "open_topics", "product_id", "agreement") if k in args}}
    if action in {"link_catalog","unlink_catalog","set_pricing"}:
        return {k:args[k] for k in ("catalog","product_id","product_ids","pricing") if k in args}
    if action in ("save_product", "delete_product"):
        return {"product_id": args["product_id"], "product": args.get("product", {})}


class Customers:
    def __init__(self, bot, db, paired_identities):
        self.bot = bot
        self.paired_identities = paired_identities
        self.inbox = Inbox(db)
        self.products = Products(db)
        self.ads = Adverts(db)

    def forget(self, account):
        self.inbox.forget(account)
        self.products.forget(account)
        self.ads.forget(account)
        self.shop.orders.forget(account)

    def key(self, account, chat, sender=""):
        # A group participant's LID may have changed hands since the last DM.
        return account, self.bot._resolve_chat(account, chat), _jid(sender)

    def _excluded(self, account, chat, sender=None, event=None):
        event = event or {}
        peers = {sender, event.get("_policy_phone")}
        if not event.get("manual_group"):
            peers.update((event.get("sender"), event.get("sender_alt")))
        ids = (_identities(peers) if chat.endswith("@g.us")
               else self.bot.dm_identities(account, chat, *peers))
        protected = _identities(self.bot._settings_for(account).get("_owner_exclusions"))
        return (bool(ids & (protected | _identities(event.get("self_ids")) | _identities(self.paired_identities())))
                or self.bot._native_chat(account, chat, ids, event))

    def read(self, account, action, args, whatsapp_id):
        if action == "audiences":
            return self.ads.audiences(account)
        if action == "ad_stats":
            return self.ads.stats(account)
        if action == "catalogs":
            return self.products.catalogs(account)
        if action == "products":
            return self.products.list(account)
        chat = whatsapp_id(args["chat"]) if args.get("chat") else None
        sender = whatsapp_id(args["sender"], groups=False) if args.get("sender") else ""
        _, target, peer = self.key(account, chat, sender)
        since = args.get("since", 0)
        if action == "inbox":
            return self.inbox.list(account, state=args.get("state"), chat=target, since=since)
        options = dict(chat=target or None, sender=peer or None, since=since, before=args.get("before"),
                       limit=args.get("limit", 50))
        if action == "search_inbox":
            return self.inbox.search(account, args.get("query", ""), **options)
        if not target or (target.endswith("@g.us") and not peer):
            raise ValueError("Select a buyer for the private draft.")
        item, agreement = self.products.interest(account, target, peer)
        return {"messages": self.inbox.search(account, **options),
                "customer": self.inbox._get((account, target, peer)),
                "product_id": item, "agreement": agreement,
                "product": self.products.context(account, target, peer, {"product_ids":[item]}, "", retain=False)
                if item else {}}

    def apply(self, account, action, payload):
        if action in {"set_audience", "delete_audience", "record_sale"}:
            return self.ads.apply(account, action, payload)
        if action == "update_customer":
            key = self.key(account, payload["chat"], payload["sender"])
            if payload.keys() & {"product_id", "agreement"}:
                previous, terms = self.products.interest(*key)
                product = payload.get("product_id", previous)
                self.products.remember(*key, product, payload.get("agreement", terms if product == previous else None))
            return self.inbox.annotate(*key, payload)
        if action in {"link_catalog", "unlink_catalog"}:
            return self.products.link(account, payload.get("catalog"), remove=action=="unlink_catalog",
                                      pricing=payload.get("pricing"),share=payload.get("product_ids", ()))
        if action == "set_pricing":
            return self.products.price(account, payload)
        identifier = payload["product_id"]
        if action == "save_product":
            self.products.save(account, identifier, payload["product"])
        else:
            self.products.remove(account, identifier)
        return {"product_id": identifier}

    def rule(self, account, chat, name):
        rules = self.bot._settings_for(account).get(name, {})
        result = {}
        for _, rule in self.bot.chat_rules(account, rules, chat):
            result.update(rule)
        return result

    def observe(self, event, *, transcript=None):
        account = event["account"]
        settings = self.bot._settings_for(account)
        if (not settings.get("trackings") or not _limit(settings) or not event.get("live") or not event.get("timestamp")
                or not event.get("id") or not event.get("chat") or (event.get("media") or {}).get("view_once")):
            return
        manual = event.get("manual_outbound") or event.get("manual_group")
        if event.get("from_me") and not manual:
            return
        chat = _chat_key(event)
        group = chat.endswith("@g.us")
        sender = event.get("quote_author") if manual and group else _chat_key(event, sender=True)
        if not sender or self._excluded(account, chat, sender, event):
            return
        if not group and chat.endswith("@lid"):
            # A lone LID cannot prove that a previously linked phone is still its owner.
            if self.bot._resolve_chat(account, chat) != chat:
                return
        key = self.key(account, chat, sender if group else "")
        if not self.rule(account, key[1], "trackings").get("enabled"):
            return
        self.inbox.record(*key, event["id"], event.get("timestamp") or time.time(),
                          ("manual" if event.get("authored", True) else "forwarded") if manual else "guest",
                          transcript or event.get("text", ""),
                          transcript=bool(transcript), limit=_limit(settings))

    def sent(self, account, chat, sender, identifier, body, role="assistant", stamp=None, event=None):
        if not chat or not self.rule(account, chat, "trackings").get("enabled"):
            return
        if chat.endswith("@g.us") and not sender:
            return
        if self._excluded(account, chat, sender, event):
            return
        key = self.key(account, chat, sender if chat.endswith("@g.us") else "")
        self.inbox.record(*key, identifier, stamp or time.time(), role, body,
                          limit=_limit(self.bot._settings_for(account)))

    def match_ad(self, event, chat):
        account = event["account"]
        rule = self.rule(account, chat, "sales")
        if not rule:
            return True
        author = _jid(event.get("quote_author"))
        own = _identities(event.get("self_ids") or self.bot._managed_identities(account))
        source = event.get("quote_id")
        product = self.ads.lookup(account, chat, source) if not author or author in own else None
        if not product:
            return not chat.endswith("@g.us") or not rule.get("ad_only")
        event["_ad"] = product
        if not self._excluded(account, chat, event=event):
            self.ads.record(account, chat, source, "reply", event["id"], _chat_key(event, sender=True))
        return True

    def context(self, event, chat, body, *, retain=True):
        account = event["account"]
        rule = self.rule(account, chat, "sales")
        sender = _chat_key(event, sender=True) if chat.endswith("@g.us") else ""
        if event.get("_ad") and "product_ids" not in rule:
            rule["product_ids"] = [event["_ad"]]
        retain = retain and bool(_limit(self.bot._settings_for(account))) and not self._excluded(account, chat, event=event)
        return self.products.context(*self.key(account, chat, sender), rule, body, event.get("_ad"), retain=retain)

    async def refresh(self, event, chat, body):
        account = event["account"]
        rule = self.rule(account, chat, "sales")
        sender = _chat_key(event, sender=True) if chat.endswith("@g.us") else ""
        if event.get("_ad") and "product_ids" not in rule:
            rule["product_ids"] = [event["_ad"]]
        items = self.products.select(*self.key(account,chat,sender), rule, body, event.get("_ad"))
        for key, item in items.items():
            if item.get("sources"):
                await self.sources.refresh(account,key,body=body)

    async def notify(self, event, chat, body):
        account = event["account"]
        watched = self.rule(account, chat, "sales").get("notify_on", ())
        matches = [name for name in signals(body) if name in watched] if watched else []
        owner = self.bot._settings_for(account).get("_owner_dm")
        if owner and matches and not self._excluded(account, chat, event=event):
            notice = (f"{account} · {chat} · {event['sender']} · {', '.join(matches)}. "
                      f"Pernyataan pelanggan, belum diverifikasi.\n“{body[:300]}”")
            await self.bot._deliver_text(account, owner, notice)
