"""Store policies the agent may quote. Edit these to match your own shop."""
POLICIES = {
    "delivery": "Delivery takes 2 to 3 working days in Karachi and 3 to 5 working days in other cities.",
    "returns": "Items can be returned within 7 days if unused and in original packing. The customer pays return postage unless the item arrived faulty.",
    "payment": "We accept cash on delivery and bank transfer.",
    "warranty": "Electronics carry a 30 day checking warranty against manufacturing faults.",
    "opening parcel": "The courier does not allow opening the parcel before payment.",
}
KEYWORDS = {
    "delivery": ("deliver", "how long", "days", "shipping", "kitne din"),
    "returns": ("return", "exchange", "refund", "wapis"),
    "payment": ("payment", "pay", "bank transfer", "easypaisa", "jazzcash"),
    "warranty": ("warranty", "guarantee", "faulty"),
    "opening parcel": ("open the parcel", "open parcel", "check before"),
}


def search(query):
    q = query.lower()
    hits = [t for t, words in KEYWORDS.items() if t in q or any(w in q for w in words)]
    return [{"topic": t, "text": POLICIES[t]} for t in hits]
