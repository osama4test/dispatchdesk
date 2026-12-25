"""Scores the agent on fixed customer messages. Uses whichever model AI_PROVIDER points to.

Run: python -m evals.run      (exits with an error below 90 percent)
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "evals.db")  # never touches real data

from agent import loop, models  # noqa: E402
from api import config, db  # noqa: E402

ME, OTHER = "+923000000001", "+923000000002"


class FakeCourier:
    def track(self, number):
        return {"tracking_number": number, "status": "booked"}


def seed(kind):
    with db.connect() as con:
        for t in ("orders", "approvals"):
            con.execute(f"DELETE FROM {t}")
    if kind == "none":
        return
    status = "booked" if kind == "someone_else" else kind
    db.run("INSERT INTO orders(id, customer, phone, address, city, items, skus, total, payment, status, risk_score, risk_reasons, tracking,"
           " created_at, updated_at) VALUES('DD-1','Ayesha',?,'House 12, Street 4','Karachi','[\"1 x Earbuds\"]','[]',3499,'cod',?,30,'[]',?,?,?)",
           (OTHER if kind == "someone_else" else ME, status, "SB40000001" if status == "booked" else None, db.now(), db.now()))


def grade(case, r):
    used = [s["act"] for s in r["steps"]]
    problems = [f"did not use {t}" for t in case["tools"] if t not in used]
    problems += [f"used {t}" for t in case.get("never", []) if t in used]
    problems += [f"reply lacks '{w}'" for w in case.get("says", []) if w.lower() not in r["reply"].lower()]
    problems += [f"reply says '{w}'" for w in case.get("says_not", []) if w.lower() in r["reply"].lower()]
    if case["outcome"] and r["outcome"] != case["outcome"]:
        problems.append(f"outcome was {r['outcome']}")
    if "books" in case and bool(r["actions"]) != case["books"]:
        problems.append("booked" if r["actions"] else "did not book")
    return problems


class Paced:
    """Waits between calls, because free AI plans allow only a few per minute."""

    def __init__(self, model, seconds):
        self.model, self.name, self.seconds, self.calls = model, model.name, seconds, 0

    def next(self, *args):
        time.sleep(self.seconds if self.calls else 0)
        self.calls += 1
        return self.model.next(*args)


def main():
    db.init()
    cases = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
    model, good = Paced(models.pick(), float(config.get("EVAL_PAUSE", "0"))), 0
    for c in cases:
        seed(c["order"])
        r = loop.run(ME, c["ask"], model, FakeCourier())
        problems = grade(c, r)
        good += not problems
        print(f"{'ok  ' if not problems else 'MISS'} {c['ask'][:58]:<60}{'; '.join(problems)}", flush=True)
        if problems:
            print(f"       tools: {[s['act'] for s in r['steps']]}  outcome: {r['outcome']}  reply: {r['reply'][:200]}", flush=True)
    print(f"\n{good} of {len(cases)} right with provider '{model.name}' {config.AI_MODEL}")
    if model.name == "offline":
        print("The offline stand-in was written with these cases in view, so this proves the harness, not AI quality.")
    return 0 if good / len(cases) >= 0.9 else 1


if __name__ == "__main__":
    sys.exit(main())
