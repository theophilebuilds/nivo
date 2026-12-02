"""Top sentence of the main screen, core logic (src/assistant/situation.py): calm case, a coming restriction (with its
probability and horizon), a restriction in force (in force first, its order kept apart from the forecast), a past day,
missing forecast; in force and forecast never mixed; uncertainty always present. Fakes replace the data files, so these
run without data/; the last test uses the committed demo_data/ when it is there. No model call."""

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.assistant import situation as S  # noqa: E402
from src.forecast import thresholds as T  # noqa: E402

TODAY = date(2022, 4, 29)
ZONE = {"code": "Z1", "type": "SOU", "name": "Zone de test"}
UNC = "Note d'incertitude de test."


def zones_fn(site):
    return {"zones": [{**ZONE, "type": "SOU" if site.get("water_source") == "nappe" else "SUP"}], "candidates": [],
            "note": None}


def level_fn_for(level="aucune", since="2022-04-20"):
    def level_fn(code, ztype, day):
        base = {"zone_code": code, "zone_type": ztype, "source": "test"}
        if level == "aucune" or day.isoformat() < since:
            return {**base, "level": "aucune", "order": None, "data_date": None}
        order = {"numero": "AP_TEST_1", "date_debut": since, "date_fin": None, "pdf": "https://example.org/1.pdf",
                 "arrete_id": "1"}
        return {**base, "level": level, "order": order, "data_date": since}
    return level_fn


def forecast_fn_for(p_by_h, available=True):
    """p_by_h: {h: {level: P(>= level)}}."""
    def forecast_fn(code, day):
        if not available:
            return {"available": False, "horizons": [], "data_date": None,
                    "uncertainty": "Pas de prévision : aucune prévision pour cette zone.", "source": "test"}
        hz = []
        for h in S.HORIZONS:
            p_ge = {l: p_by_h[h].get(l) for l in T.LEVELS}
            lvl, exact = T.most_likely_level(p_ge)
            hz.append({"horizon_days": h, "available": True, "date": (day + timedelta(days=h)).isoformat(),
                       "level": lvl, "probability": exact[lvl], "p_ge": p_ge})
        return {"available": True, "horizons": hz, "data_date": "2022-04-28", "uncertainty": "x", "source": "test"}
    return forecast_fn


CALM = {h: {"vigilance": 0.1, "alerte": 0.02, "alerte_renforcee": 0.02, "crise": None} for h in S.HORIZONS}
RISK = {7: {"vigilance": 0.5, "alerte": 0.1, "alerte_renforcee": 0.02, "crise": None},
        14: {"vigilance": 0.98, "alerte": 0.72, "alerte_renforcee": 0.35, "crise": None},
        21: {"vigilance": 0.98, "alerte": 0.9, "alerte_renforcee": 0.7, "crise": None}}


def run(profile="golf-clain", h=0, level="aucune", fc=CALM, available=True, today=TODAY):
    return S.situation(profile, today, h, zones_fn=zones_fn, level_fn=level_fn_for(level),
                       forecast_fn=forecast_fn_for(fc, available), uncertainty_fn=lambda: UNC)


def test_calm_case_says_nothing_to_report():
    r = run()
    assert r["sentence"] == "Rien à signaler sur votre forage pour les 3 prochaines semaines."
    assert r["sentence_kind"] == "calm"
    assert "aucun arrêté sur vos sites" in r["detail"] and "28/04/2022" in r["detail"]
    r2 = run(profile="ferme-vonne", h=7)
    assert r2["sentence"] == "Rien à signaler sur vos deux sites pour les 7 prochains jours."


def test_coming_restriction_has_probability_and_horizon():
    r = run(h=14, fc=RISK)
    assert r["sentence_kind"] == "forecast_risk"
    s = r["sentence"]
    assert s.startswith("Alerte probable sur votre forage d'ici 2 semaines (7 chances sur 10)")
    assert "alerte renforcée possible (4 chances sur 10)" in s  # 30-60 % -> "possible"
    assert "vigilance" not in s.lower()  # a level below the worst probable one is not repeated
    assert "fourchette à 80 % : vigilance → alerte renforcée" in r["detail"]
    assert "13/05/2022" in r["detail"]  # the date the sentence is about
    # h = 7: P(alerte) = 10 % < 30 %: not in the sentence; vigilance 50 % is only "possible"
    r7 = run(h=7, fc=RISK)
    assert r7["sentence"] == "Vigilance possible sur votre forage d'ici 7 jours (5 chances sur 10)."
    # h = 0 looks at the next 21 days
    r0 = run(h=0, fc=RISK)
    assert "d'ici 3 semaines" in r0["sentence"] and "Alerte renforcée probable" in r0["sentence"]


