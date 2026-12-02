"""Advisor (src/assistant/advisor.py): understanding validation and the clarification turn, facts gathered by code
(season on each side of 2022-06-19/20), citation and number verification with one retry then a deterministic
fallback, the no-rule path without model call, the forecast always with its uncertainty, and the WhatsApp webhook
passing the conversation id. No real model is ever called: every model reply is scripted."""

import asyncio
import base64
import hashlib
import hmac
import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import llm  # noqa: E402
from src.assistant import advisor as AD  # noqa: E402
from src.assistant import answer as A  # noqa: E402
from src.assistant import context as C  # noqa: E402
from src.assistant.conversation import Store  # noqa: E402
from src.assistant.schema import RuleRow  # noqa: E402

FARM = C.get_parcel("ferme-vonne")[0]
GOLF = C.get_parcel("golf-clain")[0]


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a real model was called")
    monkeypatch.setattr(llm, "chat", boom)
    monkeypatch.setattr(llm, "missing", lambda name: [])


class Script:
    """Scripted model: returns the given texts in order and records every call."""

    def __init__(self, *texts):
        self.texts, self.calls = list(texts), []

    def __call__(self, name, messages, **kw):
        self.calls.append((name, messages, kw))
        if not self.texts:
            raise AssertionError("unexpected extra model call")
        t = self.texts.pop(0)
        return {"model": "fake-model", "text": t if isinstance(t, str) else json.dumps(t, ensure_ascii=False),
                "latency_s": 0.01, "prompt_tokens": 100, "completion_tokens": 20, "cost_usd": None}


def row(rule_id="t1", **kw):
    base = {"rule_id": rule_id,
            "source": {"doc_type": "arrete_cadre", "doc_id": "29791", "doc_numero": "ACI_TEST", "pdf": "data/x.pdf",
                       "page": 7, "article": "4.1.1", "source_excerpt": "texte de test assez long"},
            "zone_codes": ["75_86_0012"], "applies_to_all_zones": False, "levels": ["alerte"],
            "water_use": "irrigation_agricole", "use_text": "irrigation", "measure": "restreint",
            "measure_text": "réduction de 30 % du volume, interdit de 11h à 18h", "volume_reduction_pct": 30,
            "time_slots_forbidden": [{"start": "11:00", "end": "18:00"}]}
    base.update(kw)
    return RuleRow.model_validate(base)


def understanding(**kw):
    u = {"site_id": "vonne-p1", "water_use": "irrigation_agricole", "user_type": "exploitation_agricole",
         "resource": "SOU", "other_source": None, "day": "2022-05-20", "intent": "can_i", "confidence": 0.9,
         "needs_clarification": False, "clarification_question": None}
    u.update(kw)
    return u


GOOD = {"verdict_today": "sous_conditions",
        "answer": "En vigueur aujourd'hui (19/05) : vigilance (arrêté CLAIN_AP_2022_DDT_SEB_322), sensibilisation "
                  "seulement. Le 20/05 (arrêté déjà publié) : alerte (arrêté CLAIN_AP_2022_DDT_SEB_379), irrigation "
                  "possible avec une réduction de 30 % et pas entre 11h et 18h (art. 4.1.1 "
                  "de l'arrêté ACI_TEST). Prévision : niveau plus strict probable, incertitude forte.",
        "plan": [{"when": "demain", "action": "Irriguer avant 11h", "why": "créneau interdit", "cites": ["t1"]},
                 {"when": "d'ici 7 jours", "action": "Préparer la baisse", "why": "prévision", "cites": ["forecast"]}],
        "cites": ["t1"]}


# ---------- (a) understanding: validation ----------

def test_valid_understanding_is_kept():
    u = AD.validate_understanding(understanding(), FARM, date(2022, 5, 19))
    assert (u["site_id"], u["water_use"], u["user_type"], u["resource"], u["day"], u["intent"]) == \
        ("vonne-p1", "irrigation_agricole", "exploitation_agricole", "SOU", "2022-05-20", "can_i")
    assert u["needs_clarification"] is False and u["problems"] == []


