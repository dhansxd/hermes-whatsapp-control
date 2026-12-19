"""Reconcile owner-directed writes independently of payment, purchasing and delivery."""
import asyncio
import json

from . import dyra


def _confirmed(value, oid, status, stock):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return False
    if isinstance(value, list):
        return any(_confirmed(row, oid, status, stock) for row in value)
    if not isinstance(value, dict):
        return False
    if value.get("order_id") == oid:
        if "status" in value:
            return value["status"] == status
        return status == "applied" and stock is not None and value.get("stock") == stock
    return any(_confirmed(row, oid, status, stock) for row in value.values() if isinstance(row,(list,dict)))


class Inventory:
    def __init__(self, shop):
        self.shop = shop
        self.lock = asyncio.Lock()

    async def due(self, account=None, oid=None):
        if self.lock.locked():
            return
        async with self.lock:
            db = self.shop.service.db
            rows = db.execute("""
                SELECT data FROM sales_orders
                WHERE json_extract(data,'$.update_state') IN ('pending','unknown')
                ORDER BY json_extract(data,'$.debit_number'), rowid""").fetchall()
            waiting = set()
            for row, in rows:
                order = json.loads(row)
                key = tuple(order.get("storage") or (order["account"],order["product_id"]))
                if key in waiting:
                    continue
                waiting.add(key)
                if oid and (order["account"], order["id"]) != (account, oid):
                    continue
                if await self._sync(order):
                    waiting.remove(key)

    async def _sync(self, order):
        account, oid = order["account"], order["id"]
        service = self.shop.service
        if not service.is_active() or account in service.removing or not self.shop.settings(account):
            return
        item = order["item"]
        rule = item.get("on_sale", order["store"].get("on_sale"))
        if not isinstance(rule, dict) or not order["paid"]:
            return
        when = rule.get("when", "purchased")
        reached = {"paid"}
        if order["state"] in ("purchased", "delivery_pending", "accepted", "delivered"):
            reached.add("purchased")
        if order["state"] in ("accepted", "delivered"):
            reached.add("accepted")
        if order["state"] == "delivered":
            reached.add("delivered")
        if when not in reached:
            return
        current = self.shop.customers.products.get(account,order["product_id"])
        if item.get("_discovered"):
            current = item
        stock = current.get("provenance", {}).get("stock", {})
        replaced = any(current.get(k) != item.get(k) for k in ("sku","variant","supplier"))
        edited = stock.get("source") == "owner" and stock != order.get("stock_check",item.get("provenance",{}).get("stock"))
        if (not current or replaced or edited
                or rule != current.get("on_sale", self.shop.settings(account).get("on_sale"))):
            self.shop.orders.update(account,oid,update_state="rule_changed")
            return
        operation = "apply" if order["update_state"] == "pending" else "check"
        payload = {
            "order_id":oid, "operation":operation, "event":when, "quantity":order["quantity"],
            "product_id":order["product_id"], "account":account,
            "product":{k:item[k] for k in ("name","sku","variant") if k in item},
            "stock":order.get("updated_stock"), "rule":rule,
        }
        contract = (
            "Only perform the requested data update. Check the destination for this order first. "
            "Use order_id as the idempotency key. Never repeat an applied change or subtract from the "
            "provided post-sale count. If operation is check, read only. Never replace newer edits. "
            "Verify at the destination using a tool returning order_id and status applied, not_applied "
            "or unknown. Return those fields. "
            "Never buy, release goods, message customers or process payments."
        )
        # A timeout or restart after this point only permits reconciliation.
        self.shop.orders.update(account,oid,update_state="unknown")
        token = object()
        service.active_plans[token] = {account}
        try:
            data, evidence = await asyncio.to_thread(
                dyra.request, self.shop.customers.sources.home, "update", payload, contract,
                toolsets=rule.get("toolsets"))
        except (dyra.AgentUnavailable, TimeoutError, OSError):
            return
        finally:
            service.active_plans.pop(token, None)
        if (data.get("order_id") != oid or data.get("error")
                or not any(_confirmed(value, oid, data.get("status"), payload["stock"]) for value in evidence)):
            return
        if data.get("status") == "applied":
            self.shop.orders.update(account,oid,update_state="applied")
            return True
        if operation == "check" and data.get("status") == "not_applied":
            self.shop.orders.update(account,oid,update_state="pending")
