"""Answer stage, core logic: parcel -> alert zone -> order in force -> matching rule rows; deterministic answers without
a model call; citation post-check; forecast kept apart with its uncertainty. No real model is ever called here."""

import sys
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import llm  # noqa: E402
from src.assistant import answer as A  # noqa: E402
from src.assistant import context as C  # noqa: E402
from src.assistant.schema import RuleRow  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "rules_sample.json"
MAY20 = date(2022, 5, 20)


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    """Any real model call fails the test."""
    def boom(*a, **k):
        raise AssertionError("a real model was called")
    monkeypatch.setattr(llm, "chat", boom)
    monkeypatch.setattr(llm, "missing", lambda name: [])


class FakeChat:
    def __init__(self, text):
        self.text, self.calls = text, []

    def __call__(self, name, messages, **kw):
        self.calls.append((name, messages, kw))
        return {"model": "fake-model", "text": self.text, "latency_s": 0.01, "prompt_tokens": 100,
                "completion_tokens": 20, "cost_usd": None}


GOOD = ('{"answer": "En vigueur le 20/05/2022 : oui sous conditions, pas entre 11h et 18h (article 2 de l\'arrêté '
        'N° CLAIN_AP_2022_DDT_SEB_379). Prévision : alerte probable, incertitude forte.", '
        '"allowed": "sous_conditions", "articles": ["Article 2"]}')


def rules():
    return A.load_rules(FIXTURE)


def row(**kw):
    base = {"rule_id": "t", "source": {"doc_type": "arrete_restriction", "doc_id": "29847",
                                       "doc_numero": "N", "pdf": "data/x.pdf", "page": 1, "article": "Article 2",
                                       "source_excerpt": "texte de test assez long"},
            "zone_codes": ["75_86_0012"], "applies_to_all_zones": False, "levels": ["alerte"],
            "water_use": "irrigation_agricole", "use_text": "irrigation", "measure": "restreint",
            "measure_text": "test"}
    src = kw.pop("source", {})
    base["source"].update(src)
    base.update(kw)
    return RuleRow.model_validate(base)


# ---------- parcel -> zone ----------

@pytest.mark.parametrize("parcel", [p for prof in C.load_profiles()["profiles"] for p in prof["parcels"]],
                         ids=lambda p: p["parcel_id"])
def test_parcel_point_gives_expected_zone_by_type(parcel):
    pz = C.parcel_zones(parcel)
    assert [(z["code"], z["type"]) for z in pz["zones"]] == [(parcel["expected_zone"], parcel["expected_zone_type"])]
    assert pz["note"] is None
    assert len(pz["candidates"]) == 2  # SUP and SOU share the polygon; the water source picks one


def test_profiles_are_flagged_fictitious():
    assert C.load_profiles()["fictitious"] is True


def test_no_zone_of_the_type_uses_all_candidates_and_says_so():
    p = dict(C.get_parcel(parcel_id="vonne-p1")[1], water_source="inconnue")
    pz = C.parcel_zones(p)
    assert {z["type"] for z in pz["zones"]} == {"SUP", "SOU"} and "toutes sont prises en compte" in pz["note"]


def test_default_parcel_is_first_profile_first_parcel():
    prof, par = C.get_parcel()
    assert (prof["profile_id"], par["parcel_id"]) == ("ferme-vonne", "vonne-p1")
    with pytest.raises(LookupError):
        C.get_parcel("nope")


# ---------- level in force ----------

LEVELS = [
    {"arrete_id": "1", "numero": "A1", "date_debut": "2022-05-13", "date_fin": "2022-05-20", "zone_code": "Z",
     "zone_type": "SOU", "niveau": "vigilance", "pdf": "a1.pdf", "arrete_cadre_id": "29791"},
    {"arrete_id": "2", "numero": "A2", "date_debut": "2022-05-20", "date_fin": "2022-05-25", "zone_code": "Z",
     "zone_type": "SOU", "niveau": "alerte", "pdf": "a2.pdf", "arrete_cadre_id": "29791"},
    {"arrete_id": "3", "numero": "A3", "date_debut": "2022-07-01", "date_fin": "", "zone_code": "Z",
     "zone_type": "SOU", "niveau": "crise", "pdf": "a3.pdf", "arrete_cadre_id": "29791"},
    {"arrete_id": "4", "numero": "A4", "date_debut": "2022-05-01", "date_fin": "2022-05-30", "zone_code": "Z",
     "zone_type": "SUP", "niveau": "crise", "pdf": "a4.pdf", "arrete_cadre_id": "29791"},
]


def test_overlapping_orders_latest_start_wins():
    r = C.level_in_force("Z", "SOU", MAY20, rows=LEVELS)
    assert r["level"] == "alerte" and r["order"]["numero"] == "A2" and r["data_date"] == "2022-05-20"
    assert C.level_in_force("Z", "SOU", date(2022, 5, 19), rows=LEVELS)["level"] == "vigilance"


