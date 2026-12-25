import base64
import hashlib
import hmac
import json
import threading

import pytest
from conftest import ship
from fastapi.testclient import TestClient

from api import config, courier, db, main
from sandbox import courier as sandbox


def payload(number=1001, **kw):
    return {"order_number": number, "financial_status": "pending", "total_price": "3499.00",
            "shipping_address": {"name": "Ayesha", "phone": "0300 0000001", "address1": "House 12, Street 4", "city": "Karachi"},
            "line_items": [{"title": "Earbuds", "quantity": 1, "sku": "EB1"}]} | kw


def post(api, body, event="wh-1", sig=None):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    good = base64.b64encode(hmac.new(config.get("SHOPIFY_WEBHOOK_SECRET").encode(), raw, hashlib.sha256).digest()).decode()
    return api.post("/intake/shopify", content=raw, headers={"X-Shopify-Hmac-Sha256": good if sig is None else sig, "X-Shopify-Webhook-Id": event})


def test_order_is_saved_with_its_reasons(api):
    assert post(api, payload()).json()["decision"] == "confirm"
    saved = api.get("/orders/DD-1001").json()
    assert saved["phone"] == "+923000000001" and saved["status"] == "awaiting_confirmation" and saved["risk_reasons"]


@pytest.mark.parametrize("sig", ["", "wrong", "é"])
def test_bad_signature_is_refused(api, sig):
    r = api.post("/intake/shopify", content=b"{}", headers={"X-Shopify-Hmac-Sha256": sig.encode("latin1")})
    assert r.status_code == 401


def test_same_webhook_twice_makes_one_order(api):
    post(api, payload())
    assert post(api, payload()).json()["decision"] == "duplicate"
    assert post(api, payload(), event="wh-2").json()["decision"] == "duplicate"


def test_twenty_copies_at_once_make_one_order(api):
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(post(api, payload()).json()["decision"])) for _ in range(20)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert sorted(seen) == ["confirm"] + ["duplicate"] * 19


def test_customer_ordering_the_same_thing_twice_is_held(api):
    post(api, payload())
    r = post(api, payload(1002), event="wh-2").json()
    assert r["decision"] == "hold" and "DD-1001" in r["reasons"][0]


def test_customer_who_refused_two_parcels_is_held(api, add):
    add("DD-1", status="refused"), add("DD-2", status="refused")
    assert post(api, payload()).json()["decision"] == "hold"


@pytest.mark.parametrize("body", [b"not json", b"[]", {"order_number": 5}, payload(total_price="free")])
def test_unreadable_order_gives_422(api, body):
    assert post(api, body).status_code == 422


def test_order_without_shipping_address_is_held_not_lost(api):
    assert post(api, payload(shipping_address=None)).json()["decision"] == "hold"


@pytest.mark.parametrize("method, path", [
    ("GET", "/orders/DD-1"), ("GET", "/summary"), ("POST", "/agent/run"), ("POST", "/approvals/1/decide"),
    ("POST", "/incidents/1/replay"), ("POST", "/courier/status"), ("GET", "/followups"), ("POST", "/intake/shopify")])
def test_nothing_works_without_signing_in(api, method, path):
    assert TestClient(main.app).request(method, path, json={}).status_code == 401


def test_staff_can_sign_in(api):
    c = TestClient(main.app)
    c.post("/login", data={"passcode": "nope"})
    assert c.get("/summary").status_code == 401
    c.post("/login", data={"passcode": config.get("OPERATOR_PASSCODE")})
    assert c.get("/summary").status_code == 200
    c.cookies.clear()
    c.cookies.set("desk", "9999999999.forged")
    assert c.get("/summary").status_code == 401


def test_booking_twice_saves_once(api, add):
    add(status="ready_to_book")
    for _ in range(2):
        assert api.post("/orders/DD-1/booked", json={"tracking_number": "SB40000001"}).json()["status"] == "booked"
    assert len(db.rows("SELECT * FROM messages")) == 1


def test_order_cancelled_during_booking_frees_the_parcel(api, add):
    add(status="cancelled")
    ship()
    assert api.post("/orders/DD-1/booked", json={"tracking_number": "SB40000001"}).json()["status"] == "cancelled"
    assert sandbox.shipments["SB40000001"]["status"] == "cancelled"


def test_cancelling_a_booked_order_cancels_the_parcel(api, add):
    add(status="booked", tracking=ship())
    assert api.post("/orders/DD-1/close").json()["status"] == "cancelled"
    assert sandbox.shipments["SB40000001"]["status"] == "cancelled"


def test_order_stays_open_when_the_courier_cannot_cancel(api, add, monkeypatch):
    add(status="booked", tracking="SB99999999")
    assert api.post("/orders/DD-1/close").status_code == 502
    assert db.order("DD-1")["status"] == "booked"


@pytest.mark.parametrize("kind, approve, step, status", [
    ("order_hold", True, "book", "ready_to_book"), ("order_hold", False, "close", "on_hold"),
    ("cancellation", True, "close", "on_hold"), ("cancellation", False, "keep", "on_hold")])
