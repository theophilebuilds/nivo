"""Allocation view, core logic: strictest-measure summary; today and forecast computed apart, each at its own level and
date (season switch); public-network rows only under the public-network use; volume affected = 0 when the forecast
measure is not restrictive; BNPE usage mapping and point-in-polygon; /allocation needs `today`. No model call."""

import sys
from datetime import date
from pathlib import Path

import pandas as pd
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.assistant import allocation as AL  # noqa: E402
from src.assistant import context as C  # noqa: E402
from src.assistant.schema import RuleRow  # noqa: E402
from src.collecte import bnpe_zones as B  # noqa: E402

ZONE = "75_86_0099"
SPRING = "Gestion de printemps Du 1er avril au 3ème dimanche de juin"
SUMMER = "Gestion d’été du 3ème dimanche de juin au 31 octobre"


def row(rule_id, **kw):
    base = {"rule_id": rule_id,
            "source": {"doc_type": "arrete_cadre", "doc_id": "29791", "doc_numero": "CADRE_TEST", "pdf": "data/x.pdf",
                       "page": 1, "article": "Annexe 2", "source_excerpt": "texte de test assez long"},
            "zone_codes": [ZONE], "applies_to_all_zones": False, "levels": ["alerte"],
            "water_use": "irrigation_agricole", "use_text": "irrigation", "measure": "restreint",
            "measure_text": "test"}
    base["source"].update(kw.pop("source", {}))
    base.update(kw)
    return RuleRow.model_validate(base)


# ---------- summary ----------

def test_strictest_measure_is_summarised_and_all_articles_kept():
    rows = [row("a", measure="autorise", source={"article": "Article 1"}),
            row("b", measure="restreint", volume_reduction_pct=30, measure_text="réduction de 30 % du volume hebdomadaire",
                source={"article": "Article 2"}),
            row("c", measure="interdit", time_slots_forbidden=[{"start": "11:00", "end": "18:00"}],
                source={"article": "Article 3"}),
            row("d", measure="sensibilisation", source={"article": "Article 4"})]
    b = AL.summarise([(r, "none") for r in rows], "irrigation_agricole")
    assert b["measure"] == "interdit"
    assert b["summary"] == "interdit 11h-18h"
    assert [a["article"] for a in b["articles"]] == ["Article 1", "Article 2", "Article 3", "Article 4"]
    assert b["rule_ids"] == ["a", "b", "c", "d"]
    # a full ban beats a ban on time slots
    b2 = AL.summarise([(rows[2], "none"), (row("e", measure="interdit"), "none")], "irrigation_agricole")
    assert b2["summary"] == "interdit"
    # restreint with a volume cut
    b3 = AL.summarise([(rows[0], "none"), (rows[1], "none")], "irrigation_agricole")
    assert (b3["measure"], b3["summary"]) == ("restreint", "-30 % du volume hebdomadaire")
    # no row -> never guessed
    assert AL.summarise([], "industrie") == {"measure": None, "summary": "pas de règle trouvée", "articles": [],
                                             "rule_ids": []}


# ---------- today vs forecast, season switch ----------

def _setup(monkeypatch, today_level, fc_level, fdate_iso):
    order = {"numero": "AR_TEST", "arrete_id": "99999", "arrete_cadre_id": "29791", "date_debut": "2022-06-01",
             "date_fin": "2022-06-15", "pdf": "x.pdf"}
    monkeypatch.setattr(C, "level_in_force", lambda code, t, d: {"level": today_level, "order": order,
                                                                  "source": "test", "data_date": None})
    monkeypatch.setattr(AL, "framework_docs", lambda code, t: {"29791"})
    monkeypatch.setattr(AL, "zone_forecast", lambda code, today, h: {
        "has_forecast": fc_level is not None, "level": fc_level, "probability": 0.6 if fc_level else None,
        "date": fdate_iso, "horizon_days": h, "data_date": None, "note": None, "source": "test"})
    monkeypatch.setattr(C, "uncertainty_note", lambda: "incertitude test.")


