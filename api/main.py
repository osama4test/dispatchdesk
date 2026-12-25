"""DispatchDesk operations API. n8n decides the order of steps, this service holds the rules and data."""
import json
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from agent import loop
from sandbox import courier as sandbox

from . import auth, config, courier, db, desk, risk
from .auth import staff


@asynccontextmanager
async def lifespan(_):
    config.check()
    db.init()
    yield


app = FastAPI(title="DispatchDesk", lifespan=lifespan)
if config.DEMO_MODE:
    app.include_router(sandbox.router, prefix="/sandbox/courier")


def need(order_id):
    order = db.order(order_id)
    if not order:
        raise HTTPException(404, f"no order {order_id}")
    return order


# ---------- new orders ----------

def read_shopify(p):
    ship = p.get("shipping_address") or {}
    paid = p.get("financial_status") == "paid"
    return {
        "id": f"DD-{p['order_number']}",
        "customer": ship.get("name") or "there",
        "phone": ship.get("phone") or p.get("phone") or "",
        "address": " ".join(x for x in (ship.get("address1"), ship.get("address2")) if x).strip(),
        "city": (ship.get("city") or "").strip(),
        "items": [f"{i['quantity']} x {i['title']}" for i in p["line_items"]],
        "skus": sorted(i.get("sku") or i["title"] for i in p["line_items"]),
        "total": float(p["total_price"]),
        "payment": "prepaid" if paid else "cod",
    }


@app.post("/intake/shopify")
async def intake(request: Request, _=Depends(staff), x_shopify_hmac_sha256: str = Header(""),
                 x_shopify_webhook_id: str = Header("")):
    raw = await request.body()
    if not auth.shopify_signature_ok(raw, x_shopify_hmac_sha256):
        raise HTTPException(401, "signature does not match")
    try:
        order = read_shopify(json.loads(raw))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise HTTPException(422, f"order could not be read: {e!r}")
    event = x_shopify_webhook_id or order["id"]
    phone = risk.clean_phone(order["phone"])
    order["phone"] = phone or order["phone"]

    with db.connect() as con:  # one transaction, so a crash can't mark an order as seen without saving it
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM events WHERE id=?", (event,)).fetchone() or \
           con.execute("SELECT 1 FROM orders WHERE id=?", (order["id"],)).fetchone():
            return {"decision": "duplicate", "order_id": order["id"]}

        def count(status):
            return con.execute("SELECT COUNT(*) FROM orders WHERE phone=? AND status=?", (order["phone"], status)).fetchone()[0]
        states = ",".join(f"'{s}'" for s in db.OPEN_STATES)
        twin = con.execute(f"SELECT id FROM orders WHERE phone=? AND skus=? AND created_at>? AND status IN ({states})",
                           (order["phone"], json.dumps(order["skus"]), db.ago(hours=24))).fetchone()
        decision, points, reasons = risk.score(order, count("refused"), count("delivered"), twin and twin["id"])
        status = {"auto_book": "ready_to_book", "confirm": "awaiting_confirmation", "hold": "on_hold"}[decision]
        con.execute("INSERT INTO events VALUES(?,?)", (event, db.now()))
        con.execute("INSERT INTO orders(id, customer, phone, address, city, items, skus, total, payment, status, risk_score,"
                    " risk_reasons, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (order["id"], order["customer"], order["phone"], order["address"], order["city"], json.dumps(order["items"]),
                     json.dumps(order["skus"]), order["total"], order["payment"], status, points, json.dumps(reasons),
                     db.now(), db.now()))
    return {"decision": decision, "order_id": order["id"], "risk_score": points, "reasons": reasons}


# ---------- order steps called by n8n ----------

@app.get("/orders/{order_id}")
def get_order(order_id: str, _=Depends(staff)):
    return need(order_id)


class Booked(BaseModel):
    tracking_number: str = Field(min_length=4)


@app.post("/orders/{order_id}/booked")
def booked(order_id: str, body: Booked, _=Depends(staff)):
    order = need(order_id)
    if order["status"] == "cancelled":  # cancelled while the booking was on its way
        courier.client.cancel(body.tracking_number)
        return {"status": "cancelled", "note": "parcel cancelled again, because the order was cancelled first"}
    if order["tracking"] == body.tracking_number:
        return {"status": order["status"], "note": "already saved"}
    db.set_status(order_id, "booked", tracking=body.tracking_number)
    db.run("UPDATE incidents SET status='fixed', closed_at=? WHERE order_id=? AND action='book' AND status='open'", (db.now(), order_id))
    desk.send(need(order_id), "booked")
    return {"status": "booked"}


class Reason(BaseModel):
    reason: str


@app.post("/orders/{order_id}/hold")
def hold(order_id: str, body: Reason, _=Depends(staff)):
    need(order_id)
    db.set_status(order_id, "on_hold")
    return desk.approval("order_hold", order_id, body.reason)


