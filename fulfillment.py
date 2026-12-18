"""Buy against one prepaid supplier account and reconcile each external effect."""
import asyncio
import base64
import time
from pathlib import Path
from datetime import datetime
from weakref import WeakValueDictionary

from .checkout import message_id


def selection(order):
    item = order["item"]
    return dict(order_id=order["id"],seller=item.get("supplier"),sku=item.get("sku"),
                variant=item.get("variant",""),quantity=order["quantity"],currency=order["currency"],
                funding="prepaid")


def matches(result, expected):
    return all(type(result.get(k)) is type(v) and result[k] == v for k,v in expected.items())


def quote_issue(order, current, quote):
    item, quantity = order["item"], order["quantity"]
    if (not matches(quote,selection(order)) or
            any(current.get(k)!=item.get(k) for k in ("supplier","sku","variant"))):
        return "selection_changed"
    if quote.get("status") == "out_of_stock" or current.get("availability") in {"sold","out_of_stock"}:
        return "out_of_stock"
    if (quote.get("status") != "ready" or not quote.get("quote_id")
            or any(type(quote.get(k)) is not int or quote[k]<0 for k in ("stock","balance","total"))):
        return "quote_unavailable"
    if quote["stock"] < quantity or (current.get("stock") is not None and current["stock"] < quantity):
        return "out_of_stock"
    if type(item.get("cost")) is not int or set(item.get("unverified_fields",())) & {"cost","fee"}:
        return "cost_unknown"
    if quote["total"] != quantity * (item["cost"] + (item.get("fee") or 0)):
        return "cost_changed"
    if quote["balance"] < quote["total"]:
        return "insufficient_balance"