def test_no_order_is_aucune_and_open_end_date():
    assert C.level_in_force("Z", "SOU", date(2022, 6, 10), rows=LEVELS)["level"] == "aucune"
    assert C.level_in_force("Z", "SOU", date(2022, 6, 10), rows=LEVELS)["order"] is None
    assert C.level_in_force("Z", "SOU", date(2022, 12, 1), rows=LEVELS)["level"] == "crise"  # empty date_fin = open
    assert C.level_in_force("Z", "SUP", MAY20, rows=LEVELS)["level"] == "crise"  # per zone type


def test_level_in_force_real_data_vonne():
    # VigiEau: 29846 (vigilance, ..2022-05-20) and 29847 (alerte, 2022-05-20..) both cover 20 May for Vonne SOU
    r = C.level_in_force("75_86_0012", "SOU", MAY20)
    assert r["level"] == "alerte" and r["order"]["arrete_id"] == "29847"
    assert C.level_in_force("75_86_0012", "SOU", date(2022, 4, 29))["level"] == "aucune"


def test_governing_docs_include_cadre_and_its_duplicate():
    docs = C.governing_docs({"arrete_id": "30581", "arrete_cadre_id": "30005"})
    assert docs == {"30581", "30005", "29791"}


# ---------- water use ----------

@pytest.mark.parametrize("q, use", [
    ("Puis-je irriguer mon maïs demain ?", "irrigation_agricole"),
    ("Arroser le maïs à l'enrouleur ?", "irrigation_agricole"),
    ("Et en goutte-à-goutte ?", "micro_irrigation"),
    ("Puis-je abreuver mes vaches ?", "abreuvement"),
    ("Je dois laver le matériel", "prelevement_agricole_autre"),
    ("Puis-je arroser mon potager ?", "arrosage_jardins_espaces_verts"),
    ("Qu'est-ce que je risque ?", None),
])
def test_detect_use(q, use):
    assert A.detect_use(q)[0] == use


# ---------- rule selection ----------

GOV = {"29847", "29791"}


def test_selection_by_zone_level_use_period():
    rs = [row(rule_id="ok"),
          row(rule_id="other_zone", zone_codes=["75_86_0031"]),
          row(rule_id="other_level", levels=["crise"]),
          row(rule_id="other_use", water_use="abreuvement"),
          row(rule_id="not_yet", start_date="2022-05-23"),
          row(rule_id="ended", end_date="2022-05-19"),
          row(rule_id="particulier", user_types=["particulier"]),
          row(rule_id="old_order", source={"doc_id": "29846"}),
          row(rule_id="summer", period_text="été : du 3eme dimanche de juin (minuit) au 31 octobre inclus"),
          row(rule_id="spring", period_text="printemps : du 1er avril au 3eme dimanche de juin inclus (minuit)"),
          row(rule_id="free_text", period_text="pendant la période d'étiage"),
          row(rule_id="all_uses", water_use="tous_prelevements"),
          row(rule_id="drip", water_use="micro_irrigation")]
    got = {r.rule_id: ps for r, ps in A.select_rows(rs, "75_86_0012", "alerte", MAY20, "irrigation_agricole", GOV)}
    assert set(got) == {"ok", "spring", "free_text", "all_uses", "drip"}
    assert got["free_text"] == "unresolved" and got["spring"] == "period_text"


def test_selection_applies_to_all_zones_needs_governing_order():
    cadre = {"doc_type": "arrete_cadre", "doc_id": "29791"}
    rs = [row(rule_id="cadre_all", zone_codes=[], applies_to_all_zones=True, source=cadre),
          row(rule_id="other_cadre_all", zone_codes=[], applies_to_all_zones=True,
              source={"doc_type": "arrete_cadre", "doc_id": "29769"}),
          row(rule_id="cadre_named", zone_codes=["75_86_0012"], source={"doc_type": "arrete_cadre", "doc_id": "29769"})]
    got = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0012", "alerte", MAY20, "irrigation_agricole", GOV)]
    assert sorted(got) == ["cadre_all", "cadre_named"]
    # governed through the duplicate framework order 30005 (= 29791)
    gov = C.governing_docs({"arrete_id": "30581", "arrete_cadre_id": "30005"})
    got = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0012", "alerte", MAY20, "irrigation_agricole", gov)]
    assert "cadre_all" in got


def test_unknown_use_takes_every_use_bounded():
    rs = [row(rule_id=f"r{i}", water_use=u) for i, u in enumerate(["abreuvement", "lavage_vehicules", "fontaines"] * 7)]
    got = A.select_rows(rs, "75_86_0012", "alerte", MAY20, None, GOV)
    assert len(got) == A.MAX_ROWS


