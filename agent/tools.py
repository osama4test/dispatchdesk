"""What the agent is allowed to do.

The safety rules live here, in code, not in the prompt. A tool only ever sees orders that
belong to the phone number the message came from, and nothing irreversible runs without a person.
"""
from agent import policies
from api import db, desk
from api.courier import CourierError


class ToolError(Exception):
    """Sent back to the model as an observation so it can try something else."""


def _schema(name, description, **props):
    return {"name": name, "description": description, "parameters": {
        "type": "object", "properties": {k: {"type": "string", "description": v} for k, v in props.items()},
        "required": list(props), "additionalProperties": False}}


SCHEMAS = [
    _schema("find_orders", "List this customer's recent orders. Call this first for any question about an order."),
    _schema("track_shipment", "Get live courier status for a booked order.", order_id="Order number, for example DD-1001"),
    _schema("confirm_order", "Confirm an order that is awaiting confirmation. Only when the customer clearly agrees.",
            order_id="Order number"),
    _schema("update_address", "Change the delivery address of an order that has not been booked yet.",
            order_id="Order number", address="Full street address", city="City"),
    _schema("request_cancellation", "Ask a staff member to cancel an order. This does not cancel it.",
            order_id="Order number", reason="Why the customer wants to cancel"),
    _schema("search_policy", "Look up delivery, returns, payment or warranty policy.", query="What to look up"),
    _schema("escalate_to_human", "Hand the chat to a staff member when you can't help or the customer is upset.",
            reason="One line for the staff member"),
]


class Toolbox:
    def __init__(self, phone, courier):
        self.phone, self.courier = phone, courier
        self.actions, self.escalated = [], False

    def run(self, name, args):
        schema = next((s for s in SCHEMAS if s["name"] == name), None)
        if not schema:
            raise ToolError(f"There is no tool called {name}.")
        want = schema["parameters"]["required"]
        if not isinstance(args, dict) or set(args) != set(want) or not all(isinstance(v, str) and v.strip() for v in args.values()):
            raise ToolError(f"{name} needs exactly these text fields: {', '.join(want) or 'none'}.")
        return getattr(self, name)(**args)

    def _own(self, order_id):
        order = db.order(order_id.strip().upper().lstrip("#"))
        if not order or order["phone"] != self.phone:
            raise ToolError("No order with that number belongs to this customer.")
        return order

    def find_orders(self):
        found = db.rows("SELECT id FROM orders WHERE phone=? ORDER BY created_at DESC LIMIT 5", (self.phone,))
        keep = ("id", "status", "items", "total", "payment", "address", "city", "tracking")
        return [{k: db.order(r["id"])[k] for k in keep} for r in found]

    def track_shipment(self, order_id):
        order = self._own(order_id)
        if not order["tracking"]:
            return {"order_id": order["id"], "status": order["status"], "note": "Not with the courier yet."}
        try:
            live = self.courier.track(order["tracking"])
        except CourierError as e:
            raise ToolError(f"Live tracking failed ({e}). Last known status: {order['status']}.") from e
        # Our own status can be ahead of the courier's, because delivery updates are pushed to us.
        status = order["status"] if order["status"] != "booked" else live["status"]
        return {"order_id": order["id"], "tracking": order["tracking"], "status": status}

    def confirm_order(self, order_id):
        order = self._own(order_id)
        if order["status"] != "awaiting_confirmation":
            raise ToolError(f"{order['id']} is {order['status']}, so it can't be confirmed here.")
        db.set_status(order["id"], "ready_to_book")
        self.actions.append({"type": "book_courier", "order_id": order["id"]})
        return {"order_id": order["id"], "status": "confirmed, courier booking started"}

    def update_address(self, order_id, address, city):
        order = self._own(order_id)
        if order["status"] not in ("awaiting_confirmation", "on_hold"):
            raise ToolError(f"{order['id']} is {order['status']}, so the address can't be changed here.")
        db.set_status(order["id"], order["status"], address=address.strip(), city=city.strip())
        return {"order_id": order["id"], "address": address.strip(), "city": city.strip()}

    def request_cancellation(self, order_id, reason):
        order = self._own(order_id)
        if order["status"] not in db.OPEN_STATES:
            raise ToolError(f"{order['id']} is already {order['status']}.")
        desk.approval("cancellation", order["id"], reason[:300])
        return {"order_id": order["id"], "status": "cancellation request sent to staff, not cancelled yet"}

    def search_policy(self, query):
        found = policies.search(query)
        if not found:
            raise ToolError("No policy covers that. Escalate instead of guessing.")
        return found

    def escalate_to_human(self, reason):
        self.escalated = True
        desk.approval("customer_chat", f"chat {self.phone}", reason[:300])
        return {"status": "handed to staff"}
