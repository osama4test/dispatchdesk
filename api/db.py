"""SQLite storage. One connection per call keeps it safe across FastAPI's threads."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, received_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY, customer TEXT, phone TEXT, address TEXT, city TEXT,
  items TEXT, skus TEXT, total REAL, payment TEXT, status TEXT NOT NULL,
  risk_score INTEGER, risk_reasons TEXT, tracking TEXT, reminders INTEGER DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, order_id TEXT, phone TEXT, direction TEXT, body TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY, kind TEXT, order_id TEXT, reason TEXT, status TEXT DEFAULT 'pending',
  decided_by TEXT, created_at TEXT, decided_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_approval ON approvals(kind, order_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS incidents (
  id INTEGER PRIMARY KEY, order_id TEXT, action TEXT, workflow TEXT, step TEXT, error TEXT, hint TEXT,
  status TEXT DEFAULT 'open', seen INTEGER DEFAULT 1, created_at TEXT, closed_at TEXT);
CREATE TABLE IF NOT EXISTS agent_runs (
  id INTEGER PRIMARY KEY, phone TEXT, message TEXT, reply TEXT, outcome TEXT, provider TEXT,
  steps TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS oauth (
  token TEXT PRIMARY KEY, kind TEXT, expires_at TEXT);
"""

OPEN_STATES = ("awaiting_confirmation", "on_hold", "ready_to_book", "booked", "out_for_delivery", "delivery_failed")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")


@contextmanager
def connect():
    """Commits on success, rolls back on any error."""
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    with connect() as con:
        con.executescript(SCHEMA)


def rows(sql, args=()):
    with connect() as con:
        return [dict(r) for r in con.execute(sql, args)]


def one(sql, args=()):
    found = rows(sql, args)
    return found[0] if found else None


def run(sql, args=()):
    with connect() as con:
        cur = con.execute(sql, args)
        return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount


def order(order_id):
    o = one("SELECT * FROM orders WHERE id=?", (order_id,))
    if o:
        for key in ("items", "skus", "risk_reasons"):
            o[key] = json.loads(o[key] or "[]")
    return o


def set_status(order_id, status, **extra):
    fields = {"status": status, "updated_at": now(), **extra}
    sets = ", ".join(f"{k}=?" for k in fields)
    return run(f"UPDATE orders SET {sets} WHERE id=?", (*fields.values(), order_id))


def message(order_id, phone, body, direction="out"):
    return run("INSERT INTO messages(order_id, phone, direction, body, created_at) VALUES(?,?,?,?,?)",
               (order_id, phone, direction, body, now()))

