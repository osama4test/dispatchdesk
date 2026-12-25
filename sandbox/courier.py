"""A stand-in courier API with real OAuth2 and switchable faults.

It exists so the integration can be broken on purpose and repaired, without a courier contract.
Faults: token_expired, rate_limit, server_error, late_error, schema_change
"""
import itertools
import secrets
import time

from fastapi import APIRouter, Form, Header, HTTPException, Request, Response

from api import config
from api.risk import CITIES

router = APIRouter()
tokens, shipments, by_key = {}, {}, {}
fault = {"mode": None, "left": 0}
counter = itertools.count(40000101)
calls = []
TOKEN_SECONDS = 3600


def take(mode):
    if fault["mode"] == mode and fault["left"] > 0:
        fault["left"] -= 1
        return True
    return False


def check_token(authorization):
    token = (authorization or "").removeprefix("Bearer ")
    if take("token_expired"):
        tokens.clear()
    if tokens.get(token, 0) < time.time():
        raise HTTPException(401, "access token expired")


@router.post("/faults")
async def set_fault(request: Request):
    if not config.DEMO_MODE:
        raise HTTPException(404)
    body = await request.json()
    fault.update(mode=body.get("mode"), left=int(body.get("times", 1)))
    calls.clear()
    return fault


@router.get("/calls")
def seen_calls():
    if not config.DEMO_MODE:
        raise HTTPException(404)
    return calls


@router.post("/oauth/token")
def token(response: Response, grant_type: str = Form(), client_id: str = Form(None),
          client_secret: str = Form(None), authorization: str = Header(None)):
    if authorization and authorization.startswith("Basic "):
        import base64
        client_id, _, client_secret = base64.b64decode(authorization[6:]).decode().partition(":")
    good = client_id == config.COURIER_CLIENT_ID and secrets.compare_digest(
        client_secret or "", config.get("COURIER_CLIENT_SECRET"))
    calls.append(f"POST /oauth/token {200 if good else 401}")
    if grant_type != "client_credentials" or not good:
        raise HTTPException(401, "invalid_client")
    value = secrets.token_urlsafe(24)
    tokens[value] = time.time() + TOKEN_SECONDS
    return {"access_token": value, "token_type": "Bearer", "expires_in": TOKEN_SECONDS}


@router.post("/shipments", status_code=201)
async def create(request: Request, authorization: str = Header(None), idempotency_key: str = Header(None)):
    try:
        check_token(authorization)
        if take("rate_limit"):
            raise HTTPException(429, "too many requests", headers={"Retry-After": "1"})
        if take("server_error"):
            raise HTTPException(503, "courier system is down")
        body = await request.json()
        missing = [f for f in ("reference", "consignee", "phone", "address", "city", "cod_amount") if body.get(f) in (None, "")]
        if missing:
            raise HTTPException(422, "missing fields: " + ", ".join(missing))
        if body["city"].strip().lower() not in CITIES:
            raise HTTPException(422, f"city not served: {body['city']}")
        if not idempotency_key:
            raise HTTPException(400, "Idempotency-Key header is required")
        known = by_key.get(idempotency_key)
        if known:
            shipment = shipments[known]
        else:
            number = f"SB{next(counter)}"
            shipment = {"tracking_number": number, "reference": body["reference"], "city": body["city"],
                        "cod_amount": body["cod_amount"], "status": "booked"}
            shipments[number] = shipment
            by_key[idempotency_key] = number
        if take("late_error"):  # the parcel was booked, but the reply is lost
            raise HTTPException(504, "gateway timeout")
        calls.append(f"POST /shipments 201{' (same parcel returned)' if known else ''}")
        if take("schema_change"):
            return {"data": {"trackingNumber": shipment["tracking_number"], "state": "booked"}}
        return shipment
    except HTTPException as e:
        calls.append(f"POST /shipments {e.status_code}")
        raise


@router.get("/shipments/{number}")
def read(number: str, authorization: str = Header(None)):
    check_token(authorization)
    if number not in shipments:
        raise HTTPException(404, "unknown tracking number")
    return shipments[number]


@router.post("/shipments/{number}/cancel")
def cancel(number: str, authorization: str = Header(None)):
    check_token(authorization)
    if number not in shipments:
        raise HTTPException(404, "unknown tracking number")
    shipments[number]["status"] = "cancelled"
    if number in by_key.values():
        by_key.pop(next(k for k, v in by_key.items() if v == number))
    return shipments[number]
