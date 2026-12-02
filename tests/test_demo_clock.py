"""Demo clock and the "Advance" button (src/assistant/demo_clock.py), plus the English sentence of the home screen
(src/assistant/situation.py lang="en"). Fakes replace the feed and Twilio, so these run without data/ and never call
the network; the tests marked `real` use the committed demo_data/ (NIVO_DATA_DIR=demo_data)."""

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bot import whatsapp_bot as B  # noqa: E402
from src.assistant import demo_clock as DC  # noqa: E402
from src.assistant import situation as S  # noqa: E402
from src.forecast import thresholds as T  # noqa: E402

FARM = "ferme-vonne"
ENV = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM", "DEMO_PHONE_FARM", "DEMO_PHONE_GOLF",
       "DEMO_PHONE_INDUSTRY", "DEMO_WHATSAPP_TO"]
FARM_PHONE, GOLF_PHONE = "whatsapp:+33600000001", "whatsapp:+33600000002"

# fake feed: one restriction item on 10 May, two items on 20 May (restriction + forecast), one on 26 May
EVENTS = [("2022-05-10", "restriction_change"), ("2022-05-20", "restriction_change"),
          ("2022-05-20", "forecast_change"), ("2022-05-26", "restriction_change")]


def fake_item(day, kind):
    it = {"id": f"Z-{kind}-{day}", "kind": kind, "date": day, "title": f"{kind} {day}", "data_date": day,
          "sites": [{"name": "Les Grands Champs"}]}
    if kind == "forecast_change":
        it["forecast"] = {"issued_on": day, "horizon_days": 21, "level": "alerte_renforcee"}
        it["uncertainty_short"] = "test"
    else:
        it["order"] = {"numero": "AP_TEST", "date_debut": day, "pdf": "https://example.org/a.pdf"}
    return it