@pytest.mark.parametrize("field, value", [("water_use", "arrosage"), ("user_type", "agriculteur"),
                                          ("resource", "riviere"), ("intent", "question"), ("day", "demain"),
                                          ("site_id", "p9")])
def test_invalid_enum_means_clarification(field, value):
    u = AD.validate_understanding(understanding(**{field: value}), FARM, date(2022, 5, 19))
    assert u["needs_clarification"] is True and u["clarification_question"]
    assert any(field in p for p in u["problems"])


def test_not_json_means_clarification():
    u = AD.validate_understanding(None, FARM, date(2022, 5, 19))
    assert u["needs_clarification"] is True and "site" in u["missing"] and "usage" in u["missing"]


def test_site_from_resource_and_single_site_profile():
    u = AD.validate_understanding(understanding(site_id=None, resource="SUP"), FARM, date(2022, 5, 19))
    assert u["site_id"] == "vonne-p2" and not u["needs_clarification"]
    u = AD.validate_understanding(understanding(site_id=None, resource=None), FARM, date(2022, 5, 19))
    assert u["needs_clarification"] and "Pour quel site" in u["clarification_question"]
    g = AD.validate_understanding(understanding(site_id=None, resource=None, water_use="golfs_terrains_sport"),
                                  GOLF, date(2022, 4, 29))
    assert g["site_id"] == "golf-forage" and g["resource"] == "SOU" and not g["needs_clarification"]


def test_named_resource_wins_over_guessed_site():
    u = AD.validate_understanding(understanding(site_id="vonne-p1", resource="SUP"), FARM, date(2022, 5, 19))
    assert u["site_id"] == "vonne-p2"


def test_followup_never_asks_again():
    u = AD.validate_understanding(understanding(needs_clarification=True, clarification_question="Encore ?"),
                                  FARM, date(2022, 5, 19), followup=True)
    assert u["needs_clarification"] is False and u["clarification_question"] is None


# ---------- clarification turn ----------

def test_clarification_turn_then_answer(tmp_path):
    store = Store(tmp_path)
    chat = Script(understanding(site_id=None, resource=None, needs_clarification=True,
                                clarification_question="Avec le forage ou en pompant dans la Vonne ?"),
                  understanding(), GOOD)
    r1 = AD.advise("je peux lancer l'enrouleur demain matin ?", "ferme-vonne", "2022-05-19", "conv-1",
                   chat=chat, rules=[row()], store=store)
    assert r1["status"] == "clarification" and r1["clarification_question"].startswith("Avec le forage")
    assert len(chat.calls) == 1
    assert store.load("conv-1")["pending"]["question"] == "je peux lancer l'enrouleur demain matin ?"

    r2 = AD.advise("avec le forage", "ferme-vonne", "2022-05-19", "conv-1", chat=chat, rules=[row()], store=store)
    ctx = json.loads(chat.calls[1][1][1]["content"])  # the 2nd understanding call is read as the answer
    assert ctx["question_initiale"] == "je peux lancer l'enrouleur demain matin ?"
    assert ctx["reponse_a_la_clarification"] == "avec le forage"
    assert r2["status"] == "answered" and r2["clarification_question"] is None
    assert r2["allowed"] == "sous_conditions" and r2["understanding"]["site_id"] == "vonne-p1"
    assert [c["rule_id"] for c in r2["citations"]] == ["t1"]
    assert r2["verification"]["citations_ok"] and r2["verification"]["numbers_ok"]
    assert store.load("conv-1")["pending"] is None
    # in force on the asked day (2022-05-20, order already published) is kept apart from today and from the forecast
    assert r2["in_force_today"]["level"] == "vigilance" and r2["in_force_asked_day"]["level"] == "alerte"
    for k in ("question", "answer", "allowed", "in_force_today", "forecast", "citations", "model", "latency_ms",
              "understanding", "clarification_question", "plan", "verification", "conversation_id"):
        assert k in r2


# ---------- (b) facts: season on each side of 2022-06-19 / 06-20 ----------