def test_today_and_forecast_at_their_own_level_and_date(monkeypatch):
    rows = [row("spring_alerte", levels=["alerte"], period_text=SPRING, volume_reduction_pct=50,
                measure_text="50 % de réduction du volume hebdomadaire"),
            row("summer_alerte", levels=["alerte"], period_text=SUMMER, volume_reduction_pct=30,
                measure_text="30 % de réduction du volume hebdomadaire"),
            row("spring_crise", levels=["crise"], period_text=SPRING, volume_reduction_pct=60),
            row("summer_crise", levels=["crise"], period_text=SUMMER, measure="interdit")]
    # today 2022-06-10 (spring, alerte); forecast h=14 -> 2022-06-24, after the 3rd Sunday of June (summer, crise)
    _setup(monkeypatch, "alerte", "crise", "2022-06-24")
    out = AL.allocation(date(2022, 6, 10), 14, rows=rows, bnpe_path=Path("/nonexistent.json"),
                        zones=[(ZONE, "SOU", "Zone test")])
    assert out["forecast_date"] == "2022-06-24"
    z = out["zones"][0]
    assert z["in_force_today"]["level"] == "alerte" and z["forecast"]["level"] == "crise"
    irr = next(u for u in z["uses"] if u["use"] == "irrigation_agricole")
    assert irr["today"]["rule_ids"] == ["spring_alerte"]
    assert irr["today"]["summary"] == "-50 % du volume hebdomadaire (printemps)"
    assert irr["forecast"]["rule_ids"] == ["summer_crise"]
    assert irr["forecast"]["measure"] == "interdit"
    assert irr["change"] == "plus strict"


def test_season_switch_on_third_sunday_of_june():
    r_spring, r_summer = row("s", period_text=SPRING), row("e", period_text=SUMMER)
    assert AL.row_period(r_spring, date(2022, 6, 19)) == "season"      # 3rd Sunday of June 2022, last spring day
    assert AL.row_period(r_summer, date(2022, 6, 19)) is None
    assert AL.row_period(r_spring, date(2022, 6, 20)) is None
    assert AL.row_period(r_summer, date(2022, 6, 20)) == "season"
    assert AL.row_period(row("u", period_text="période d’alerte et de crise"), date(2022, 7, 1)) == "unresolved"


def test_no_order_today_and_no_forecast(monkeypatch):
    rows = [row("x", levels=["alerte"])]
    _setup(monkeypatch, "aucune", None, "2022-05-20")
    monkeypatch.setattr(C, "level_in_force", lambda code, t, d: {"level": "aucune", "order": None, "source": "t",
                                                                  "data_date": None})
    out = AL.allocation(date(2022, 4, 29), 21, rows=rows, bnpe_path=Path("/nonexistent.json"),
                        zones=[(ZONE, "SOU", "Zone test")])
    irr = next(u for u in out["zones"][0]["uses"] if u["use"] == "irrigation_agricole")
    assert irr["today"]["measure"] == "aucune_restriction"
    assert irr["forecast"]["measure"] is None and irr["change"] == "pas de prévision"
    assert irr["volume_affected_by_forecast_m3"] is None


# ---------- public network ----------

def test_network_rows_only_under_public_network_use(monkeypatch):
    net = row("net_golf", water_use="golfs_terrains_sport", measure="interdit",
              source={"article": "Annexe 4 (Article 4.3)"}, applies_to_all_zones=True, zone_codes=[])
    env = row("env_golf", water_use="golfs_terrains_sport", measure="restreint",
              time_slots_forbidden=[{"start": "08:00", "end": "20:00"}])
    _setup(monkeypatch, "alerte", "alerte", "2022-05-20")
    out = AL.allocation(date(2022, 4, 29), 21, rows=[net, env], bnpe_path=Path("/nonexistent.json"),
                        zones=[(ZONE, "SUP", "Zone test")])
    uses = {u["use"]: u for u in out["zones"][0]["uses"]}
    assert uses["golfs_terrains_sport"]["today"]["rule_ids"] == ["env_golf"]
    assert uses["golfs_terrains_sport"]["today"]["summary"] == "restreint : interdit 8h-20h"
    assert uses[AL.NETWORK_USE]["today"]["rule_ids"] == ["net_golf"]
    # a mixed group: never one strictest badge for the row
    assert uses[AL.NETWORK_USE]["today"]["measure"] == "selon_usage"
    assert uses[AL.NETWORK_USE]["today"]["strictest_measure"] == "interdit"
    assert uses[AL.NETWORK_USE]["today"]["by_measure"] == [{"measure": "interdit",
                                                            "uses": ["arrosage des golfs et terrains de sport"]}]
    assert uses[AL.NETWORK_USE]["forecast"]["rule_ids"] == ["net_golf"]
    for u, x in uses.items():
        if u != AL.NETWORK_USE:
            assert "net_golf" not in x["today"]["rule_ids"] + x["forecast"]["rule_ids"]


