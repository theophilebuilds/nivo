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
        "answer": "En vigueur aujourd'hui : demain, irrigation possible avec une réduction de 30 % et pas entre 11h et "
                  "18h (art. 4.1.1 de l'arrêté ACI_TEST). Prévision : niveau plus strict probable, incertitude forte.",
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
    rules = A.load_rules()
    site = FARM["parcels"][0]
    u = AD.validate_understanding(understanding(day="2022-06-19"), FARM, date(2022, 6, 19))
    f19 = AD.gather_facts(FARM, site, u, date(2022, 6, 19), rules=rules)
    assert f19["inf"]["level"] == "alerte"
    assert "printemps" in _seasons(f19, "today") and "été" not in _seasons(f19, "today")
    for side in [s for s in f19["sides"] if s.startswith("forecast_")]:  # forecast dates are after 06-20: summer
        assert "printemps" not in _seasons(f19, side)
    u = AD.validate_understanding(understanding(day="2022-06-20"), FARM, date(2022, 6, 20))
    f20 = AD.gather_facts(FARM, site, u, date(2022, 6, 20), rules=rules)
    assert "été" in _seasons(f20, "today") and "printemps" not in _seasons(f20, "today")
    # general rows are marked as such for the model
    portees = {f20["prompt"]["regles"][i]["portee"] for i in f20["sides"]["today"]}
    assert "générale (tous prélèvements)" in portees and "propre à l'usage" in portees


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
    no_fc = {**GOOD, "answer": "En vigueur aujourd'hui : sous conditions (art. 4.1.1 de l'arrêté ACI_TEST)."}
    r = AD.answer_from_understanding("q", FARM, u, date(2022, 5, 19), chat=Script(no_fc), rules=[row()])
    assert "Prévision" in r["answer"] and "trop sûres" in r["answer"]
    no_unc = {**GOOD, "answer": "En vigueur aujourd'hui : sous conditions (art. 4.1.1 de l'arrêté ACI_TEST). "
                                "Prévision : plus strict."}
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
