"""Update feed, core logic: a level change in force -> one item citing its order; a forecast change -> one item with its
uncertainty; newest first; in-force and forecast fields never mixed; stable ids; unknown profile 404. No model call."""

import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.assistant import feed as F  # noqa: E402

Z, ZN = "TEST_ZONE", "Zone de test"
SITES = [{"parcel_id": "p1", "name": "Site 1", "water_source": "nappe"}]


def order(aid, numero, start, end, level, ztype="SOU"):
    return {"arrete_id": aid, "numero": numero, "date_debut": start, "date_fin": end, "zone_code": Z, "zone_nom": ZN,
            "zone_type": ztype, "niveau": level, "pdf": f"https://example.org/{aid}.pdf", "arrete_cadre_id": ""}


ROWS = [order("1", "AP_VIG", "2022-05-01", "2022-05-10", "vigilance"),
        order("2", "AP_ALERTE", "2022-05-11", "2022-05-20", "alerte")]


def span(a, b):
    a, b = date.fromisoformat(a), date.fromisoformat(b)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def test_level_rise_gives_one_item_with_its_order():
    items = F.restriction_changes(Z, "SOU", ZN, SITES, span("2022-05-09", "2022-05-12"), ROWS)
    assert len(items) == 1
    it = items[0]
    assert it["kind"] == "restriction_change" and it["date"] == "2022-05-11"
    assert it["in_force"]["level"] == "alerte" and it["in_force"]["previous_level"] == "vigilance"
    assert it["in_force"]["direction"] == "up"
    assert it["order"]["numero"] == "AP_ALERTE" and it["order"]["date_debut"] == "2022-05-11"
    assert it["order"]["pdf"] == "https://example.org/2.pdf"
    assert it["order"]["article"] is None and "PDF" in it["order"]["article_note"]  # never an invented article
    assert "forecast" not in it and "uncertainty" not in it
    assert it["id"] == f"{Z}-SOU-restriction_change-2022-05-11"


def test_no_change_no_item():
    assert F.restriction_changes(Z, "SOU", ZN, SITES, span("2022-05-02", "2022-05-10"), ROWS) == []
    assert F.restriction_changes(Z, "SUP", ZN, SITES, span("2022-05-01", "2022-05-31"), ROWS) == []  # other type


def test_end_of_orders_cites_the_order_that_ended():
    items = F.restriction_changes(Z, "SOU", ZN, SITES, span("2022-05-20", "2022-05-22"), ROWS)
    assert len(items) == 1 and items[0]["date"] == "2022-05-21"
    assert items[0]["in_force"]["level"] == "aucune" and items[0]["in_force"]["direction"] == "down"
    assert items[0]["order"]["numero"] == "AP_ALERTE" and items[0]["order"]["ended"] is True


def fc_row(vig, al, ar, cr=None):
    return {"p_model_ge_vigilance": vig, "p_model_ge_alerte": al, "p_model_ge_alerte_renforcee": ar,
            "p_model_ge_crise": cr}


def table(rows):
    return {(Z, d, F.HORIZON): r for d, r in rows.items()}


def test_forecast_crossing_half_gives_one_item_with_uncertainty():
    # most likely level stays "vigilance" on both days; only P(>= alerte) crosses 0.5
    tab = table({"2022-05-01": fc_row(0.98, 0.49, 0.30), "2022-05-02": fc_row(0.98, 0.51, 0.30),
                 "2022-05-03": fc_row(0.98, 0.52, 0.30)})
    items = F.forecast_changes(Z, ZN, SITES, span("2022-05-02", "2022-05-03"), tab, lambda z, d: "2022-05-01")
    assert len(items) == 1
    it = items[0]
    assert it["kind"] == "forecast_change" and it["date"] == "2022-05-02"
    f = it["forecast"]
    assert f["triggers"] == ["alerte_crossing"] and f["alerte_crossing"] == "up"
    assert f["level"] == f["previous_level"] == "vigilance"
    assert f["p_ge_alerte"] == 0.51 and f["previous_p_ge_alerte"] == 0.49
    assert f["horizon_days"] == 21 and f["issued_on"] == "2022-05-02" and f["target_date"] == "2022-05-23"
    assert "51 %" in it["uncertainty"] and "90 %" in it["uncertainty"]  # probability + 2022 band coverage
    assert "passe au-dessus de 50 %" in it["title"]
    assert "51 %" in it["uncertainty_short"] and "74-86 %" in it["uncertainty_short"]
    assert it["data_date"] == "2022-05-01"
    assert "order" not in it and "in_force" not in it


def test_forecast_at_most_one_item_per_zone_per_day_and_needs_both_days():
    # level change AND crossing on the same day -> one item; missing day before -> no item
    tab = table({"2022-05-01": fc_row(0.30, 0.10, 0.05), "2022-05-02": fc_row(0.95, 0.80, 0.10),
                 "2022-05-04": fc_row(0.10, 0.05, 0.02)})
    items = F.forecast_changes(Z, ZN, SITES, span("2022-05-02", "2022-05-04"), tab, lambda z, d: None)
    assert [it["date"] for it in items] == ["2022-05-02"]
    assert items[0]["forecast"]["triggers"] == ["level_change", "alerte_crossing"]
    assert items[0]["forecast"]["level"] == "alerte"