def test_restriction_in_force_comes_first_and_stays_apart():
    r = run(h=21, level="alerte", fc=RISK)
    assert r["sentence_kind"] == "in_force"
    s = r["sentence"]
    assert s.startswith("Alerte en vigueur sur votre forage depuis le 20 avr.")
    assert " ; alerte renforcée probable d'ici 3 semaines (7 chances sur 10)" in s
    # the forecast only counts levels worse than the one in force
    assert "alerte probable" not in s
    site = r["sites"][0]
    inf, fc = site["in_force_today"], site["forecast"]
    assert inf["level"] == "alerte" and inf["order"]["numero"] == "AP_TEST_1"
    assert inf["order"]["article"] is None and "PDF" in inf["order"]["article_note"]  # never an invented article
    assert "probability" not in inf and "horizons" not in inf
    assert "order" not in fc and "level" not in fc  # forecast fields only per horizon, never the order
    assert site["at_moment"]["kind"] == "forecast" and site["at_moment"]["probability"] == pytest.approx(0.7, abs=0.01)
    assert "arrêté AP_TEST_1 du 20/04/2022" in r["detail"]


def test_in_force_without_worse_forecast():
    r = run(h=7, level="alerte_renforcee", fc=RISK)
    assert r["sentence"] == ("Alerte renforcée en vigueur sur votre forage depuis le 20 avr. ; pas d'aggravation "
                             "probable d'ici 7 jours.")


def test_past_day_is_in_force_only():
    r = run(h=-12, level="alerte", fc=RISK)  # 17 April: before the order of 20 April
    assert r["sentence"] == "Le 17 avr. (il y a 12 jours), aucune restriction n'était en vigueur sur votre forage."
    assert r["moment"]["kind"] == "past" and "probable" not in r["sentence"]
    r2 = run(h=-5, level="alerte", fc=RISK)
    assert r2["sentence"] == "Le 24 avr. (il y a 5 jours), alerte en vigueur sur votre forage."
    assert [x["level"] for x in r2["ribbon"]["golf-forage"]][-1] == "alerte"
    assert len(r2["ribbon"]["golf-forage"]) == 15


def test_missing_forecast_is_said_never_filled():
    r = run(h=14, available=False)
    assert r["sentence"] == "Prévision indisponible pour votre forage."
    assert r["sentence_kind"] == "missing"
    assert "aucune prévision pour cette zone" in r["detail"]
    assert r["sites"][0]["at_moment"]["level"] is None and r["sites"][0]["at_moment"]["probability"] is None


def test_uncertainty_always_present():
    for h in (-3, 0, 7, 14, 21):
        for fc in (CALM, RISK):
            r = run(h=h, fc=fc)
            assert UNC in r["uncertainty"] and "2 %" in r["uncertainty"]


def test_bad_inputs():
    with pytest.raises(ValueError):
        run(h=10)  # the forecast has no 10-day horizon
    with pytest.raises(ValueError):
        run(today=date(2021, 7, 1))
    with pytest.raises(LookupError):
        run(profile="nope")


def test_chances_words():
    assert S.chances(0.7) == "7 chances sur 10"
    assert S.chances(0.98) == "plus de 9 chances sur 10"
    assert S.chances(0.02) == "moins d'1 chance sur 10"
    assert S.level_range({"vigilance": 0.98, "alerte": 0.5, "alerte_renforcee": 0.05, "crise": None}) == \
        ("vigilance", "alerte")


DEMO = ROOT / "demo_data" / "forecast" / "zone_forecast_2022.csv.gz"


@pytest.mark.skipif(not DEMO.exists() or os.getenv("NIVO_DATA_DIR") != "demo_data",
                    reason="needs NIVO_DATA_DIR=demo_data (real 2022 orders and forecast)")
def test_real_golf_and_farm():
    golf = S.situation("golf-clain", TODAY, 0)
    assert golf["sites"][0]["zone_code"] == "75_86_0031"
    assert golf["sites"][0]["in_force_today"]["level"] == "aucune"
    assert "probable" in golf["sentence"] and "chances sur 10" in golf["sentence"]
    farm = S.situation("ferme-vonne", date(2022, 5, 31), 0)
    assert farm["sentence_kind"] == "in_force" and farm["sentence"].startswith("Alerte renforcée en vigueur")
    assert "CLAIN_AP_2022_DDT_SEB_406" in farm["detail"]
