"""One small interface over three models: Claude, anything OpenAI compatible, and an offline stand-in.

Each takes the same neutral history and returns {"text", "tool_calls": [{"id", "name", "args"}], "raw"}.
"""
import json
import re
import time

import httpx

from api import config


class ModelError(Exception):
    pass


def _post(http, url, headers, body, tries=3):
    for attempt in range(1, tries + 1):
        try:
            r = http.post(url, headers=headers, json=body)
        except httpx.HTTPError as e:
            problem, wait = e.__class__.__name__, 0
        else:
            if r.status_code == 200:
                return r.json()
            problem, wait = f"{r.status_code} {r.text[:200]}", r.headers.get("retry-after", "0")
            if r.status_code not in (408, 409, 429) and r.status_code < 500:
                break  # a bad key or bad request won't fix itself
        if attempt < tries:
            wait = float(wait) if str(wait).replace(".", "").isdigit() else 0
            time.sleep(min(wait or 2 ** (attempt - 1) * 0.5, 10))
    raise ModelError(f"model call failed: {problem}")


class Claude:
    name = "anthropic"

    def __init__(self, transport=None):
        self.http = httpx.Client(timeout=40, transport=transport)
        self.url = (config.AI_BASE_URL or "https://api.anthropic.com") + "/v1/messages"
        self.model = config.AI_MODEL or "claude-haiku-5-5"

    def next(self, system, history, tools):
        messages = []
        for h in history:
            if h["role"] == "user":
                messages.append({"role": "user", "content": h["text"]})
            elif h["role"] == "assistant":
                messages.append({"role": "assistant", "content": h["raw"]})
            else:  # every result of one turn must travel in one user message
                block = {"type": "tool_result", "tool_use_id": h["id"], "content": h["content"], "is_error": h["error"]}
                if messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], list):
                    messages[-1]["content"].append(block)
                else:
                    messages.append({"role": "user", "content": [block]})
        data = _post(self.http, self.url, {"x-api-key": config.AI_API_KEY, "anthropic-version": "2023-06-01"}, {
            "model": self.model, "max_tokens": 1024, "system": system, "messages": messages,
            "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]})
        blocks = data["content"]
        return {"text": " ".join(b["text"] for b in blocks if b["type"] == "text").strip(), "raw": blocks,
                "tool_calls": [{"id": b["id"], "name": b["name"], "args": b["input"]} for b in blocks if b["type"] == "tool_use"]}


class OpenAICompatible:
    """OpenAI itself, or any service that copies its chat completions format, picked with AI_BASE_URL."""
    name = "openai"

    def __init__(self, transport=None):
        self.http = httpx.Client(timeout=40, transport=transport)
        self.url = (config.AI_BASE_URL or "https://api.openai.com/v1") + "/chat/completions"
        self.model = config.AI_MODEL
        if not self.model:
            raise ModelError("set AI_MODEL to the model you want to use")

    def next(self, system, history, tools):
        messages = [{"role": "system", "content": system}]
        for h in history:
            if h["role"] == "user":
                messages.append({"role": "user", "content": h["text"]})
            elif h["role"] == "assistant":
                messages.append(h["raw"])
            else:
                messages.append({"role": "tool", "tool_call_id": h["id"], "content": h["content"]})
        data = _post(self.http, self.url, {"Authorization": f"Bearer {config.AI_API_KEY}"}, {
            "model": self.model, "messages": messages, "tools": [{"type": "function", "function": t} for t in tools]})
        msg = data["choices"][0]["message"]
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = None  # the toolbox answers with a clear error and the model tries again
            calls.append({"id": c["id"], "name": c["function"]["name"], "args": args})
        return {"text": (msg.get("content") or "").strip(), "raw": msg, "tool_calls": calls}


class Offline:
    """Keyword rules that speak the same interface as a real model.

    This is NOT an AI. It lets the workflows, tests and demo run free and give the same result every time.
    """
    name = "offline"
    WORDS = {
        "human": ("human", "agent", "manager", "complaint", "angry", "scam", "insan"),
        "address": ("address", "deliver to", "deliver it to", "pata"),
        "cancel": ("cancel", "don't want", "dont want", "nahi chahiye"),
        "confirm": ("yes", "confirm", "haan", "ok send", "jee"),
        "track": ("where", "track", "status", "kahan", "kab aye", "arrive"),
    }

    def next(self, system, history, tools):
        ask = history[0]["text"]
        low = ask.lower()
        done = [(h["name"], h["content"], h["error"]) for h in history if h["role"] == "tool"]
        named = {n: (json.loads(c) if not e else None, c) for n, c, e in done}

        def has(k):
            return any(re.search(rf"\b{re.escape(w)}\b" if " " not in w else re.escape(w), low) for w in self.WORDS[k])

        def call(plan, name, **args):
            return {"text": plan, "raw": None, "tool_calls": [{"id": f"call_{len(done) + 1}", "name": name, "args": args}]}

        def say(text):
            return {"text": text, "raw": None, "tool_calls": []}

        if "escalate_to_human" in named:
            return say("I've passed this to a colleague, who will reply to you here.")
        if has("human"):
            return call("The customer wants a person, so I'll hand over.", "escalate_to_human", reason=ask[:200])
        intents = [k for k in ("address", "cancel", "confirm", "track") if has(k)]
        if "cancel" in intents:
            intents = ["cancel"]
        if not intents:
            if "search_policy" in named:
                found, _ = named["search_policy"]
                if found:
                    return say(" ".join(f["text"] for f in found))
                return call("No policy covers this, so I won't guess.", "escalate_to_human", reason=ask[:200])
            return call("This sounds like a policy question. I'll look it up.", "search_policy", query=ask)

        if "find_orders" not in named:
            return call("I need to see this customer's orders first.", "find_orders")
        orders = named["find_orders"][0] or []
        asked = re.search(r"DD-\d+", ask.upper())
        if asked:
            target = next((o for o in orders if o["id"] == asked[0]), None)
            if not target:
                return say(f"I can't find order {asked[0]} under this number. Please message us from the number used for the order.")
        else:
            waiting = [o for o in orders if o["status"] == "awaiting_confirmation"]
            target = (waiting if set(intents) & {"confirm", "address"} and waiting else orders or [None])[0]
        if not target:
            return say("I can't find an order under this number. Could you send me the order number?")
        oid, replies = target["id"], []

        if "address" in intents:
            m = re.search(r"(?:address(?: is| to)?|deliver (?:it )?to|pata)[:\s]+(.+?),\s*([A-Za-z ]+?)\s*[.!]?$", ask, re.I)
            if not m:
                return say(f"Please send the full new address for {oid}, with house number, street and city.")
            if "update_address" not in named:
                return call(f"I'll update the address on {oid} before anything is booked.", "update_address",
                            order_id=oid, address=m[1], city=m[2])
            got = named["update_address"][0]
            if not got:
                return call("The address can't be changed at this stage, so a person should decide.", "escalate_to_human",
                            reason=f"{oid}: wants address changed to {m[1]}, {m[2]}")
            replies.append(f"The address for {oid} is now {got['address']}, {got['city']}.")
        if "cancel" in intents:
            if "request_cancellation" not in named:
                return call("Cancelling needs a staff decision, so I'll raise a request.", "request_cancellation",
                            order_id=oid, reason=ask[:200])
            if not named["request_cancellation"][0]:
                return say(f"{oid} is already closed, so there is nothing to cancel.")
            return say(f"I've sent your request to cancel {oid} to our team. We'll message you once it's decided.")
        if "confirm" in intents:
            if "confirm_order" not in named:
                return call(f"The customer agreed, so I'll confirm {oid}.", "confirm_order", order_id=oid)
            if named["confirm_order"][0]:
                replies.append(f"Thank you, {oid} is confirmed. We'll send your tracking number shortly.")
            elif not replies:
                replies.append(f"{oid} doesn't need confirming. Its status is {target['status'].replace('_', ' ')}.")
        if "track" in intents and "confirm" not in intents:
            if "track_shipment" not in named:
                return call(f"I'll check {oid} with the courier.", "track_shipment", order_id=oid)
            got, raw = named["track_shipment"]
            if not got:
                replies.append(f"Live tracking isn't answering right now. The last status we have for {oid} is "
                               f"{target['status'].replace('_', ' ')}.")
            elif got.get("tracking"):
                replies.append(f"{oid} is {got['status'].replace('_', ' ')}. Your tracking number is {got['tracking']}.")
            else:
                replies.append(f"{oid} isn't with the courier yet. Its status is {got['status'].replace('_', ' ')}.")
        return say(" ".join(replies))


def pick(transport=None):
    kinds = {"offline": Offline, "anthropic": Claude, "openai": OpenAICompatible}
    if config.AI_PROVIDER not in kinds:
        raise ModelError(f"unknown AI_PROVIDER {config.AI_PROVIDER}")
    return Offline() if config.AI_PROVIDER == "offline" else kinds[config.AI_PROVIDER](transport)