def _seasons(facts, side):
    from src.assistant import allocation as AL
    return {AL.period_label(facts["rows"][i], facts["periods"][i]) for i in facts["sides"][side]}


def test_facts_season_spring_then_summer():
    # the river site (Cloué indicator, the zone's own reference point) has seasonal rows on both sides of 06-19/20
    rules = A.load_rules()
    site = FARM["parcels"][1]
    u = AD.validate_understanding(understanding(site_id="vonne-p2", resource="SUP", day="2022-06-19"), FARM,
                                  date(2022, 6, 19))
    f19 = AD.gather_facts(FARM, site, u, date(2022, 6, 19), rules=rules)
    assert f19["inf"]["level"] == "alerte_renforcee"
    assert "printemps" in _seasons(f19, "today") and "été" not in _seasons(f19, "today")
    for side in [s for s in f19["sides"] if s.startswith("forecast_")]:  # forecast dates are after 06-20: summer
        assert "printemps" not in _seasons(f19, side)
    u = AD.validate_understanding(understanding(site_id="vonne-p2", resource="SUP", day="2022-06-20"), FARM,
                                  date(2022, 6, 20))
    f20 = AD.gather_facts(FARM, site, u, date(2022, 6, 20), rules=rules)
    assert "été" in _seasons(f20, "today") and "printemps" not in _seasons(f20, "today")
    # general rows are marked as such for the model
    portees = {f20["prompt"]["regles"][i]["portee"] for i in f20["sides"]["today"]}
    assert "générale (tous prélèvements)" in portees and "propre à l'usage" in portees


def test_rows_of_another_reference_point_never_reach_a_75_86_0012_site():
    """The Annexe 2 rows of the infra-Toarcien piezometers (Bréjeuille infra, Choué: no VigiEau 2022 zone) and of the
    Poitiers nodal point are not this zone's indicators: excluded, so the well of Les Grands Champs gets art. 4.1.1:
    -30 % at alerte (29791-p7-6) and -50 % at alerte renforcée (29791-p7-7), no conflict."""
    rules = A.load_rules()
    u = AD.validate_understanding(understanding(day="2022-05-20"), FARM, date(2022, 5, 19))
    f = AD.gather_facts(FARM, FARM["parcels"][0], u, date(2022, 5, 19), rules=rules)
    given = json.dumps(f["prompt"], ensure_ascii=False)
    assert "Bréjeuille" not in given and "Choué" not in given
    assert not any(i.startswith("29791-p49-") or i.startswith("29791-p23-") for i in f["rows"])
    excluded = {e["rule_id"]: e["point"] for e in f["excluded"]}
    assert excluded["29791-p49-2"] == "Piézomètre de Bréjeuille infra" and excluded["29791-p49-9"] == "Piézomètre de Choué"
    assert "29791-p7-6" in f["sides"]["asked_day"] and f["rows"]["29791-p7-6"].volume_reduction_pct == 30
    assert all("29791-p7-7" in f["sides"][s] for s in f["sides"] if s.startswith("forecast_"))
    assert f["conflicts"] == []
    # the zone's own reference point (Cloué) is kept for the river site
    kept, _ = AD.split_by_indicator([r for r in rules if r.rule_id == "29791-p35-3"], "75_86_0012")
    assert [r.rule_id for r in kept] == ["29791-p35-3"]


def test_unknown_measuring_point_is_marked_other_indicator():
    r = row("x1", zone_text="Piézomètre de Nullepart", applies_to_all_zones=True)
    kept, excluded = AD.split_by_indicator([r, row()], "75_86_0012")
    assert [k.rule_id for k in kept] == ["t1"]
    assert excluded == [{"rule_id": "x1", "point": "Piézomètre de Nullepart",
                         "raison": "autre indicateur, ne vise pas ce site"}]


