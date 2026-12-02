"""Top sentence of the main screen, core logic (src/assistant/situation.py): calm case, a coming restriction (most
likely level, its probability and horizon: the one reading of the screen), a restriction in force (in force first, its
order kept apart from the forecast; "since" = first day of the unbroken run, an order renewed at the same level does
not move it), a past day, missing forecast, the length cap; in force and forecast never mixed; uncertainty always
present. Fakes replace the data files, so these run without data/; the last test uses the committed demo_data/ when it
is there. No model call."""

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


def level_fn_for(level="aucune", since="2022-04-20", renewed_on=None, by_type=None):
    """Level `level` from `since` (order AP_TEST_1); with `renewed_on`, order AP_TEST_2 takes over at the SAME level.
    `by_type` = {zone_type: (level, since)} gives a different level per type (several sites)."""
    def level_fn(code, ztype, day):
        lvl, start = (by_type or {}).get(ztype, (level, since))
        base = {"zone_code": code, "zone_type": ztype, "source": "test"}
        if lvl == "aucune" or day.isoformat() < start:
            return {**base, "level": "aucune", "order": None, "data_date": None}
        n, d0 = ("2", renewed_on) if renewed_on and day.isoformat() >= renewed_on else ("1", start)
        order = {"numero": f"AP_TEST_{n}", "date_debut": d0, "date_fin": None, "pdf": f"https://example.org/{n}.pdf",
                 "arrete_id": n}
        return {**base, "level": lvl, "order": order, "data_date": d0}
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


def run(profile="golf-clain", h=0, level="aucune", fc=CALM, available=True, today=TODAY, **kw):
    return S.situation(profile, today, h, zones_fn=zones_fn, level_fn=level_fn_for(level, **kw),
                       forecast_fn=forecast_fn_for(fc, available), uncertainty_fn=lambda: UNC)


def test_calm_case_says_nothing_to_report():
    r = run()
    assert r["sentence"] == "Rien à signaler sur votre forage pour les 3 prochaines semaines."
    assert r["sentence_kind"] == "calm"
    assert "aucun arrêté sur vos sites" in r["detail"] and "28/04/2022" in r["detail"]
    r2 = run(profile="ferme-vonne", h=7)
    assert r2["sentence"] == "Rien à signaler sur vos deux sites pour les 7 prochains jours."


def test_coming_restriction_is_the_most_likely_level_with_its_probability():
    # RISK at 14 days: P(>=) vig .98, alerte .72, AR .35 -> exactly: aucune .02, vig .26, alerte .37, AR .35
    r = run(h=14, fc=RISK)
    assert r["sentence_kind"] == "forecast_risk"
    assert r["sentence"] == "Alerte la plus probable sur votre forage d'ici 2 semaines (37 %)."
    site = r["sites"][0]
    # one reading on the screen: the sentence says what the site badge (at_moment) says
    assert site["at_moment"]["level"] == "alerte" and S.pct(site["at_moment"]["probability"]) == "37 %"
    # the chance of reaching AT LEAST a level is only in the grey line, worded as such
    assert "au moins" not in r["sentence"] and "chances" not in r["sentence"]
    assert "au moins vigilance : plus de 9 chances sur 10" in r["detail"]
    assert "au moins alerte : 7 chances sur 10" in r["detail"]
    assert "niveau le plus probable : alerte (37 %)" in r["detail"]
    assert "fourchette à 80 % : vigilance → alerte renforcée" in r["detail"]
    assert "13/05/2022" in r["detail"]  # the date the sentence is about
    # h = 7: most likely "aucune" (50 %) -> nothing to report, the 50 % vigilance stays in the grey line
    r7 = run(h=7, fc=RISK)
    assert r7["sentence"] == "Rien à signaler sur votre forage pour les 7 prochains jours."
    assert "au moins vigilance : 5 chances sur 10" in r7["detail"]
    # h = 0 reads the 21-day horizon: exactly AR = .7 - 0 = 70 %
    r0 = run(h=0, fc=RISK)
    assert r0["sentence"] == "Alerte renforcée la plus probable sur votre forage d'ici 3 semaines (70 %)."


def test_restriction_in_force_comes_first_and_stays_apart():
    r = run(h=21, level="alerte", fc=RISK)
    assert r["sentence_kind"] == "in_force"
    assert r["sentence"] == ("Alerte en vigueur sur votre forage depuis le 20 avr. ; alerte renforcée la plus "
                             "probable d'ici 3 semaines (70 %).")
    site = r["sites"][0]
    inf, fc = site["in_force_today"], site["forecast"]
    assert inf["level"] == "alerte" and inf["order"]["numero"] == "AP_TEST_1" and inf["since"] == "2022-04-20"
    assert inf["order"]["article"] is None and "PDF" in inf["order"]["article_note"]  # never an invented article
    assert "probability" not in inf and "horizons" not in inf
    assert "order" not in fc and "level" not in fc  # forecast fields only per horizon, never the order
    assert site["at_moment"]["kind"] == "forecast" and site["at_moment"]["probability"] == pytest.approx(0.7, abs=0.01)
    assert "arrêté AP_TEST_1 du 20/04/2022" in r["detail"]