def test_fixture_follows_schema_and_selects_time_slot_rows():
    rs = rules()
    got = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0012", "alerte", MAY20, "irrigation_agricole", GOV)]
    assert got == ["fixture-29847-art2-p4-horaire", "fixture-29847-art2-p4-goutte"]
    # Clain amont groundwater: the -50 % rule starts on 23 May
    got = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0031", "alerte", date(2022, 5, 24), "irrigation_agricole",
                                               GOV)]
    assert "fixture-29847-art2-p3-clain-amont-nappe" in got
    got = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0031", "alerte", MAY20, "irrigation_agricole", GOV)]
    assert "fixture-29847-art2-p3-clain-amont-nappe" not in got


# ---------- deterministic answers: no model call ----------

def test_no_matching_row_is_deterministic_without_model_call():
    fake = FakeChat(GOOD)
    out = A.answer("Puis-je abreuver mes vaches ?", parcel_id="vonne-p1", day=MAY20, chat=fake, rules=rules())
    assert fake.calls == []
    assert out["status"] == "no_matching_rule" and out["allowed"] == "inconnu"
    assert "aucune règle" in out["answer"] and out["in_force_today"]["level"] == "alerte"
    assert out["model"] is None and out["tokens"]["total"] == 0 and out["rows_used"] == []


def test_level_aucune_is_deterministic_without_model_call():
    fake = FakeChat(GOOD)
    out = A.answer("Puis-je irriguer mon maïs ?", chat=fake, rules=rules())  # defaults: vonne-p1, 2022-04-29
    assert fake.calls == []
    assert out["status"] == "no_order_in_force" and out["day"] == "2022-04-29"
    assert out["in_force_today"]["level"] == "aucune" and "aucun arrêté de restriction" in out["answer"]


def test_missing_rules_table_says_so_without_model_call(monkeypatch, tmp_path):
    monkeypatch.setenv("NIVO_RULES_FILE", str(tmp_path / "absent.json"))
    fake = FakeChat(GOOD)
    out = A.answer("Puis-je irriguer mon maïs ?", parcel_id="vonne-p1", day=MAY20, chat=fake)
    assert fake.calls == [] and out["status"] == "rules_table_missing"
    assert "pas encore construite" in out["answer"]


# ---------- model path and post-checks ----------

def test_model_answer_uses_rows_and_passes_citation_check():
    fake = FakeChat(GOOD)
    out = A.answer("Puis-je irriguer mon maïs demain ?", parcel_id="vonne-p1", day=MAY20, chat=fake, rules=rules())
    assert len(fake.calls) == 1
    name, messages, kw = fake.calls[0]
    assert name == "nebius" and kw["temperature"] == 0 and kw["max_tokens"] <= 1000
    assert "11h et 18h" in messages[1]["content"]  # the rows' text, never the PDF
    assert "fixture-29847-art2-p3-clain-amont-nappe" not in messages[1]["content"]  # only the matching rows
    assert out["allowed"] == "sous_conditions" and out["citation_check"] == "ok"
    assert out["rows_used"] == ["fixture-29847-art2-p4-horaire", "fixture-29847-art2-p4-goutte"]
    assert out["in_force_today"]["order"]["article"] == "Article 2"
    assert {c["article"] for c in out["citations"]} == {"Article 2"} and out["tokens"]["total"] == 120


def test_citation_check_flags_article_not_in_rows():
    bad = GOOD.replace("article 2", "article 7").replace('["Article 2"]', '["Article 7"]')
    out = A.answer("Puis-je irriguer mon maïs ?", parcel_id="vonne-p1", day=MAY20, chat=FakeChat(bad), rules=rules())
    assert out["citation_check"] == "failed"
    assert any("article 7" in p for p in out["citation_problems"])
    assert "citation non vérifiée" in out["answer"]  # kept, but marked


def test_citation_check_unit():
    rs = rules()[:1]
    assert A.check_citations(["Article 2"], "selon l'art. 2", rs)[0] == "ok"
    assert A.check_citations([], "texte", rs)[0] == "failed"
    assert A.check_citations(["Article 2"], "voir l'annexe 3", rs)[0] == "failed"


def test_allowed_outside_enum_becomes_inconnu():
    out = A.answer("Puis-je irriguer ?", parcel_id="vonne-p1", day=MAY20,
                   chat=FakeChat(GOOD.replace('"sous_conditions"', '"peut-être"')), rules=rules())
    assert out["allowed"] == "inconnu"


def test_non_json_model_output_is_flagged():
    out = A.answer("Puis-je irriguer ?", parcel_id="vonne-p1", day=MAY20, chat=FakeChat("Oui bien sûr."),
                   rules=rules())
    assert out["allowed"] == "inconnu" and out["citation_check"] == "failed"