def test_no_conflict_between_rows_of_different_points():
    a = row("a", zone_text="Piézomètre de Choué", volume_reduction_pct=50)
    b = row("b", zone_text="Piézomètre de Bréjeuille infra", volume_reduction_pct=30)
    used = {"a": (a, "none"), "b": (b, "none")}
    assert AD.find_conflicts({"today": ["a", "b"]}, used, date(2022, 5, 19), date(2022, 5, 19)) == []
    c = row("c", volume_reduction_pct=50)  # a general rule covers the same withdrawals as a point's rule
    used["c"] = (c, "none")
    assert AD.find_conflicts({"today": ["b", "c"]}, used, date(2022, 5, 19), date(2022, 5, 19))[0]["values"] == \
        {"b": "30 %", "c": "50 %"}


def test_facts_carry_order_forecast_and_uncertainty():
    u = AD.validate_understanding(understanding(day="2022-05-20"), FARM, date(2022, 5, 19))
    f = AD.gather_facts(FARM, FARM["parcels"][0], u, date(2022, 5, 19), rules=[row()])
    p = f["prompt"]
    assert p["en_vigueur_aujourdhui"]["niveau"] == "vigilance" and p["en_vigueur_aujourdhui"]["arrete"]
    assert p["en_vigueur_jour_demande"]["niveau"] == "alerte" and p["en_vigueur_jour_demande"]["regles"] == ["t1"]
    assert [h["jours"] for h in p["prevision"]["horizons"]] == [7, 14, 21]
    assert "trop sûres" in p["prevision"]["incertitude"]


# ---------- verification ----------

def _facts():
    u = AD.validate_understanding(understanding(), FARM, date(2022, 5, 19))
    return u, AD.gather_facts(FARM, FARM["parcels"][0], u, date(2022, 5, 19), rules=[row()])


def test_cited_rule_id_not_among_rows_is_rejected():
    u, f = _facts()
    bad = {**GOOD, "cites": ["t1", "29791-p99-9"],
           "plan": [{"when": "demain", "action": "x", "why": "y", "cites": ["inventee"]}] + GOOD["plan"]}
    out, prob = AD.verify(bad, f, u, "q")
    assert out["cites"] == ["t1"] and any("29791-p99-9" in p for p in prob["cites"])
    assert all("inventee" not in s["cites"] for s in out["plan"]) and len(out["plan"]) == 2
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(bad), rules=[row()])
    assert [c["rule_id"] for c in r["citations"]] == ["t1"] and r["verification"]["citations_ok"] is False


def test_invented_number_retries_then_falls_back():
    u, _ = _facts()
    invented = {**GOOD, "answer": GOOD["answer"].replace("30 %", "-70 %")}
    chat = Script(invented, invented)
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=chat, rules=[row()])
    assert len(chat.calls) == 2 and "chiffre absent des faits : 70 %" in chat.calls[1][1][-1]["content"]
    assert r["status"] == "fallback" and r["verification"] == {**r["verification"], "numbers_ok": False,
                                                               "retries": 1, "path": "fallback"}
    assert "70 %" not in r["answer"] and r["allowed"] == "inconnu" and r["plan"] == []
    assert "Prévision" in r["answer"] and "trop sûres" in r["answer"]


def test_invented_number_fixed_by_the_retry():
    u, _ = _facts()
    invented = {**GOOD, "answer": GOOD["answer"].replace("11h", "9h")}
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(invented, GOOD), rules=[row()])
    assert r["status"] == "answered" and r["verification"]["retries"] == 1 and r["verification"]["numbers_ok"]


@pytest.mark.parametrize("text, ok", [("réduction de 30 % entre 11h et 18h le 20/05", True),
                                      ("réduction de 40 %", False), ("jusqu'au 2 juillet", False),
                                      ("art. 4.1.1 de l'arrêté ACI_TEST, page 7", True), ("à 14h", False)])
def test_number_check(text, ok):
    _, f = _facts()
    assert (AD.check_numbers([text], f, AD.allowed_numbers(f, ["q"])) == []) is ok


# ---------- deterministic paths ----------

def test_no_rule_path_makes_no_model_call():
    u, _ = _facts()
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(), rules=[])
    assert r["status"] == "no_matching_rule" and r["allowed"] == "inconnu" and r["model"] is None
    assert "aucune règle" in r["answer"] and r["verification"]["path"] == "deterministic"