def test_feed_newest_first_never_mixed_and_stable_ids():
    a = F.build_feed("ferme-vonne", date(2022, 8, 31), days=153)
    b = F.build_feed("ferme-vonne", date(2022, 8, 31), days=153)
    assert a["sample"] is False and a["fictitious"] is True
    dates = [it["date"] for it in a["items"]]
    assert dates == sorted(dates, reverse=True) and len(dates) > 0
    kinds = {it["kind"] for it in a["items"]}
    assert kinds == {"restriction_change", "forecast_change"}
    for it in a["items"]:
        if it["kind"] == "restriction_change":
            assert "in_force" in it and "order" in it and "forecast" not in it and "uncertainty" not in it
            assert it["order"]["numero"] and it["order"]["pdf"]
        else:
            assert "forecast" in it and it["uncertainty"] and "in_force" not in it and "order" not in it
    assert [it["id"] for it in a["items"]] == [it["id"] for it in b["items"]]
    assert len({it["id"] for it in a["items"]}) == len(a["items"])
    # the same event keeps its id when "today" moves on (the WhatsApp bot dedupes on it)
    later = {it["id"] for it in F.build_feed("ferme-vonne", date(2022, 6, 10), days=60)["items"]}
    earlier = {it["id"] for it in F.build_feed("ferme-vonne", date(2022, 5, 31), days=60)["items"]}
    assert "75_86_0012-SOU-restriction_change-2022-05-20" in earlier & later


def test_real_rise_on_vonne_groundwater_cites_order_379():
    items = F.build_feed("ferme-vonne", date(2022, 5, 20), days=1)["items"]
    it = next(i for i in items if i["kind"] == "restriction_change" and i["zone_type"] == "SOU")
    assert it["zone_id"] == "75_86_0012" and it["in_force"]["level"] == "alerte"
    assert it["order"]["numero"] == "CLAIN_AP_2022_DDT_SEB_379" and it["order"]["date_debut"] == "2022-05-20"


def test_defaults_and_errors():
    d = F.build_feed()
    assert d["profile_id"] == "ferme-vonne" and d["today"] == "2022-04-29" and d["days"] == 30
    with pytest.raises(ValueError):
        F.build_feed("ferme-vonne", date(2021, 7, 1))
    with pytest.raises(LookupError):
        F.build_feed("nope", date(2022, 5, 1))


def test_endpoint_unknown_profile_404_and_outside_2022_400():
    from api.main import feed
    with pytest.raises(HTTPException) as e:
        feed(profile_id="nope", today=date(2022, 5, 1))
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        feed(profile_id="golf-clain", today=date(2021, 5, 1))
    assert e.value.status_code == 400
    assert feed(profile_id="golf-clain", today=date(2022, 5, 31))["sample"] is False


def test_whatsapp_format_keeps_kinds_apart():
    from bot.whatsapp_bot import format_feed_item
    items = F.build_feed("ferme-vonne", date(2022, 8, 31), days=153)["items"]
    r = format_feed_item(next(i for i in items if i["kind"] == "restriction_change"))
    f = format_feed_item(next(i for i in items if i["kind"] == "forecast_change"))
    assert r.startswith("Nivo — EN VIGUEUR") and "Arrêté" in r and "Incertitude" not in r
    assert r.count("PRÉVISION") == 0
    assert f.startswith("Nivo — PRÉVISION") and "Incertitude" in f
    assert len(f) < 500 and "trop sûre d'elle en 2022" in f
    for text in (r, f):
        body = re.sub(r"https?://\S+", "", text)
        assert not re.search(r"\d{4}-\d{2}-\d{2}", body), text  # every date reads dd/mm/yyyy


def test_send_feed_alerts_sends_new_items_oldest_first(monkeypatch, tmp_path):
    from bot import whatsapp_bot as B
    for v in ("DEMO_PHONE_GOLF", "DEMO_PHONE_INDUSTRY", "DEMO_WHATSAPP_TO"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DEMO_PHONE_FARM", "+33600000001")
    monkeypatch.setattr(B, "SENT_FILE", tmp_path / "sent.json")
    items = F.build_feed("ferme-vonne", date(2022, 5, 31))["items"]  # newest first
    assert len(items) >= 2

    class Resp:
        def json(self):
            return {"items": items}
    monkeypatch.setattr(B.requests, "get", lambda *a, **k: Resp())
    monkeypatch.setattr(B.requests, "post", lambda *a, **k: pytest.fail("no Twilio call expected"))
    sent = []
    monkeypatch.setattr(B, "send_whatsapp", lambda text, to: sent.append((to, text)))
    out = B.send_feed_alerts()
    ids = out["whatsapp:+33600000001"]
    assert ids == [it["id"] for it in reversed(items)]  # oldest first
    assert [i[-10:] for i in ids] == sorted(i[-10:] for i in ids)  # ids end with the event date
    assert len(sent) == len(items) and all(to == "whatsapp:+33600000001" for to, _ in sent)
    assert B.send_feed_alerts() == {"whatsapp:+33600000001": []}  # nothing sent twice