def fake_feed(profile_id, today, days):
    lo = (today - timedelta(days=days)).isoformat()
    items = [fake_item(d, k) for d, k in EVENTS if lo < d <= today.isoformat()]
    return {"items": sorted(items, key=lambda it: it["date"], reverse=True)}  # newest first, as /feed


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Clock and WhatsApp memory in a temp dir; no Twilio, no demo phone, no network."""
    monkeypatch.setattr(DC, "CLOCK_FILE", tmp_path / "demo_clock.json")
    monkeypatch.setattr(DC, "_CLOCK", {})
    monkeypatch.setattr(DC, "_LOADED", False)
    monkeypatch.setattr(B, "SENT_FILE", tmp_path / "whatsapp_sent.json")
    for v in ENV:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(B.requests, "post", lambda *a, **k: pytest.fail("no network call expected"))
    monkeypatch.setattr(B.requests, "get", lambda *a, **k: pytest.fail("no network call expected"))


@pytest.fixture
def twilio(monkeypatch):
    """Twilio configured with fake values; every message is captured instead of sent."""
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-token")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "+14155238886")
    monkeypatch.setenv("DEMO_PHONE_FARM", "+33600000001")
    monkeypatch.setenv("DEMO_PHONE_GOLF", "+33600000002")
    posted = []

    class Ok:
        def raise_for_status(self):
            pass

        def json(self):
            return {"sid": "SMtest"}

    def post(url, data=None, auth=None, timeout=None):
        posted.append(data)
        return Ok()
    monkeypatch.setattr(B.requests, "post", post)
    from src.assistant import feed as F
    monkeypatch.setattr(F, "build_feed", fake_feed)  # what send_feed_alerts(today=...) computes in process
    return posted


def test_clock_starts_on_the_profile_start_day_and_advance_moves_it():
    assert DC.get_clock(FARM)["today"] == "2022-05-05"
    assert DC.get_clock("golf-clain")["today"] == "2022-04-29"
    r = DC.advance(FARM, days=1, feed_fn=fake_feed)
    assert (r["from"], r["today"], r["direction"], r["moved"]) == ("2022-05-05", "2022-05-06", "forward", True)
    assert DC.get_clock(FARM)["today"] == "2022-05-06"
    assert DC.get_clock("golf-clain")["today"] == "2022-04-29"  # one clock per profile
    r = DC.advance(FARM, to=date(2022, 5, 3), feed_fn=fake_feed)  # back in time: nothing is sent
    assert r["direction"] == "back" and r["alerts"] == [] and r["whatsapp"]["status"] == "nothing_new"
    assert DC.set_clock(FARM)["today"] == "2022-05-05"  # reset


def test_the_page_day_wins_over_the_stored_clock():
    # On Render the memory is lost on restart: the page sends its own day as `from`.
    r = DC.advance(FARM, days=2, from_=date(2022, 5, 18), feed_fn=fake_feed)
    assert (r["from"], r["today"]) == ("2022-05-18", "2022-05-20")
    assert [a["id"] for a in r["alerts"]] == ["Z-restriction_change-2022-05-20", "Z-forecast_change-2022-05-20"]


def test_alerts_are_exactly_the_new_feed_items_oldest_first():
    r = DC.advance(FARM, to=date(2022, 5, 20), feed_fn=fake_feed)
    assert [a["id"] for a in r["alerts"]] == ["Z-restriction_change-2022-05-10", "Z-restriction_change-2022-05-20",
                                              "Z-forecast_change-2022-05-20"]
    r2 = DC.advance(FARM, to=date(2022, 5, 26), feed_fn=fake_feed)  # 20 May is not repeated
    assert [a["id"] for a in r2["alerts"]] == ["Z-restriction_change-2022-05-26"]


def test_bad_inputs():
    with pytest.raises(ValueError):
        DC.advance(FARM, feed_fn=fake_feed)  # nothing asked
    with pytest.raises(ValueError):
        DC.advance(FARM, to=date(2022, 6, 1), days=3, feed_fn=fake_feed)  # two at once
    with pytest.raises(ValueError):
        DC.advance(FARM, to=date(2023, 1, 2), feed_fn=fake_feed)  # outside 2022
    with pytest.raises(LookupError):
        DC.advance("nope", days=1, feed_fn=fake_feed)


def test_dry_run_when_twilio_is_not_set():
    r = DC.advance(FARM, to=date(2022, 5, 20), feed_fn=fake_feed,
                   send_fn=lambda *a, **k: pytest.fail("must not try to send without Twilio"))
    w = r["whatsapp"]
    assert w["status"] == "dry_run" and not w["configured"] and w["sent"] == []
    assert w["would_send"] == [a["id"] for a in r["alerts"]]
    assert "Twilio not configured" in w["note"]
    assert len(w["messages"]) == 3 and w["messages"][0]["text"].startswith("Nivo — EN VIGUEUR")
    assert w["messages"][2]["text"].startswith("Nivo — PRÉVISION")


def test_dry_run_when_the_profile_has_no_demo_phone(twilio, monkeypatch):
    monkeypatch.delenv("DEMO_PHONE_FARM")
    r = DC.advance(FARM, to=date(2022, 5, 20), feed_fn=fake_feed)
    assert r["whatsapp"]["status"] == "dry_run" and "no demo phone" in r["whatsapp"]["note"]
    assert twilio == []


def test_sends_to_the_profile_demo_phone_only_and_never_twice(twilio):
    r = DC.advance(FARM, to=date(2022, 5, 20), feed_fn=fake_feed)
    assert r["whatsapp"]["status"] == "sent"
    assert {m["To"] for m in twilio} == {FARM_PHONE}  # never the golf phone, never another number
    assert len(twilio) == 3 and twilio[0]["Body"].startswith("Nivo — EN VIGUEUR")  # oldest first: 10 May
    assert r["whatsapp"]["sent"] == sorted(a["id"] for a in r["alerts"])
    # back and forward again over the same days: nothing is sent twice
    DC.advance(FARM, to=date(2022, 5, 5), feed_fn=fake_feed)
    r2 = DC.advance(FARM, to=date(2022, 5, 20), feed_fn=fake_feed)
    assert len(twilio) == 3
    assert r2["whatsapp"]["sent"] == [] and len(r2["whatsapp"]["already_sent"]) == 3


def test_send_feed_alerts_with_today_and_since_is_oldest_first(twilio):
    out = B.send_feed_alerts(FARM, today=date(2022, 5, 26), since=date(2022, 5, 10))
    assert out == {FARM_PHONE: ["Z-restriction_change-2022-05-20", "Z-forecast_change-2022-05-20",
                                "Z-restriction_change-2022-05-26"]}  # 10 May is not after `since`
    assert [m["To"] for m in twilio] == [FARM_PHONE] * 3


def test_a_non_demo_phone_is_refused(twilio):
    with pytest.raises(RuntimeError, match="not a configured demo phone"):
        B.send_whatsapp("hello", "whatsapp:+33699999999")
    assert twilio == []


def test_next_alert_jumps_to_the_next_item_day():
    r = DC.advance(FARM, next_alert=True, feed_fn=fake_feed)
    assert r["today"] == "2022-05-10" and [a["date"] for a in r["alerts"]] == ["2022-05-10"]
    r = DC.advance(FARM, next_alert=True, feed_fn=fake_feed)
    assert r["today"] == "2022-05-20" and len(r["alerts"]) == 2
    r = DC.advance(FARM, next_alert=True, feed_fn=fake_feed)
    assert r["today"] == "2022-05-26"
    r = DC.advance(FARM, next_alert=True, feed_fn=fake_feed)  # nothing more: the clock stays
    assert r["today"] == "2022-05-26" and not r["moved"] and "no new alert" in r["note"]


# ---------- English sentence (home screen) ----------

ZONE = {"code": "Z1", "type": "SOU", "name": "Zone de test"}


def zones_fn(site):
    return {"zones": [{**ZONE, "type": "SOU" if site.get("water_source") == "nappe" else "SUP"}], "candidates": [],
            "note": None}


def level_fn_for(by_type):
    def level_fn(code, ztype, day):
        lvl, start = by_type.get(ztype, ("aucune", "2022-01-01"))
        base = {"zone_code": code, "zone_type": ztype, "source": "test"}
        if lvl == "aucune" or day.isoformat() < start:
            return {**base, "level": "aucune", "order": None, "data_date": None}
        order = {"numero": "AP_TEST_1", "date_debut": start, "date_fin": None, "pdf": "https://example.org/1.pdf",
                 "arrete_id": "1"}
        return {**base, "level": lvl, "order": order, "data_date": start}
    return level_fn


def forecast_fn_for(p_by_h):
    def forecast_fn(code, day):
        hz = []
        for h in S.HORIZONS:
            p_ge = {l: p_by_h[h].get(l) for l in T.LEVELS}
            lvl, exact = T.most_likely_level(p_ge)
            hz.append({"horizon_days": h, "available": True, "date": (day + timedelta(days=h)).isoformat(),
                       "level": lvl, "probability": exact[lvl], "p_ge": p_ge})
        return {"available": True, "horizons": hz, "data_date": "2022-05-04", "uncertainty": "x", "source": "test"}
    return forecast_fn


CALM = {h: {"vigilance": 0.1, "alerte": 0.02, "alerte_renforcee": 0.02, "crise": None} for h in S.HORIZONS}
RISK = {h: {"vigilance": 0.98, "alerte": 0.9, "alerte_renforcee": 0.7, "crise": None} for h in S.HORIZONS}


def en(profile="golf-clain", h=0, by_type=None, fc=CALM):
    return S.situation(profile, date(2022, 5, 5), h, zones_fn=zones_fn, level_fn=level_fn_for(by_type or {}),
                       forecast_fn=forecast_fn_for(fc), uncertainty_fn=lambda: "fr", lang="en",
                       uncertainty_en_fn=lambda: "Test uncertainty.")


def test_english_sentence_and_pill():
    r = en(h=7)
    assert r["lang"] == "en" and r["sentence"] == "Nothing to report this week."
    assert r["pill"] == {"level": "aucune", "kind": "calm", "text": "Stable conditions"}
    assert r["sentence_fr"].startswith("Rien à signaler")  # the French sentence is kept
    r = en(fc=RISK)
    assert r["sentence"] == "Reinforced alert likely within 3 weeks (70 %)."
    assert r["pill"]["level"] == "alerte_renforcee" and r["pill"]["text"] == "Reinforced alert likely"
    assert "issued 05/05/2022" in r["detail"] and r["uncertainty"] == "Test uncertainty."
    r = en(profile=FARM, by_type={"SUP": ("alerte_renforcee", "2022-04-26"), "SOU": ("alerte", "2022-04-20")},
           fc=RISK)
    assert r["sentence"] == ("Reinforced alert in force on your river pumping since 26 Apr, and likely on your "
                             "boreholes within 3 weeks (70 %).")
    assert r["pill"] == {"level": "alerte_renforcee", "kind": "in_force", "text": "Reinforced alert in force"}
    assert "alert in force on your boreholes since 20 Apr" in r["detail"]  # in force, moved to the grey line
    assert "AP_TEST_1" in r["detail"] and "article not provided by VigiEau" in r["detail"]
    # French stays the default
    fr = S.situation("golf-clain", date(2022, 5, 5), 0, zones_fn=zones_fn, level_fn=level_fn_for({}),
                     forecast_fn=forecast_fn_for(CALM), uncertainty_fn=lambda: "fr")
    assert fr["sentence"].startswith("Rien à signaler") and "lang" not in fr
    with pytest.raises(ValueError):
        S.situation("golf-clain", date(2022, 5, 5), 0, lang="de")


# ---------- real data (demo_data/) ----------

real = pytest.mark.skipif(os.getenv("NIVO_DATA_DIR") != "demo_data", reason="needs NIVO_DATA_DIR=demo_data")


@real
def test_real_farm_parcels_are_in_the_vonne_zone():
    from src.assistant import context as C
    prof = C.get_parcel(FARM)[0]
    assert {p["parcel_id"] for p in prof["parcels"]} == {"vonne-p1", "vonne-p2", "vonne-p3"}
    for p in prof["parcels"]:
        z = C.parcel_zones(p)["zones"]
        assert [(x["code"], x["type"]) for x in z] == [(p["expected_zone"], p["expected_zone_type"])]


@real
def test_real_advance_to_the_reinforced_alert():
    from src.assistant import feed as F
    r = DC.advance(FARM, to=date(2022, 5, 26))
    new = [it["id"] for it in F.build_feed(FARM, date(2022, 5, 26), 60)["items"] if it["date"] > "2022-05-05"]
    assert sorted(a["id"] for a in r["alerts"]) == sorted(new)
    assert any(a["kind"] == "restriction_change" and a["date"] == "2022-05-26"
               and a["in_force"]["level"] == "alerte_renforcee" for a in r["alerts"])
    assert r["whatsapp"]["status"] == "dry_run"
    # "Next alert" from 5 May lands on the first day with a feed item, and no item is skipped
    DC.set_clock(FARM)
    r = DC.advance(FARM, next_alert=True)
    d = date.fromisoformat(r["today"])
    assert r["alerts"] and all(a["date"] == r["today"] for a in r["alerts"])
    assert not DC.alerts_between(FARM, date(2022, 5, 5), d - timedelta(days=1))
