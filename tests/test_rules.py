import pytest

from api.risk import clean_phone, score

GOOD = {"phone": "03001234567", "address": "House 12, Street 4", "city": "Karachi", "payment": "cod", "total": 3000}


@pytest.mark.parametrize("raw", ["03001234567", "+92 300 1234567", "0092-300-1234567", "923001234567", "3001234567"])
def test_every_spelling_of_a_mobile_becomes_one(raw):
    assert clean_phone(raw) == "+923001234567"


@pytest.mark.parametrize("raw", ["", None, "0300123456", "02134567890", "030012345678", "abc"])
def test_bad_phones_are_refused(raw):
    assert clean_phone(raw) is None


@pytest.mark.parametrize("change, history, decision", [
    ({}, {"delivered": 1}, "auto_book"),
    ({}, {}, "confirm"),
    ({"payment": "prepaid"}, {}, "auto_book"),
    ({"total": 14999}, {"delivered": 1}, "auto_book"),
    ({"total": 15000}, {"delivered": 1}, "auto_book"),
    ({"total": 15000, "address": "near the masjid"}, {"delivered": 1}, "confirm"),
    ({"total": 15000}, {}, "confirm"),
    ({"address": "near the masjid"}, {}, "hold"),
    ({"city": "Atlantis"}, {}, "hold"),
    ({}, {"refused": 1, "delivered": 1}, "confirm"),
    ({}, {"refused": 2, "delivered": 5}, "hold"),
    ({"phone": "12345"}, {"delivered": 9}, "hold"),
    ({"payment": "prepaid"}, {"duplicate_of": "DD-9"}, "hold"),
])
def test_decisions(change, history, decision):
    got, _, reasons = score(GOOD | change, **history)
    assert got == decision and reasons