def test_order_renewed_at_same_level_keeps_the_start_of_the_run():
    # alerte since 20 April under AP_TEST_1, renewed at the same level by AP_TEST_2 on 26 April
    r = run(h=0, level="alerte", fc=CALM, renewed_on="2022-04-26")
    inf = r["sites"][0]["in_force_today"]
    assert inf["order"]["numero"] == "AP_TEST_2" and inf["order"]["date_debut"] == "2022-04-26"
    assert inf["since"] == "2022-04-20" and inf["since_open"] is False
    assert "depuis le 20 avr." in r["sentence"] and "26 avr." not in r["sentence"]
    assert "arrêté AP_TEST_2 du 26/04/2022" in r["detail"]  # the order's own date stays the order's
    # a run that reaches 1 January 2022 (first day loaded) is said open-ended, never a made-up start
    r2 = run(h=0, level="crise", since="2022-01-01", fc=CALM, today=date(2022, 1, 20))
    assert "depuis au moins le 1er janv." in r2["sentence"]


def test_in_force_without_worse_forecast():
    r = run(h=7, level="alerte_renforcee", fc=RISK)
    assert r["sentence"] == ("Alerte renforcée en vigueur sur votre forage depuis le 20 avr. ; pas d'aggravation "
                             "attendue d'ici 7 jours.")


def test_two_sites_long_sentence_is_capped():
    # farm: Les Grands Champs (forage, SOU) alerte since 20 April, Le Pré de la Vonne (rivière, SUP) AR since 26 April
    r = S.situation("ferme-vonne", TODAY, 0, zones_fn=zones_fn,
                    level_fn=level_fn_for(by_type={"SOU": ("alerte", "2022-04-20"),
                                                   "SUP": ("alerte_renforcee", "2022-04-26")}),
                    forecast_fn=forecast_fn_for(RISK), uncertainty_fn=lambda: UNC)
    assert r["sentence"] == ("Alerte renforcée en vigueur sur Le Pré de la Vonne, la plus probable aussi sur Les Grands "
                             "Champs d'ici 3 semaines (70 %).")
    assert r["sentence_words"] <= S.MAX_WORDS
    # what left the sentence is in the grey line, each level with its own start
    assert "alerte en vigueur sur Les Grands Champs depuis le 20 avr." in r["detail"]
    assert "alerte renforcée en vigueur sur Le Pré de la Vonne depuis le 26 avr." in r["detail"]


def test_past_day_is_in_force_only():
    r = run(h=-12, level="alerte", fc=RISK)  # 17 April: before the order of 20 April
    assert r["sentence"] == "Le 17 avr., aucune restriction n'était en vigueur sur votre forage."
    assert r["moment"]["kind"] == "past" and "probable" not in r["sentence"]
    r2 = run(h=-5, level="alerte", fc=RISK)
    assert r2["sentence"] == "Le 24 avr., alerte en vigueur sur votre forage."
    assert [x["level"] for x in r2["ribbon"]["golf-forage"]][-1] == "alerte"
    assert len(r2["ribbon"]["golf-forage"]) == 15
    # several sites: same naming rule as today (every level in force, worst first)
    r3 = S.situation("ferme-vonne", TODAY, -1, zones_fn=zones_fn,
                     level_fn=level_fn_for(by_type={"SOU": ("alerte", "2022-04-20"),
                                                    "SUP": ("alerte_renforcee", "2022-04-26")}),
                     forecast_fn=forecast_fn_for(RISK), uncertainty_fn=lambda: UNC)
    assert r3["sentence"] == ("Le 28 avr., alerte renforcée en vigueur sur Le Pré de la Vonne et alerte "
                              "sur Les Grands Champs.")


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
    assert S.pct(0.725) == "73 %"  # half up, as the web app rounds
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
    assert golf["sentence"] == "Alerte la plus probable sur votre forage d'ici 3 semaines (73 %)."
    g14 = S.situation("golf-clain", TODAY, 14)
    assert g14["sentence"] == "Alerte la plus probable sur votre forage d'ici 2 semaines (51 %)."
    assert g14["sites"][0]["at_moment"]["level"] == "alerte"
    farm = S.situation("ferme-vonne", date(2022, 5, 31), 0)
    assert farm["sentence_kind"] == "in_force" and farm["sentence"].startswith("Alerte renforcée en vigueur")
    assert farm["sentence_words"] <= S.MAX_WORDS
    assert "CLAIN_AP_2022_DDT_SEB_406" in farm["detail"]
    # Les Grands Champs (75_86_0012 SOU): alerte under order 379 from 20 May, renewed by order 406 on 26 May
    p1 = next(s for s in farm["sites"] if s["parcel_id"] == "vonne-p1")["in_force_today"]
    assert p1["order"]["date_debut"] == "2022-05-26" and p1["since"] == "2022-05-20"
    golf_jun = S.situation("golf-clain", date(2022, 6, 20), 0)  # alerte since 20 May (orders 379, 406, 414)
    assert "depuis le 20 mai" in golf_jun["sentence"]