@app.post("/orders/{order_id}/close")
def close(order_id: str, _=Depends(staff)):
    order = need(order_id)
    if order["status"] == "cancelled":
        return {"status": "cancelled", "note": "already cancelled"}
    if order["tracking"]:
        try:
            courier.client.cancel(order["tracking"])
        except courier.CourierError as e:
            raise HTTPException(502, str(e))
    db.set_status(order_id, "cancelled")
    db.run("UPDATE incidents SET status='fixed', closed_at=? WHERE order_id=? AND status='open'", (db.now(), order_id))
    db.run("UPDATE approvals SET status='closed', decided_at=? WHERE order_id=? AND status='pending'", (db.now(), order_id))
    desk.send(order, "cancelled")
    return {"status": "cancelled"}


class Message(BaseModel):
    order_id: str
    template: str


@app.post("/messages")
def send_message(body: Message, _=Depends(staff)):
    if body.template not in desk.TEMPLATES:
        raise HTTPException(422, f"unknown template {body.template}")
    order = need(body.order_id)
    if body.template == "reminder":
        db.set_status(order["id"], order["status"], reminders=order["reminders"] + 1)
    return {"sent": desk.send(order, body.template)}


@app.get("/followups")
def followups(quiet_minutes: int = 240, stuck_minutes: int = 15, _=Depends(staff)):
    """Unanswered orders get two reminders, then go to staff. Orders that should have been booked by now are reported."""
    found = db.rows("SELECT id, reminders FROM orders WHERE status='awaiting_confirmation' AND updated_at<=? ORDER BY updated_at LIMIT 100",
                    (db.ago(minutes=quiet_minutes),))
    todo = [{"order_id": o["id"], "action": "remind" if o["reminders"] < 2 else "hold"} for o in found]
    stuck = db.rows("SELECT id FROM orders WHERE status='ready_to_book' AND updated_at<=? AND id NOT IN "
                    "(SELECT order_id FROM incidents WHERE status='open' AND order_id IS NOT NULL) LIMIT 100",
                    (db.ago(minutes=stuck_minutes),))
    return {"orders": todo + [{"order_id": o["id"], "action": "stuck"} for o in stuck]}


class CourierUpdate(BaseModel):
    tracking_number: str
    status: str


@app.post("/courier/status")
def courier_status(body: CourierUpdate, _=Depends(staff)):
    """Delivery updates, sent here by the Make scenario."""
    if body.status not in ("out_for_delivery", "delivered", "refused", "delivery_failed"):
        raise HTTPException(422, f"unknown status {body.status}")
    order = db.one("SELECT id, status FROM orders WHERE tracking=?", (body.tracking_number,))
    if not order:
        raise HTTPException(404, "unknown tracking number")
    if order["status"] in ("delivered", "refused", "cancelled"):
        return {"order_id": order["id"], "status": order["status"], "note": "already finished, update ignored"}
    db.set_status(order["id"], body.status)
    if body.status == "delivery_failed":
        desk.approval("delivery_failed", order["id"], "Courier could not deliver. Call the customer and agree a new time.")
    return {"order_id": order["id"], "status": body.status}


# ---------- customer messages ----------

class Incoming(BaseModel):
    phone: str
    message: str = Field(min_length=1, max_length=2000)


@app.post("/agent/run")
def agent_run(body: Incoming, _=Depends(staff)):
    phone = risk.clean_phone(body.phone)
    if not phone:
        raise HTTPException(422, "phone is not a valid mobile number")
    db.message(None, phone, body.message, "in")
    result = loop.run(phone, body.message)
    db.message(None, phone, result["reply"])
    return result


# ---------- approvals and incidents ----------

def tell_n8n(event):
    try:
        r = httpx.post(config.N8N_URL + "/webhook/operator-action", json=event, timeout=30,
                       headers={"X-Ops-Key": config.get("OPS_API_KEY")})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise HTTPException(502, f"n8n did not accept the action, so nothing was changed ({e.__class__.__name__})")


@app.get("/approvals")
def approvals(status: str = "pending", _=Depends(staff)):
    return db.rows("SELECT * FROM approvals WHERE status=? ORDER BY id DESC LIMIT 100", (status,))


class Decision(BaseModel):
    approve: bool


@app.post("/approvals/{approval_id}/decide")
def decide(approval_id: int, body: Decision, who=Depends(staff)):
    verdict = "approved" if body.approve else "rejected"
    won = db.run("UPDATE approvals SET status=?, decided_by=?, decided_at=? WHERE id=? AND status='pending'",
                 (verdict, who, db.now(), approval_id))
    if not won:
        raise HTTPException(409, "already decided, or not found")
    a = db.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
    step = {("order_hold", True): "book", ("order_hold", False): "close",
            ("cancellation", True): "close", ("cancellation", False): "keep"}.get((a["kind"], body.approve), "none")
    before = db.order(a["order_id"])
    if step == "book":
        db.set_status(a["order_id"], "ready_to_book")
    if step != "none":
        try:
            tell_n8n({"next": step, "order_id": a["order_id"], "source": f"approval {approval_id}"})
        except HTTPException:
            db.run("UPDATE approvals SET status='pending', decided_by=NULL, decided_at=NULL WHERE id=?", (approval_id,))
            if step == "book":
                db.set_status(a["order_id"], before["status"])
            raise
    return {"id": approval_id, "status": verdict, "next": step}