# ---------- forecast always with its uncertainty ----------

def test_forecast_part_is_added_when_missing():
    u, _ = _facts()
    no_fc = {**GOOD, "answer": "En vigueur aujourd'hui : vigilance (CLAIN_AP_2022_DDT_SEB_322). Le 20/05 (arrêté déjà "
                               "publié) : alerte (CLAIN_AP_2022_DDT_SEB_379), sous "
                               "conditions (art. 4.1.1 de l'arrêté ACI_TEST)."}
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(no_fc), rules=[row()])
    assert "Prévision" in r["answer"] and "trop sûres" in r["answer"]
    no_unc = {**GOOD, "answer": "En vigueur aujourd'hui : vigilance (CLAIN_AP_2022_DDT_SEB_322). Le 20/05 (arrêté déjà "
                               "publié) : alerte (CLAIN_AP_2022_DDT_SEB_379), sous "
                                "conditions (art. 4.1.1 de l'arrêté ACI_TEST). Prévision : plus strict."}
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(no_unc), rules=[row()])
    assert r["answer"].endswith(C.uncertainty_note())
    step = next(s for s in r["plan"] if "forecast" in s["cites"])
    assert step["uncertainty"] == C.uncertainty_note()


# ---------- WhatsApp webhook ----------

def _request(body, sig):
    from starlette.requests import Request

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}
    scope = {"type": "http", "method": "POST", "path": "/whatsapp/webhook", "query_string": b"",
             "headers": [(b"x-twilio-signature", sig.encode()),
                         (b"content-type", b"application/x-www-form-urlencoded")],
             "scheme": "http", "server": ("testserver", 80)}
    return Request(scope, receive)


@pytest.mark.parametrize("api_reply, expected", [
    ({"clarification_question": "Avec le forage ou en pompant dans la Vonne ?"},
     "Avec le forage ou en pompant dans la Vonne ?"),
    ({"clarification_question": None, "answer": "Réponse", "plan": [{"when": "demain", "action": "Irriguer tôt"}],
      "in_force_today": {"level": "alerte", "order": {"title": "Arrêté X", "article": "art. 4.1.1"}},
      "forecast": {"level": "crise", "uncertainty": "forte"}}, "1. demain : Irriguer tôt"),
])
def test_webhook_passes_conversation_id_and_replies(monkeypatch, api_reply, expected):
    from bot import whatsapp_bot as B
    for v in ["DEMO_PHONE_FARM", "DEMO_PHONE_GOLF", "DEMO_PHONE_INDUSTRY", "DEMO_WHATSAPP_TO"]:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DEMO_PHONE_FARM", "+33600000001")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-token")
    url = "https://example.test/whatsapp/webhook"
    monkeypatch.setenv("TWILIO_WEBHOOK_URL", url)
    params = {"From": "whatsapp:+33600000001", "Body": "je peux irriguer demain ?"}
    data = url + "".join(k + params[k] for k in sorted(params))
    sig = base64.b64encode(hmac.new(b"test-token", data.encode(), hashlib.sha1).digest()).decode()
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return api_reply

    def fake_post(url, json=None, timeout=None):
        sent.update(json)
        return Resp()
    monkeypatch.setattr(B.requests, "post", fake_post)
    res = asyncio.run(B.webhook(_request(urlencode(params).encode(), sig)))
    assert sent == {"question": "je peux irriguer demain ?", "profile_id": "ferme-vonne",
                    "conversation_id": "whatsapp:+33600000001"}
    assert expected in res.body.decode()


# ---------- answer length, plan whatever the intent, provider errors ----------

def test_too_long_answer_retries_once_and_is_kept():
    u, _ = _facts()
    long = {**GOOD, "answer": GOOD["answer"] + " Détail." * 120}
    chat = Script(long, long)
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=chat, rules=[row()])
    assert len(chat.calls) == 2 and "caractères" in chat.calls[1][1][-1]["content"]
    assert r["status"] == "answered" and r["verification"]["retries"] == 1
    assert any("caractères" in p for p in r["verification"]["first_attempt_problems"])


