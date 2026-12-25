"""Who may call the API: n8n and Make (API key), Zapier (OAuth2 token), staff (login cookie)."""
import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request

from . import config, db


def same(a, b):
    return hmac.compare_digest((a or "").encode(), (b or "").encode())


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def issue(kind, seconds):
    """Stores only a hash, so a leaked database holds no usable tokens."""
    value = secrets.token_urlsafe(32)
    db.run("INSERT INTO oauth(token, kind, expires_at) VALUES(?,?,?)", (digest(value), kind, db.ago(seconds=-seconds)))
    return value


def valid(value, kind):
    return bool(db.one("SELECT 1 FROM oauth WHERE token=? AND kind=? AND expires_at>?", (digest(value), kind, db.now())))


def spend(value, kind):
    """Uses up a one-time code or refresh token."""
    return db.run("DELETE FROM oauth WHERE token=? AND kind=? AND expires_at>?", (digest(value), kind, db.now())) == 1


def cookie(expires=None):
    expires = expires or str(int(time.time()) + 8 * 3600)
    sig = hmac.new(config.get("OPS_API_KEY").encode(), expires.encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def staff(request: Request):
    """Returns who is calling, or refuses."""
    if same(request.headers.get("x-ops-key"), config.get("OPS_API_KEY")):
        return "automation"
    bearer = request.headers.get("authorization", "")
    if bearer.startswith("Bearer ") and valid(bearer[7:], "access"):
        return "zapier"
    seen = request.cookies.get("desk", "")
    expires = seen.partition(".")[0]
    if expires.isdigit() and int(expires) > time.time() and same(seen, cookie(expires)):
        return "staff"
    raise HTTPException(401, "not signed in")


def shopify_signature_ok(raw, header):
    import base64
    want = base64.b64encode(hmac.new(config.get("SHOPIFY_WEBHOOK_SECRET").encode(), raw, hashlib.sha256).digest()).decode()
    return same(want, header)
