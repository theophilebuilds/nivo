"""WhatsApp bot routing: each demo phone is tied to one demo profile; nobody else is messaged. No network call."""

import pytest

from bot import whatsapp_bot as B

PHONES = ["DEMO_PHONE_FARM", "DEMO_PHONE_GOLF", "DEMO_PHONE_INDUSTRY", "DEMO_WHATSAPP_TO"]


@pytest.fixture
def phones(monkeypatch):
    for v in PHONES + ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM"]:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DEMO_PHONE_FARM", "+33 6 00 00 00 01")
    monkeypatch.setenv("DEMO_PHONE_GOLF", "whatsapp:+33600000002")
    monkeypatch.setenv("DEMO_PHONE_INDUSTRY", "+33600000003")


def test_wa_normalises_numbers():
    assert B.wa("+33 6 12 34 56 78") == "whatsapp:+33612345678"
    assert B.wa("whatsapp:+33612345678") == "whatsapp:+33612345678"
    assert B.wa("") == "" and B.wa(None) == ""


def test_each_demo_phone_maps_to_its_profile(phones):
    assert B.demo_phones() == {"whatsapp:+33600000001": "ferme-vonne", "whatsapp:+33600000002": "golf-clain",
                               "whatsapp:+33600000003": "usine-boivre"}


def test_legacy_single_phone_counts_as_farm(monkeypatch):
    for v in PHONES:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DEMO_WHATSAPP_TO", "whatsapp:+33600000009")
    assert B.demo_phones() == {"whatsapp:+33600000009": "ferme-vonne"}


def test_never_sends_to_a_number_that_is_not_a_demo_phone(phones, monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-token")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "+14155238886")
    monkeypatch.setattr(B.requests, "post", lambda *a, **k: pytest.fail("no network call expected"))
    with pytest.raises(RuntimeError, match="not a configured demo phone"):
        B.send_whatsapp("hello", "whatsapp:+33699999999")


def test_feed_alerts_need_a_demo_phone(monkeypatch):
    for v in PHONES:
        monkeypatch.delenv(v, raising=False)
    with pytest.raises(RuntimeError, match="no demo phone"):
        B.send_feed_alerts()
