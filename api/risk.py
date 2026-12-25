"""Decides what happens to a new order. Plain rules, so staff can read why an order was held."""
import re

CITIES = {"karachi", "lahore", "islamabad", "rawalpindi", "faisalabad", "multan", "peshawar",
          "hyderabad", "quetta", "sialkot", "gujranwala"}
HIGH_VALUE = 15000


def clean_phone(raw):
    """Returns +923XXXXXXXXX for a Pakistani mobile in any common spelling, else None."""
    digits = re.sub(r"\D", "", raw or "")
    digits = re.sub(r"^(0092|92|0)", "", digits)
    return "+92" + digits if re.fullmatch(r"3\d{9}", digits) else None


def score(order, refused=0, delivered=0, duplicate_of=None):
    """Returns (decision, points, reasons). decision is auto_book, confirm or hold."""
    if not clean_phone(order["phone"]):
        return "hold", 100, ["Phone number is not a valid mobile, so the courier can't call"]
    if duplicate_of:
        return "hold", 100, [f"Looks like a repeat of {duplicate_of}, same phone and item within 24 hours"]

    points, reasons = 0, []

    def add(n, why):
        nonlocal points
        points += n
        reasons.append(why)

    if refused:
        add(30 * refused, f"Refused {refused} earlier parcel{'s' if refused > 1 else ''}")
    address = order["address"] or ""
    if len(address) < 15 or not re.search(r"\d", address):
        add(30, "Address looks incomplete")
    if (order["city"] or "").strip().lower() not in CITIES:
        add(30, "City is not on the courier's list")

    if order["payment"] == "cod":
        if not delivered:
            add(30, "First cash on delivery order from this number")
        if order["total"] >= HIGH_VALUE:
            add(20, f"High value order (Rs {order['total']:,.0f})")

    if points >= 60:
        return "hold", points, reasons
    if points >= 30:
        return "confirm", points, reasons
    return "auto_book", points, reasons or ["Known customer, complete address"]