def test_plan_kept_for_any_intent_when_a_restriction_is_coming():
    u, _ = _facts()
    r = AD.answer_from_understanding("q", FARM, {**u, "intent": "what_changes"}, date(2022, 5, 19), chat=Script(GOOD),
                                     rules=[row()])
    assert len(r["plan"]) == 2


def test_provider_error_is_model_busy():
    from openai import APIConnectionError

    def down(*a, **k):
        e = APIConnectionError.__new__(APIConnectionError)  # what the SDK raises when the provider is unreachable
        Exception.__init__(e, "Connection error.")
        raise e
    with pytest.raises(AD.ModelBusy):
        AD.understand("q", FARM, date(2022, 5, 19), chat=down)


# ---------- round 2: structure of the answer, conflicts, scope, site, product rule ----------

def test_today_level_missing_retries_then_code_states_it():
    u, _ = _facts()
    wrong = {**GOOD, "answer": "En vigueur aujourd'hui : demain 20/05, le niveau passe en alerte, réduction de 30 % "
                               "(art. 4.1.1 de l'arrêté ACI_TEST). Prévision : plus strict, incertitude forte."}
    chat = Script(wrong, wrong)
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=chat, rules=[row()])
    assert len(chat.calls) == 2 and "niveau en vigueur aujourd'hui (vigilance)" in chat.calls[1][1][-1]["content"]
    assert r["status"] == "answered" and r["verification"]["structure_ok"] is False
    assert r["answer"].startswith("En vigueur aujourd'hui (19/05/2022) : niveau vigilance")
    assert "Le 20/05/2022 (arrêté déjà publié) : niveau alerte" in r["answer"]


def test_asked_day_needs_its_own_part():
    u, f = _facts()
    no_asked = {**GOOD, "answer": "En vigueur aujourd'hui : vigilance ; demain alerte, réduction de 30 % (art. 4.1.1 de "
                                  "l'arrêté ACI_TEST). Prévision : incertitude forte."}
    _, prob = AD.verify(no_asked, f, u, "q")
    assert any("propre partie" in p for p in prob["structure"])
    _, prob = AD.verify(GOOD, f, u, "q")
    assert prob["structure"] == []


def _conflict_rows():
    return [row(), row("t2", water_use="tous_prelevements", volume_reduction_pct=50,
                       measure_text="réduction de 50 % du volume", time_slots_forbidden=[])]


def test_conflict_is_flagged_by_code_and_must_be_resolved():
    u, _ = _facts()
    f = AD.gather_facts(FARM, FARM["parcels"][0], u, date(2022, 5, 19), rules=_conflict_rows())
    assert f["conflicts"] and f["conflicts"][0]["values"] == {"t1": "30 %", "t2": "50 %"}
    assert f["prompt"]["conflits_a_trancher"][0]["jour"] == "le 20/05/2022"
    open_ = {**GOOD, "answer": GOOD["answer"].replace("réduction de 30 %", "réduction de 30 % et de 50 %"),
             "cites": ["t1", "t2"]}
    _, prob = AD.verify(open_, f, u, "q")
    assert prob["conflicts"] and "conflit non tranché" in prob["conflicts"][0]
    resolved = {**open_, "answer": open_["answer"].replace("et de 50 %", "et de 50 % : la réduction de 50 % "
                                                                          "s'applique, c'est la plus stricte"),
                "conflicts": [{"rule_ids": ["t1", "t2"], "applies": "t2", "why": "plus stricte"}]}
    _, prob = AD.verify(resolved, f, u, "q")
    assert prob["conflicts"] == []
    undecided = {**open_, "answer": open_["answer"] + " Je ne peux pas trancher entre les deux.",
                 "conflicts": [{"rule_ids": ["t1", "t2"], "applies": None, "why": "?"}]}
    assert AD.verify(undecided, f, u, "q")[1]["conflicts"] == []