# ---------- volumes ----------

def test_volume_affected_only_when_forecast_measure_restricts():
    assert AL.volume_affected(1000, {"measure": "restreint"}, True) == 1000
    assert AL.volume_affected(1000, {"measure": "interdit"}, True) == 1000
    assert AL.volume_affected(1000, {"measure": "sensibilisation"}, True) == 0
    assert AL.volume_affected(1000, {"measure": "autorise"}, True) == 0
    assert AL.volume_affected(1000, {"measure": "aucune_restriction"}, True) == 0
    assert AL.volume_affected(1000, {"measure": None}, True) is None        # no rule: cannot tell
    assert AL.volume_affected(1000, {"measure": "interdit"}, False) is None  # no forecast
    assert AL.volume_affected(None, {"measure": "interdit"}, True) is None  # use not in BNPE


def test_network_volume_counts_only_when_drinking_water_supply_is_restricted():
    pot = AL.A.USE_LABEL["eau_potable"]
    only_uses = {"measure": "interdit", "by_measure": [{"measure": "interdit", "uses": ["lavage des véhicules"]},
                                                       {"measure": "autorise", "uses": [pot]}]}
    vol, note = AL.network_volume_affected(500, only_uses, True)
    assert vol is None and "non chiffré" in note
    supply = {"measure": "restreint", "by_measure": [{"measure": "restreint", "uses": [pot]}]}
    assert AL.network_volume_affected(500, supply, True) == (500, None)
    assert AL.network_volume_affected(500, {"measure": "sensibilisation", "by_measure": []}, True) == (0, None)


def test_network_row_reports_supply_measure_and_no_single_badge():
    pot = row("pot", water_use="eau_potable", measure="autorise", source={"article": "Annexe 4"})
    wash = row("wash", water_use="lavage_vehicules", measure="interdit", source={"article": "Annexe 4"})
    b = AL.summarise([(pot, "none"), (wash, "none")], AL.NETWORK_USE)
    assert b["measure"] == "selon_usage" and b["strictest_measure"] == "interdit"
    assert b["supply_measure"] == "autorise"
    assert AL.network_volume_affected(500, b, True) == (None, AL.NETWORK_VOLUME_NOTE)


def test_seasonal_cut_named_apart_from_article_without_period():
    spring = row("sp", period_text=SPRING, volume_reduction_pct=50, measure_text="VHR -50 % hebdomadaire")
    noper = row("np", volume_reduction_pct=30, measure_text="VHR -30 % hebdomadaire")
    b = AL.summarise([(noper, "none"), (spring, "season")], "irrigation_agricole")
    assert b["summary"] == "-50 % du volume hebdomadaire (printemps) ; -30 % (article sans période)"
    assert b["strictest_rule_ids"][0] == "sp"


def test_totals_null_when_nothing_assessed(monkeypatch, tmp_path):
    import json
    f = tmp_path / "bnpe.json"
    f.write_text(json.dumps({"source": "Hub'Eau prélèvements (BNPE), volume annuel 2022", "use_notes": {},
                             "zones": [{"zone_code": ZONE, "zone_type": "SOU", "use": "irrigation_agricole",
                                        "volume_m3": 1000, "n_points": 1, "year": 2022, "source": "x"}]}))
    _setup(monkeypatch, "alerte", None, "2022-05-20")  # no forecast -> nothing assessed
    out = AL.allocation(date(2022, 4, 29), 21, rows=[row("x")], bnpe_path=f, zones=[(ZONE, "SOU", "Zone test")])
    t = out["totals"]["irrigation_agricole"]
    assert t["volume_2022_m3"] == 1000 and t["volume_affected_by_forecast_m3"] is None
    assert t["volume_assessed_m3"] == 0 and t["volume_not_assessed_m3"] == 1000
    _setup(monkeypatch, "alerte", "alerte", "2022-05-20")
    out = AL.allocation(date(2022, 4, 29), 21, rows=[row("x")], bnpe_path=f, zones=[(ZONE, "SOU", "Zone test")])
    t = out["totals"]["irrigation_agricole"]
    assert t["volume_affected_by_forecast_m3"] == 1000 and t["volume_assessed_m3"] == 1000