class Incident(BaseModel):
    order_id: str | None = None
    action: str = ""
    workflow: str
    step: str
    error: str


@app.post("/incidents")
def open_incident(body: Incident, _=Depends(staff)):
    i = desk.incident(body.order_id, body.action, body.workflow, body.step, body.error)
    # Never answer n8n with a field named "error". A node set to retry reads that as a failure and calls again.
    return {"id": i["id"], "seen": i["seen"], "hint": i["hint"]}


@app.get("/incidents")
def incidents(status: str = "open", _=Depends(staff)):
    return db.rows("SELECT * FROM incidents WHERE status=? ORDER BY id DESC LIMIT 100", (status,))


@app.post("/incidents/{incident_id}/replay")
def replay(incident_id: int, who=Depends(staff)):
    i = db.one("SELECT * FROM incidents WHERE id=? AND status='open'", (incident_id,))
    if not i:
        raise HTTPException(404, "no open incident with that number")
    if i["action"] not in ("book", "close"):
        raise HTTPException(409, "this one has to be fixed in n8n, then dismissed here")
    if i["action"] == "book" and need(i["order_id"])["status"] != "ready_to_book":
        raise HTTPException(409, f"{i['order_id']} is no longer waiting to be booked")
    tell_n8n({"next": i["action"], "order_id": i["order_id"], "source": f"replay of incident {incident_id}"})
    return {"id": incident_id, "replayed_by": who}


@app.post("/incidents/{incident_id}/dismiss")
def dismiss(incident_id: int, _=Depends(staff)):
    if not db.run("UPDATE incidents SET status='dismissed', closed_at=? WHERE id=? AND status='open'", (db.now(), incident_id)):
        raise HTTPException(404, "no open incident with that number")
    return {"id": incident_id, "status": "dismissed"}


@app.get("/summary")
def summary(_=Depends(staff)):
    return {
        "orders": db.rows("SELECT id, customer, status, total, payment, risk_score, risk_reasons, tracking FROM orders ORDER BY created_at DESC, id DESC LIMIT 200"),
        "messages": db.rows("SELECT * FROM messages ORDER BY id DESC LIMIT 200"),
        "agent_runs": db.rows("SELECT * FROM agent_runs ORDER BY id DESC LIMIT 100"),
        "approvals": db.rows("SELECT * FROM approvals ORDER BY id DESC LIMIT 100"),
        "incidents": db.rows("SELECT * FROM incidents ORDER BY id DESC LIMIT 100"),
    }


# ---------- staff page ----------

PAGES = Path(__file__).parent / "pages"


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def home():
    return (PAGES / "desk.html").read_text(encoding="utf-8")


@app.post("/login")
def login(passcode: str = Form()):
    if not auth.same(passcode, config.get("OPERATOR_PASSCODE")):
        return RedirectResponse("/?wrong=1", 303)
    r = RedirectResponse("/", 303)
    r.set_cookie("desk", auth.cookie(), httponly=True, samesite="strict", secure=not config.DEMO_MODE, max_age=8 * 3600)
    return r


# ---------- OAuth2 server for Zapier ----------

def check_client(client_id, redirect_uri):
    if client_id != config.ZAPIER_CLIENT_ID or not redirect_uri.startswith(config.ZAPIER_REDIRECT_PREFIX):
        raise HTTPException(400, "unknown client or redirect address")


@app.get("/oauth/authorize", response_class=HTMLResponse)
def authorize_form(client_id: str, redirect_uri: str, state: str = "", response_type: str = "code"):
    check_client(client_id, redirect_uri)
    return (PAGES / "authorize.html").read_text(encoding="utf-8")


@app.post("/oauth/authorize")
def authorize(client_id: str, redirect_uri: str, state: str = "", passcode: str = Form()):
    check_client(client_id, redirect_uri)
    if not auth.same(passcode, config.get("OPERATOR_PASSCODE")):
        raise HTTPException(401, "wrong passcode")
    code = auth.issue("code", 300)
    return RedirectResponse(redirect_uri + "?" + urlencode({"code": code, "state": state}), 303)


@app.post("/oauth/token")
def oauth_token(grant_type: str = Form(), client_id: str = Form(), client_secret: str = Form(),
                code: str = Form(""), refresh_token: str = Form("")):
    if client_id != config.ZAPIER_CLIENT_ID or not auth.same(client_secret, config.get("ZAPIER_CLIENT_SECRET")):
        raise HTTPException(401, "invalid_client")
    ok = (grant_type == "authorization_code" and auth.spend(code, "code")) or \
         (grant_type == "refresh_token" and auth.spend(refresh_token, "refresh"))
    if not ok:
        raise HTTPException(400, "invalid_grant")
    return {"access_token": auth.issue("access", 3600), "refresh_token": auth.issue("refresh", 90 * 86400),
            "token_type": "Bearer", "expires_in": 3600}