def test_unresolved_conflict_after_retry_gets_the_code_note():
    u, _ = _facts()
    open_ = {**GOOD, "cites": ["t1", "t2"]}
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(open_, open_),
                                     rules=_conflict_rows())
    assert r["verification"]["conflicts_ok"] is False and "je ne peux pas dire avec certitude" in r["answer"]


def test_out_of_scope_has_a_fixed_reply_and_no_reasoning_call(tmp_path):
    chat = Script(understanding(intent="hors_sujet", water_use=None, site_id=None, resource=None))
    r = AD.advise("quel temps fera-t-il ?", "golf-clain", "2022-07-06", "c-oos", chat=chat, rules=[row()],
                  store=Store(tmp_path))
    assert r["status"] == "out_of_scope" and len(chat.calls) == 1 and r["allowed"] == "inconnu"
    assert "météo" in r["answer"] and r["citations"] == [] and r["plan"] == []


def test_site_not_identified_after_the_followup_is_said_not_guessed(tmp_path):
    store = Store(tmp_path)
    vague = understanding(site_id=None, resource=None)
    chat = Script({**vague, "needs_clarification": True, "clarification_question": "Forage ou rivière ?"}, vague)
    AD.advise("je peux irriguer ?", "ferme-vonne", "2022-05-19", "c-site", chat=chat, rules=[row()], store=store)
    r = AD.advise("je ne sais pas", "ferme-vonne", "2022-05-19", "c-site", chat=chat, rules=[row()], store=store)
    assert r["status"] == "site_not_identified" and r["allowed"] == "inconnu" and len(chat.calls) == 2
    assert "Les Grands Champs" in r["answer"] and "Le Pré de la Vonne" in r["answer"]


@pytest.mark.parametrize("text, flagged", [
    ("Remplir la réserve maintenant, en limitant au strict nécessaire", True),
    ("Avant la crise, remplissez la réserve", True),
    ("Pomper davantage cette semaine tant que c'est autorisé", True),
    ("Irriguer avant 11h dans la limite du volume réduit", False),
    ("Préparer une demande de dérogation avant le passage en crise", False),
    ("Arroser normalement mais en mode économe", False)])
def test_plan_never_pushes_to_draw_more_before_a_restriction(text, flagged):
    assert AD.anticipatory_drawdown(text) is flagged


def test_drawdown_step_is_retried_then_removed():
    u, _ = _facts()
    bad = {**GOOD, "plan": GOOD["plan"] + [{"when": "d'ici 7 jours", "action": "Remplir la réserve maintenant",
                                             "why": "avant la crise", "cites": ["forecast"]}]}
    chat = Script(bad, bad)
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=chat, rules=[row()])
    assert len(chat.calls) == 2 and "prélever plus ou en avance" in chat.calls[1][1][-1]["content"]
    assert all("réserve" not in s["action"] for s in r["plan"]) and r["verification"]["plan_rule_ok"] is False
    assert "JAMAIS" in REASON_RULE_8


REASON_RULE_8 = AD.REASON_SYSTEM.split("8. ")[1]


def test_tutoiement_iso_dates_and_plan_size():
    u, f = _facts()
    tu = {**GOOD, "answer": GOOD["answer"] + " Ne tarde pas, ta réserve.",
          "plan": [{"when": "avant le 2022-05-20", "action": "Irriguer tôt", "why": "x", "cites": ["t1"]}]}
    out, prob = AD.verify(tu, f, u, "q")
    assert prob["tutoiement"] and out["plan"][0]["when"] == "avant le 20/05/2022"
    assert prob["plan_size"]  # one step, no plan_note
    assert AD.verify({**tu, "plan_note": "une seule action utile"}, f, u, "q")[1]["plan_size"] == []


def test_script_baseline_makes_no_model_call():
    u, _ = _facts()
    r = AD.script_answer(FARM, u, date(2022, 5, 19), rules=[row()])
    assert r["allowed"] == "sous_conditions" and r["model"] is None and r["verification"]["path"] == "script"
    assert [c["rule_id"] for c in r["citations"]] == ["t1"] and "Le 20/05/2022 (arrêté déjà publié)" in r["answer"]