def test_decisions_reach_n8n(api, add, kind, approve, step, status):
    add(status="on_hold")
    from api import desk
    a = desk.approval(kind, "DD-1", "why")
    assert api.post(f"/approvals/{a['id']}/decide", json={"approve": approve}).json()["next"] == step
    assert api.sent[0]["next"] == step and db.order("DD-1")["status"] == status
    assert api.post(f"/approvals/{a['id']}/decide", json={"approve": approve}).status_code == 409


def test_decision_is_undone_when_n8n_is_down(api, add, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(config, "N8N_URL", "http://127.0.0.1:9")
    add(status="on_hold")
    from api import desk
    a = desk.approval("order_hold", "DD-1", "why")
    assert api.post(f"/approvals/{a['id']}/decide", json={"approve": True}).status_code == 502
    assert db.order("DD-1")["status"] == "on_hold" and len(api.get("/approvals").json()) == 1


def test_repeat_failures_count_on_one_incident(api, add):
    add(status="ready_to_book")
    body = {"order_id": "DD-1", "action": "book", "workflow": "02", "step": "Book", "error": "503 - down"}
    api.post("/incidents", json=body)
    assert api.post("/incidents", json=body).json()["seen"] == 2
    [i] = api.get("/incidents").json()
    assert "Replay when it is back" in i["hint"]
    api.post(f"/incidents/{i['id']}/replay")
    assert api.sent == [{"next": "book", "order_id": "DD-1", "source": f"replay of incident {i['id']}"}]
    api.post("/orders/DD-1/booked", json={"tracking_number": "SB40000001"})
    assert api.get("/incidents").json() == []


def test_incidents_without_an_order_are_counted_too(api):
    body = {"workflow": "03", "step": "Agent", "error": "x"}
    api.post("/incidents", json=body)
    again = api.post("/incidents", json=body).json()
    assert again["seen"] == 2 and "error" not in again  # see docs/debugging-notes.md, case 1


def test_cannot_replay_a_cancelled_order(api, add):
    add(status="cancelled")
    i = api.post("/incidents", json={"order_id": "DD-1", "action": "book", "workflow": "02", "step": "Book", "error": "x"}).json()
    assert api.post(f"/incidents/{i['id']}/replay").status_code == 409


def test_followups_remind_twice_then_hold(api, add):
    add(updated_at=db.ago(hours=5))
    for action in ("remind", "remind", "hold"):
        db.run("UPDATE orders SET updated_at=?", (db.ago(hours=5),))
        assert api.get("/followups").json()["orders"] == [{"order_id": "DD-1", "action": action}]
        if action == "remind":
            api.post("/messages", json={"order_id": "DD-1", "template": "reminder"})
            assert api.get("/followups").json()["orders"] == []


def test_delivery_updates(api, add):
    add(status="booked", tracking="SB40000001")
    send = lambda s: api.post("/courier/status", json={"tracking_number": "SB40000001", "status": s})  # noqa: E731
    assert send("delivery_failed").json()["status"] == "delivery_failed"
    assert api.get("/approvals").json()[0]["kind"] == "delivery_failed"
    send("delivered")
    assert send("refused").json()["status"] == "delivered"  # late news can't reopen a finished order
    assert send("lost in space").status_code == 422


def test_courier_client_logs_in_again_when_the_token_dies(api):
    ship()
    courier.client.track("SB40000001")
    api.post("/sandbox/courier/faults", json={"mode": "token_expired"})
    assert courier.client.track("SB40000001")["status"] == "booked"


def test_zapier_oauth(api):
    back = config.ZAPIER_REDIRECT_PREFIX + "App1/"
    q = {"client_id": "zapier", "redirect_uri": back, "state": "s1"}
    assert api.get("/oauth/authorize", params=q | {"redirect_uri": "https://evil.example/"}).status_code == 400
    assert api.post("/oauth/authorize", params=q, data={"passcode": "no"}).status_code == 401
    where = api.post("/oauth/authorize", params=q, data={"passcode": config.get("OPERATOR_PASSCODE")}, follow_redirects=False).headers["location"]
    assert where.startswith(back) and "state=s1" in where
    code = where.split("code=")[1].split("&")[0]
    form = {"client_id": "zapier", "client_secret": config.get("ZAPIER_CLIENT_SECRET"), "grant_type": "authorization_code", "code": code}
    t = api.post("/oauth/token", data=form).json()
    assert api.post("/oauth/token", data=form).status_code == 400  # a code works once
    outside = TestClient(main.app, headers={"Authorization": f"Bearer {t['access_token']}"})
    assert outside.get("/approvals").status_code == 200
    new = api.post("/oauth/token", data=form | {"grant_type": "refresh_token", "refresh_token": t["refresh_token"]}).json()
    assert new["access_token"] != t["access_token"]
    db.run("UPDATE oauth SET expires_at=?", (db.ago(hours=1),))
    assert outside.get("/approvals").status_code == 401


def test_demo_secrets_are_refused_in_production(monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", False)
    with pytest.raises(RuntimeError, match="OPS_API_KEY"):
        config.check()


def test_orders_that_never_got_booked_are_reported_once(api, add):
    add(status="ready_to_book", updated_at=db.ago(minutes=20))
    assert api.get("/followups").json()["orders"] == [{"order_id": "DD-1", "action": "stuck"}]
    api.post("/incidents", json={"order_id": "DD-1", "action": "book", "workflow": "05", "step": "x", "error": "x"})
    assert api.get("/followups").json()["orders"] == []
