import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
if "e2e" not in " ".join(sys.argv):
    os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import config, courier, db, main  # noqa: E402
from sandbox import courier as sandbox  # noqa: E402

KEY = {"X-Ops-Key": config.get("OPS_API_KEY")}


@pytest.fixture
def api(monkeypatch):
    db.init()
    with db.connect() as con:
        for t in ("events", "orders", "messages", "approvals", "incidents", "agent_runs", "oauth"):
            con.execute(f"DELETE FROM {t}")
    sandbox.tokens.clear(), sandbox.shipments.clear(), sandbox.by_key.clear(), sandbox.calls.clear()
    sandbox.fault.update(mode=None, left=0)
    client = TestClient(main.app, headers=KEY)
    monkeypatch.setattr(courier.client, "http", client)  # the courier client talks to the sandbox in memory
    monkeypatch.setattr(courier.client, "expires", 0)
    monkeypatch.setattr(config, "COURIER_URL", "http://testserver/sandbox/courier")
    client.sent = []
    monkeypatch.setattr(main, "tell_n8n", client.sent.append)
    return client


@pytest.fixture
def add(api):
    def _add(order_id="DD-1", phone="+923000000001", status="awaiting_confirmation", tracking=None, **kw):
        row = dict(id=order_id, customer="Ayesha", phone=phone, address="House 12, Street 4", city="Karachi",
                   items='["1 x Earbuds"]', skus='["earbuds"]', total=3499, payment="cod", status=status, risk_score=30,
                   risk_reasons="[]", tracking=tracking, created_at=db.now(), updated_at=db.now()) | kw
        db.run(f"INSERT INTO orders({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
        return order_id
    return _add


def ship(number="SB40000001", status="booked"):
    sandbox.shipments[number] = {"tracking_number": number, "status": status}
    return number