def test_whatsapp_never_cuts_the_footer(monkeypatch):
    from bot import whatsapp_bot as B
    for v in ["DEMO_PHONE_FARM", "DEMO_PHONE_GOLF", "DEMO_PHONE_INDUSTRY", "DEMO_WHATSAPP_TO"]:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DEMO_PHONE_FARM", "+33600000001")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-token")
    url = "https://example.test/whatsapp/webhook"
    monkeypatch.setenv("TWILIO_WEBHOOK_URL", url)
    params = {"From": "whatsapp:+33600000001", "Body": "question"}
    data = url + "".join(k + params[k] for k in sorted(params))
    sig = base64.b64encode(hmac.new(b"test-token", data.encode(), hashlib.sha1).digest()).decode()
    reply = {"clarification_question": None, "answer": "Une phrase assez longue. " * 120,
             "plan": [{"when": "demain", "action": "Irriguer tôt"}],
             "in_force_today": {"level": "alerte", "data_date": "2022-05-20",
                                "order": {"title": "Arrêté X", "article": "art. 4.1.1"}},
             "forecast": {"level": "crise", "uncertainty": "forte"}}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return reply
    monkeypatch.setattr(B.requests, "post", lambda *a, **k: Resp())
    body = asyncio.run(B.webhook(_request(urlencode(params).encode(), sig))).body.decode()
    assert "art. 4.1.1 (données du 2022-05-20)" in body and "incertitude : forte" in body


@pytest.mark.parametrize("text", ["Réduire au strict nécessaire, sans chercher à pomper davantage en avance.",
                                  "Maintenir la sobriété et ne rien stocker ni prélever en avance."])
def test_negated_drawdown_is_not_flagged(text):
    assert AD.anticipatory_drawdown(text) is False


def test_a_year_next_to_a_percentage_is_not_a_percentage():
    assert ("pct", 2022.0) not in AD.number_tokens("fiable 74 à 86 % en 2022 et 93 %")
    assert {("pct", 74.0), ("pct", 86.0), ("pct", 93.0)} <= AD.number_tokens("fiable 74 à 86 % en 2022 et 93 %")


@pytest.mark.parametrize("text", ["N'attendez pas pour remplir la réserve.", "Ne tardez pas : pompez dans la Vonne.",
                                  "Remplissez la réserve au plus vite."])
def test_urging_to_act_is_not_a_negation(text):
    assert AD.anticipatory_drawdown(text) is True


def test_drawdown_sentence_in_the_answer_is_stripped_after_the_retry():
    u, _ = _facts()
    bad = {**GOOD, "answer": GOOD["answer"] + " N'attendez pas pour remplir la réserve."}
    chat = Script(bad, bad)
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=chat, rules=[row()])
    assert len(chat.calls) == 2 and "réserve" not in r["answer"] and r["status"] == "answered"
    assert any("phrase(s) retirée(s)" in p for p in r["verification"]["problems"])
    assert r["answer"].startswith("En vigueur aujourd'hui (19/05) : vigilance")


def test_derogation_step_without_a_cited_rule_saying_so_is_retried_then_removed():
    u, _ = _facts()
    bad = {**GOOD, "plan": GOOD["plan"] + [{"when": "d'ici 7 jours", "action": "Préparez un dossier de dérogation",
                                             "why": "alerte renforcée probable", "cites": ["t1", "forecast"]}]}
    chat = Script(bad, bad)
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=chat, rules=[row()])
    assert len(chat.calls) == 2 and "dérogation dit sans" in chat.calls[1][1][-1]["content"]
    assert all("dérogation" not in s["action"] for s in r["plan"]) and r["verification"]["grounding_ok"] is False
    ok = row("t3", measure_text="Prélèvements interdits sauf dérogation (mesures d'adaptation).")
    assert AD.ungrounded("Préparez un dossier de dérogation", [ok]) == []
    assert AD.ungrounded("Pas d'interdiction : seulement une réduction", [row()]) == []