# ---------- forecast kept apart, with its uncertainty ----------

def test_forecast_is_separate_and_carries_uncertainty():
    out = A.answer("Puis-je irriguer mon maïs demain ?", parcel_id="vonne-p1", day=MAY20, chat=FakeChat(GOOD),
                   rules=rules())
    fc, inf = out["forecast"], out["in_force_today"]
    assert not {"p_ge_alerte", "uncertainty", "horizons"} & set(inf)
    assert fc["horizon_days"] == 21 and fc["p_ge_alerte"] is not None
    assert "trop sûres" in fc["uncertainty"] and "74" in fc["uncertainty"]
    assert fc["data_date"] and fc["issued_on"] == "2022-05-20"


def test_missing_forecast_part_is_added_deterministically():
    no_fc = GOOD.replace(" Prévision : alerte probable, incertitude forte.", "")
    out = A.answer("Puis-je irriguer ?", parcel_id="vonne-p1", day=MAY20, chat=FakeChat(no_fc), rules=rules())
    assert "Prévision Nivo" in out["answer"] and "trop sûres" in out["answer"]


def test_deterministic_answer_carries_forecast_and_uncertainty():
    out = A.answer("Puis-je irriguer mon maïs ?", rules=rules(), chat=FakeChat(GOOD))
    assert "Prévision" in out["answer"] and "trop sûres" in out["answer"]


def test_zone_without_forecast():
    fc = C.forecast_for("75_86_9999", MAY20)
    assert fc["available"] is False and fc["p_ge_alerte"] is None and fc["uncertainty"].startswith("Pas de prévision")


# ---------- model availability and API ----------

def test_unconfigured_baseline_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(llm, "missing", lambda name: ["BASELINE_API_KEY"] if name == "baseline" else [])
    with pytest.raises(A.ModelUnavailable, match="BASELINE_API_KEY"):
        A.answer("Puis-je irriguer ?", parcel_id="vonne-p1", day=MAY20, model="baseline", chat=FakeChat(GOOD),
                 rules=rules())


def test_api_ask_validation_and_errors(monkeypatch):
    from fastapi import HTTPException

    from api import main
    with pytest.raises(ValidationError):
        main.AskRequest(question="   ")
    with pytest.raises(ValidationError):
        main.AskRequest(question="ok", model="gpt")
    monkeypatch.setattr(llm, "missing", lambda name: ["BASELINE_API_KEY"])
    monkeypatch.setenv("NIVO_RULES_FILE", str(FIXTURE))
    with pytest.raises(HTTPException) as e:
        main.ask(main.AskRequest(question="Puis-je irriguer ?", day="2022-05-20", model="baseline"))
    assert e.value.status_code == 503
    with pytest.raises(HTTPException) as e:
        main.ask(main.AskRequest(question="Puis-je irriguer ?", profile_id="nope"))
    assert e.value.status_code == 404
    out = main.ask(main.AskRequest(question="Puis-je irriguer ?"))  # defaults, level aucune: no model needed
    assert out["sample"] is False and out["status"] == "no_order_in_force"


def test_selection_respects_resource_type():
    """A river-only row (SUP) is never served to a groundwater parcel (SOU), and vice versa; an untyped row serves both."""
    rs = [row(rule_id="river", resource_types=["SUP"]), row(rule_id="ground", resource_types=["SOU"]),
          row(rule_id="both")]
    sou = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0012", "alerte", MAY20, "irrigation_agricole", GOV,
                                              resource_type="SOU")]
    sup = [r.rule_id for r, _ in A.select_rows(rs, "75_86_0012", "alerte", MAY20, "irrigation_agricole", GOV,
                                              resource_type="SUP")]
    assert "river" not in sou and "ground" in sou and "both" in sou
    assert "ground" not in sup and "river" in sup and "both" in sup


def test_public_network_annex_rows_never_served_to_farm_parcels():
    """DDT 86 framework orders: Annexe 4 = water from the public drinking-water network, not river/groundwater."""
    base = row(rule_id="a3")
    a4 = base.model_copy(update={"rule_id": "a4", "source": base.source.model_copy(
        update={"doc_type": "arrete_cadre", "doc_id": "29791", "article": "Annexe 4"})})
    a3 = base.model_copy(update={"rule_id": "a3c", "source": base.source.model_copy(
        update={"doc_type": "arrete_cadre", "doc_id": "29791", "article": "Annexe 3"})})
    assert A.is_network_supply(a4) and not A.is_network_supply(a3)
    got = [r.rule_id for r, _ in A.select_rows([a4, a3], "75_86_0012", "alerte", MAY20, "irrigation_agricole", GOV)]
    assert "a4" not in got and "a3c" in got
