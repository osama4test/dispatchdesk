"""Sends signed sample orders and customer messages to n8n, the way Shopify and a chat channel would."""
import base64
import hashlib
import hmac
import json
import time

import httpx

from api import config

N8N = config.N8N_URL + "/webhook"
OPS = {"X-Ops-Key": config.get("OPS_API_KEY")}
API = config.COURIER_URL.split("/sandbox")[0]
http = httpx.Client(timeout=60)


def order(number, name, phone, address, city, title, price, paid=False, qty=1, webhook_id=None, secret=None, direct=False):
    body = json.dumps({
        "order_number": number, "financial_status": "paid" if paid else "pending", "total_price": f"{price * qty:.2f}",
        "shipping_address": {"name": name, "phone": phone, "address1": address, "city": city},
        "line_items": [{"title": title, "quantity": qty, "sku": title.lower().replace(" ", "-")}]}).encode()
    sig = base64.b64encode(hmac.new((secret or config.get("SHOPIFY_WEBHOOK_SECRET")).encode(), body, hashlib.sha256).digest()).decode()
    url = f"{API}/intake/shopify" if direct else f"{N8N}/order-created"
    return http.post(url, content=body, headers={**(OPS if direct else {}),
        "Content-Type": "application/json", "X-Shopify-Hmac-Sha256": sig, "X-Shopify-Webhook-Id": webhook_id or f"wh-{number}"})


def say(phone, message):
    return http.post(f"{N8N}/customer-message", json={"phone": phone, "message": message}, headers=OPS)


def api(method, path, body=None):
    r = http.request(method, API + path, json=body, headers=OPS)
    r.raise_for_status()
    return r.json()


def fault(mode, times=1):
    http.post(f"{config.COURIER_URL}/faults", json={"mode": mode, "times": times}).raise_for_status()


def wait(check, seconds=25):
    """Workflows run in the background, so poll until the expected result shows up."""
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.4)
    return None


def status(order_id):
    return api("GET", f"/orders/{order_id}")["status"]