def test_bnpe_usage_mapping():
    assert B.map_usage("IRRIGATION") == ("irrigation_agricole", None)
    assert B.map_usage("INDUSTRIE et ACTIVITES ECONOMIQUES (hors irrigation, hors énergie)") == ("industrie", None)
    assert B.map_usage("EAU POTABLE") == ("reseau_public_aep", None)
    for lib in ("ENERGIE", "EAU TURBINEE (barrage)"):
        use, why = B.map_usage(lib)
        assert use is None and why
    assert B.zone_type_of("CONT") == "SUP" and B.zone_type_of("SOUT") == "SOU" and B.zone_type_of("LIT") is None


def test_bnpe_point_in_polygon_by_water_body_type():
    zones = [{"code": "Z1", "type": "SUP", "name": "", "geom": box(0, 0, 1, 1)},
             {"code": "Z1", "type": "SOU", "name": "", "geom": box(0, 0, 1, 1)},
             {"code": "Z2", "type": "SOU", "name": "", "geom": box(1, 0, 2, 1)}]
    chron = pd.DataFrame([
        {"code_ouvrage": "A", "annee": 2022, "volume": 100.0, "libelle_usage": "IRRIGATION", "longitude": 0.5, "latitude": 0.5},
        {"code_ouvrage": "B", "annee": 2022, "volume": 200.0, "libelle_usage": "IRRIGATION", "longitude": 1.5, "latitude": 0.5},
        {"code_ouvrage": "C", "annee": 2022, "volume": 50.0, "libelle_usage": "EAU POTABLE", "longitude": 1.5, "latitude": 0.5},
        {"code_ouvrage": "D", "annee": 2022, "volume": 7.0, "libelle_usage": "IRRIGATION", "longitude": 5.0, "latitude": 5.0},
        {"code_ouvrage": "E", "annee": 2022, "volume": 9e9, "libelle_usage": "EAU TURBINEE (barrage)", "longitude": 0.5, "latitude": 0.5},
        {"code_ouvrage": "A", "annee": 2021, "volume": 999.0, "libelle_usage": "IRRIGATION", "longitude": 0.5, "latitude": 0.5},
    ])
    ouv = [{"code_ouvrage": "A", "code_type_milieu": "CONT"}, {"code_ouvrage": "B", "code_type_milieu": "SOUT"},
           {"code_ouvrage": "C", "code_type_milieu": "SOUT"}, {"code_ouvrage": "D", "code_type_milieu": "SOUT"},
           {"code_ouvrage": "E", "code_type_milieu": "CONT"}]
    out = B.aggregate(chron, ouv, zones, 2022)
    cells = {(c["zone_code"], c["zone_type"], c["use"]): c["volume_m3"] for c in out["zones"]}
    assert cells == {("Z1", "SUP", "irrigation_agricole"): 100, ("Z2", "SOU", "irrigation_agricole"): 200,
                     ("Z2", "SOU", "reseau_public_aep"): 50}
    assert out["unassigned"] == {"irrigation_agricole": {"volume_m3": 7, "n_points": 1}}
    assert out["excluded"]["EAU TURBINEE (barrage)"]["volume_m3"] == 9e9
    assert out["totals"]["irrigation_agricole"] == {"volume_m3": 307, "assigned_m3": 300, "unassigned_m3": 7,
                                                    "n_points": 3}
    assert all(c["year"] == 2022 and "BNPE" in c["source"] for c in out["zones"])


# ---------- API ----------

def test_allocation_endpoint_requires_today():
    from fastapi.testclient import TestClient

    from api.main import app
    c = TestClient(app)
    assert c.get("/allocation").status_code == 422
    assert c.get("/allocation?today=2021-07-01").status_code == 400
    assert c.get("/allocation?today=2022-07-01&h=5").status_code == 400