class Fulfillment:
    def __init__(self, shop):
        self.shop, self.orders = shop, shop.orders
        self.service, self.products = shop.service, shop.customers.products
        self.locks = WeakValueDictionary()

    def lock(self, key):
        return self.locks.setdefault(key,asyncio.Lock())

    def allowed(self, order):
        account, chat = order["account"], order["chat"]
        store = self.shop.settings(account)
        if (order["store"].get("auto_buy") is not True or store.get("auto_buy") is not True
                or not self.service.is_active() or account in self.service.removing
                or self.service.ready.get(account,{}).get("status") != "connected"):
            return False
        bot = self.shop.bot
        if bot._resolve_chat(account,chat) != chat or bot.paused_until(account,chat) > bot._now():
            return False
        rule = self.shop.sales(account,chat)
        keys = rule.get("product_ids",[])
        if keys != ["*"] and order["product_id"] not in keys:
            return False
        event = dict(account=account,chat=chat,sender=chat,chat_type="dm",event="message",
                     id=order["message_id"],live=True,timestamp=bot._now())
        return bot._eligible(event,self.service.bot_settings(account))

    async def issue(self, order, code):
        account, oid = order["account"],order["id"]
        notified = dict(order.get("notified",{}))
        result = self.orders.update(account,oid,issue=code)
        owner = self.service.bot_settings(account).get("_owner_dm")
        messages = [(owner,code,f"{account} · {oid} · {code}"),
                    (order["chat"],"pending",f"Pembayaran pesanan {oid} sudah diterima. Pesanan masih perlu ditangani toko.")]
        for target, label, text in messages:
            if not target or notified.get(target)==label or not self.allowed(order):
                continue
            try:
                await self.shop.bot._deliver_text(account,target,text)
            except (OSError,RuntimeError,TimeoutError):
                continue
            notified[target] = label
            result = self.orders.update(account,oid,notified=notified)
        return result

    async def run(self, order):
        # Re-read inside each lock. Independent buyers never share a job or a delivery.
        account, oid = order["account"], order["id"]
        async with self.lock(("order",oid)):
            order = self.orders.get(account,oid)
            if not order or not order["paid"]:
                return order
            if order["state"] in {"paid","debit_unknown"}:
                if order["state"]=="paid" and not self.allowed(order):
                    return order
                storage = self.products.storage(account,order["product_id"])
                async with self.lock(("product",storage)):
                    async with self.shop.customers.sources.menu(order["store"].get("supplier_tool")):
                        order = await self.purchase(order)
            if order["state"] in {"purchased","delivery_pending","accepted"}:
                return await self.deliver(order)
            return order

    async def purchase(self, order):
        account, oid, key = order["account"],order["id"],order["product_id"]
        requested = selection(order)
        tool = order["store"].get("supplier_tool")
        if not tool or not requested["seller"] or not requested["sku"]:
            return await self.issue(order,"supplier_not_configured")
        if order["state"] == "debit_unknown":
            # Never repeat a debit on timeout, plugin restart or a duplicate payment.
            if tool != self.shop.settings(account).get("supplier_tool"):
                return order
            try:
                result = await self.shop.tool(tool,{**requested,"action":"status","idempotency_key":oid})
            except RuntimeError:
                return order
        else:
            if not self.allowed(order):
                return order
            if tool != self.shop.settings(account).get("supplier_tool"):
                return await self.issue(order,"supplier_changed")
            try:
                requested_at = int(time.time())
                quote = await self.shop.tool(tool,{**requested,"action":"quote"})
                checked = quote.get("checked_at",requested_at)
                if isinstance(checked,str):
                    stamp = datetime.fromisoformat(checked)
                    checked = stamp.timestamp() if stamp.tzinfo else None
                if type(checked) not in (int,float) or not requested_at<=checked<=time.time():
                    return await self.issue(order,"quote_unavailable")
            except (RuntimeError,ValueError,OverflowError):
                return await self.issue(order,"quote_unavailable")
            if not self.allowed(order) or tool != self.shop.settings(account).get("supplier_tool"):
                return order
            current = self.products.get(account,key)
            storage = self.products.storage(account,key)
            if type(current.get("stock")) is int:
                held = self.orders.reserved(storage)
                current["stock"] = max(0,current["stock"] - held)
            if issue := quote_issue(order,current,quote):
                return await self.issue(order,issue)
            order = self.orders.update(account,oid,state="debit_unknown",issue=None,
                quoted_total=quote["total"],stock_check=current.get("provenance",{}).get("stock"),
                storage=list(self.products.storage(account,key)))
            try:
                result = await self.shop.tool(tool,{**requested,"action":"purchase","quote_id":quote["quote_id"],
                                                    "total":quote["total"],"idempotency_key":oid})
            except RuntimeError:
                return order
        if (not matches(result,{**requested,"status":"purchased","total":order["quoted_total"]})
                or not isinstance(result.get("reference"),str) or not result["reference"].strip()):
            return order
        content = result.get("content")
        file = result.get("file_base64")
        if file:
            try:
                if not base64.b64decode(file,validate=True):
                    return order
            except (ValueError,TypeError):
                return order
        elif not isinstance(content,str) or not content.strip():
            return order
        # Persist the result, a single stock movement and the ad attribution together.
        with self.orders._edit(account,oid) as latest:
            if latest["state"] != "debit_unknown":
                return latest
            if not self.orders.claim_purchase(requested["seller"],result["reference"]):
                latest["issue"] = "supplier_receipt_conflict"
                return latest
            latest.update(state="purchased",supplier_reference=result["reference"],issue=None,
                          goods={k:result[k] for k in ("content","file_base64","filename")
                                 if isinstance(result.get(k),str)})
            self.products.consume(latest,result.get("remaining_stock"))
            if latest["source_id"]:
                self.service.db.execute("INSERT OR IGNORE INTO ad_events VALUES(?,?,?,?,?,?)",
                    (account,latest["chat"],latest["source_id"],"sale",oid,latest["chat"]))
        await self.service.cancel_sold_ads(account,key)
        return latest

    async def deliver(self, order):
        account, oid = order["account"], order["id"]
        identifier = order.get("delivery_id")
        if identifier:
            try:
                receipt = await self.service.bridge.call("send_result",account,
                    {"message_id":identifier,"check_missing":True})
            except (RuntimeError,OSError,TimeoutError):
                return order
            if not isinstance(receipt,dict) or receipt.get("message_id")!=identifier:
                return order
            if receipt.get("status")=="accepted":
                details = {"state":"accepted","accepted_at":order.get("accepted_at",time.time())}
                if receipt.get("delivered_at"):
                    details.update(state="delivered",delivered_at=receipt["delivered_at"])
                return self.orders.update(account,oid,**details)
            if order["state"]=="accepted" or receipt.get("status") not in {"rejected","missing"}:
                return order
        if not self.allowed(order):
            return order
        identifier = identifier or message_id()
        order = self.orders.update(account,oid,state="delivery_pending",delivery_id=identifier)
        goods = order["goods"]
        intro = order["store"].get("delivery_text") or order.get("delivery_intro") or f"Pesanan {oid}"
        text = intro + ("\n" + goods["content"] if goods.get("content") else "")
        try:
            if goods.get("file_base64"):
                status = await self.shop.send_file(order,identifier,text,base64.b64decode(goods["file_base64"]),
                    type="document",filename=Path(goods.get("filename") or "product").name)
            else:
                status = await self.shop.send(order,identifier,text)
        except (RuntimeError,OSError,TimeoutError):
            return order
        if status=="accepted":
            return self.orders.update(account,oid,state="accepted",accepted_at=time.time())
        return order
