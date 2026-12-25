"""Anything that needs a person: approvals and incidents, plus the customer message texts."""
import logging

import httpx

from . import config, db

log = logging.getLogger("dispatchdesk")

TEMPLATES = {
    "confirm": "Hi {customer}, thanks for your order {id}: {items}, Rs {total:,.0f} to {address}, {city}. "
               "Please reply YES to confirm, or tell us what to change.",
    "reminder": "Hi {customer}, your order {id} is waiting for you. Reply YES and we'll send it out.",
    "booked": "Hi {customer}, order {id} is with the courier. Tracking number: {tracking}.",
    "cancelled": "Hi {customer}, order {id} has been cancelled. Nothing is due.",
    "kept": "Hi {customer}, we couldn't cancel order {id} at this stage. A colleague will message you with your options.",
}

HINTS = [
    ("401", "Courier login was refused. Check the client ID and secret in the n8n courier credential."),
    ("429", "Courier is limiting requests. Wait a minute, then replay."),
    ("422", "Courier rejected the order details. Correct the address or city, then replay."),
    ("tracking number", "Courier changed its reply format. Update the 'Check courier reply' step, then replay."),
    ("no booking arrived", "Replay it. If n8n was restarted around that time, nothing else is needed."),
    ("50", "Courier system is down. Replay when it is back. Replaying can't book a second parcel."),
]


def tell_staff(text):
    """Posts to Slack when a webhook is set. A failed alert never stops the order."""
    if not config.SLACK_WEBHOOK_URL:
        return
    try:
        httpx.post(config.SLACK_WEBHOOK_URL, json={"text": text}, timeout=5)
    except httpx.HTTPError as e:
        log.warning("Slack alert failed: %s", e.__class__.__name__)


def send(order, template):
    text = TEMPLATES[template].format(**{**order, "items": ", ".join(order["items"])})
    db.message(order["id"], order["phone"], text)
    return text


def approval(kind, ref, reason):
    """Opens an approval, or returns the one already open for the same thing."""
    new = db.run("INSERT OR IGNORE INTO approvals(kind, order_id, reason, created_at) VALUES(?,?,?,?)",
                 (kind, ref, reason, db.now()))
    found = db.one("SELECT * FROM approvals WHERE kind=? AND order_id=? AND status='pending'", (kind, ref))
    if new and found["id"] == new:
        tell_staff(f"Needs a decision: {kind.replace('_', ' ')} for {ref}. {reason}")
    return found


def incident(order_id, action, workflow, step, error):
    """Opens an incident. Repeats of the same open problem are counted, not duplicated."""
    error = str(error)[:500]
    old = db.one("SELECT * FROM incidents WHERE status='open' AND order_id IS ? AND workflow=? AND step=?",
                 (order_id, workflow, step))
    if old:
        db.run("UPDATE incidents SET seen=seen+1, error=? WHERE id=?", (error, old["id"]))
        return db.one("SELECT * FROM incidents WHERE id=?", (old["id"],))
    hint = next((h for key, h in HINTS if key in error), "Open the failed run in n8n and read the red step.")
    new = db.run("INSERT INTO incidents(order_id, action, workflow, step, error, hint, created_at) VALUES(?,?,?,?,?,?,?)",
                 (order_id, action, workflow, step, error, hint, db.now()))
    tell_staff(f"Automation problem{' on ' + order_id if order_id else ''}: {error} {hint}")
    return db.one("SELECT * FROM incidents WHERE id=?", (new,))
