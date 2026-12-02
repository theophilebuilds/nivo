"""Advisor: the /ask stage where the open model does the intellectual work, and code does every computation.

Two model calls around a code step:
  (a) UNDERSTAND (model): free text + business profile + conversation so far -> a structured situation (site, water
      use, user type, resource, day, intent) or ONE clarifying question. Enums are validated by code; an invalid value
      means "ask". At most one follow-up per question: the pending state lives in src/assistant/conversation.py.
  (b) FACTS (code only): zone, level in force today (and on the asked day when the order is already published), the
      order, our forecast at 7/14/21 days with its uncertainty, and the rule rows that apply on each side, with their
      season resolved (allocation.row_period) and the general rows (tous_prelevements) marked as such.
  (c) REASON (model): verdict + a short prioritised plan for the next 1-3 weeks, reasoning over several rows, the
      forecast and the site's constraints; every claim cites a rule_id or "forecast".
  VERIFY (code): every cited rule_id is among the rows given (else dropped and flagged); every number in the answer
      and the plan is in the facts (else one retry with the errors, else a deterministic summary); a forecast is
      never shown without its uncertainty.
Deterministic paths (no reasoning call): no zone; no rule row at all for the use; no order in force and no forecast.
The model never computes a number: zone, levels, forecast, % cuts, hours and dates come from code (docs/advisor.md).
"""

import csv
import json
import re
import time
import unicodedata
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from openai import APIConnectionError, APIStatusError

from src import llm
from src.assistant import allocation as AL
from src.assistant import answer as A
from src.assistant import context as C
from src.assistant import conversation as CV
from src.assistant.schema import RulesTable, UserType, WaterUse
from src.collecte.common import DATA
from src.forecast import thresholds as T

RESTRICTION_RULES_FILE = DATA / "rules" / "rules_restriction_86.json"
VERDICTS = ("oui", "non", "sous_conditions", "inconnu")
INTENTS = ("can_i", "plan", "what_changes", "other", "hors_sujet")
RESOURCES = ("SUP", "SOU")
USES = tuple(u.value for u in WaterUse if u.value != "tous_prelevements")  # a person never asks "all withdrawals"
USER_TYPES = tuple(u.value for u in UserType)
MAX_ROWS_SIDE = 12
EXCERPT_CHARS = 300
UNDERSTAND_MAX_TOKENS = 400
REASON_MAX_TOKENS = 1400
ANSWER_MAX_CHARS = 900
WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
SOURCE_LABEL = {"nappe": "forage / nappe (eaux souterraines)", "riviere": "pompage en rivière (eaux superficielles)"}


class ModelUnavailable(RuntimeError):
    """The model is not configured (missing .env entries) or over its token budget."""


class ModelBusy(RuntimeError):
    """The provider answered with an error (overloaded, rate limit, network) after the SDK's own retries."""


def _chat_kwargs(model, max_tokens):
    kw = {"temperature": 0, "max_tokens": max_tokens}
    if model.startswith("nebius"):  # DeepSeek thinks by default and spends max_tokens on it (as in answer.py)
        kw["extra_body"] = {"chat_template_kwargs": {"thinking": False}}
    return kw


def _call(chat, model, messages, max_tokens):
    try:
        res = chat(model, messages, **_chat_kwargs(model, max_tokens))
    except llm.BudgetExceeded as e:
        raise ModelUnavailable(str(e)) from e
    except (APIStatusError, APIConnectionError) as e:  # e.g. 529 "System is overloaded" on Nebius
        raise ModelBusy(f"{model}: {getattr(e, 'status_code', '')} {getattr(e, 'message', e)}".strip()) from e
    pt, ct = res.get("prompt_tokens") or 0, res.get("completion_tokens") or 0
    return res, {"prompt": pt, "completion": ct, "total": pt + ct,
                 "latency_ms": round((res.get("latency_s") or 0) * 1000)}


def _add_tokens(acc, t):
    for k in ("prompt", "completion", "total", "latency_ms"):
        acc[k] = acc.get(k, 0) + t.get(k, 0)
    acc["calls"] = acc.get("calls", 0) + 1
    return acc


def _day_label(d, iso=False):
    return f"{d.isoformat() if iso else _fr(d)} ({WEEKDAYS[d.weekday()]})"


def _fr(d):
    return d.strftime("%d/%m/%Y") if isinstance(d, date) else ("/".join(reversed(d.split("-"))) if d else "?")


def _fr_or_none(d):
    return _fr(d) if d else None


def _lvl(level):
    """French label of a level ('alerte_renforcee' -> 'alerte renforcée'): the model copies what it is given."""
    return C.LEVEL_LABEL.get(level, level) if level else level


def short_article(article):
    """'Annexe 3 à l'arrêté cadre : plans d'alerte … (Article 4.2 )' -> 'Annexe 3'; '4.4 ‒ Usages industriels' -> '4.4'."""
    a = " ".join(str(article or "").split())
    m = re.match(r"(?i)^(annexe\s+[0-9ivx]+(?:\.\d+)*)", a)
    if m:
        return "Annexe " + m.group(1).split()[1]
    m = re.match(r"(?i)^(?:article\s+|art\.?\s*)?(\d+(?:\.\d+)*)", a)
    return m.group(1) if m else a[:40]


# =====================================================================================================================
# (a) understanding
# =====================================================================================================================

UNDERSTAND_SYSTEM = """Tu es l'analyste de Nivo, un assistant pour les entreprises qui dépendent de l'eau (exploitations irrigantes, golfs, sites industriels) dans la Vienne (86). Tu lis le message d'un professionnel et tu décris sa situation pour qu'un programme aille chercher les règles des arrêtés sécheresse. Tu ne réponds PAS à la question.

Champs à remplir :
- site_id : l'identifiant du site concerné parmi ceux du profil (indices : la ressource nommée — forage, puits, nappe = SOU ; rivière, nom de la rivière, prise d'eau = SUP — la culture, l'activité). Quand le profil n'a qu'un site par ressource, la ressource nommée suffit à choisir le site : ne pose alors pas de question sur le site. null si le profil a plusieurs sites et que rien ne permet de choisir.
- water_use : l'usage, avec les catégories des arrêtés :
  irrigation_agricole (irriguer des cultures : enrouleur, pivot, rampe, aspersion) ; micro_irrigation (goutte-à-goutte, micro-aspersion) ; abreuvement (faire boire les animaux) ; prelevement_agricole_autre (autre prélèvement de la ferme : remplir le pulvérisateur…) ; arrosage_jardins_espaces_verts (pelouses, massifs, potager, espaces verts, y compris autour d'un site) ; golfs_terrains_sport (greens, fairways, départs, terrains de sport) ; lavage_vehicules (laver véhicules, camions, tracteurs, engins) ; remplissage_piscines ; nettoyage_voiries_facades (nettoyer à grande eau façades, toitures, cours, sols et bâtiments) ; fontaines ; industrie (process industriel, refroidissement, nettoyage des lignes et cuves de production) ; eau_potable (production d'eau potable) ; autre (tout le reste : remplir un plan d'eau, un étang ou une réserve, brumiser, creuser un forage, céder du volume, travaux en rivière…).
- user_type : exploitation_agricole (activité de la ferme), entreprise (golf, industrie, commerce, gîte ouvert à des clients), particulier (usage privé du foyer), collectivite. null si on ne peut pas le dire.
- resource : "SUP" (rivière), "SOU" (forage, puits, nappe) ou null si le message ne le dit pas.
- other_source : "reseau_public" (eau du robinet, réseau d'eau potable), "eau_de_pluie" (cuve d'eau de pluie), "eaux_usees_traitees" (eaux usées traitées, station d'épuration) si l'eau ne vient pas d'un prélèvement en rivière ou en nappe ; sinon null.
- day : le jour visé, au format AAAA-MM-JJ, en résolvant « aujourd'hui », « demain », « mardi », « la semaine prochaine » (= le lundi suivant) à partir de la date du jour donnée. Si rien n'est dit : la date du jour.
- intent : "can_i" (ai-je le droit, puis-je), "plan" (comment m'organiser, que prévoir), "what_changes" (qu'est-ce qui change, va changer), "other", ou "hors_sujet" si le message ne porte pas sur l'usage de l'eau de l'entreprise ni sur les restrictions sécheresse (météo, prix, sujet sans rapport) : alors needs_clarification = false et les autres champs peuvent être null.
- confidence : entre 0 et 1.
- needs_clarification / clarification_question : pose UNE question courte en français (vouvoiement) seulement si la réponse en dépend et que ni le message, ni le profil, ni la conversation ne permettent de trancher :
  * le site ou la ressource, quand le profil a plusieurs sites alimentés différemment et que le message ne nomme ni la ressource, ni le site, ni sa culture (« Avec le forage ou en pompant dans la rivière ? ») ;
  * l'usage, quand le message hésite entre deux catégories aux règles différentes (« La piscine est-elle privée ou ouverte au public ? ») ; en particulier un « nettoyage » d'un site industriel qui ne dit pas s'il vise les lignes et cuves de production (industrie) ou les bâtiments, sols et extérieurs (nettoyage_voiries_facades) : demande « Nettoyage des installations de production ou des bâtiments et extérieurs ? » ;
  * l'origine de l'eau, quand elle peut venir du réseau public ou d'un prélèvement propre et que cela change la règle.
  Ne demande jamais la date. Si le message répond à une question de clarification précédente, needs_clarification = false.

Réponds uniquement avec un objet JSON, sans texte autour :
{"site_id": ..., "water_use": ..., "user_type": ..., "resource": ..., "other_source": ..., "day": "AAAA-MM-JJ", "intent": ..., "confidence": 0.0, "needs_clarification": false, "clarification_question": null}"""


def _profile_for_prompt(profile):
    sites = [{"site_id": p["parcel_id"], "nom": p["name"], "culture": p.get("crop"), "activite": p.get("activity"),
              "ressource": SOURCE_LABEL.get(p.get("water_source"), p.get("water_source")),
              "resource": C.SOURCE_TYPE.get(p.get("water_source"))} for p in profile["parcels"]]
    return {"profil": profile["name"], "type": profile.get("kind"), "type_usager_par_defaut": profile.get("user_type"),
            "sites": sites}


def understand_messages(question, profile, today, history=None, pending=None):
    ctx = {"date_du_jour": _day_label(today, iso=True), "profil": _profile_for_prompt(profile)}
    if history:
        ctx["conversation"] = [{"role": t["role"], "texte": t["text"]} for t in history[-6:]]
    if pending:
        ctx["question_initiale"] = pending["question"]
        ctx["question_de_clarification_posee"] = pending["clarification_question"]
        ctx["reponse_a_la_clarification"] = question
    else:
        ctx["message"] = question
    return [{"role": "system", "content": UNDERSTAND_SYSTEM},
            {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)}]


def _site_label(p):
    return f"{p['name']} ({SOURCE_LABEL.get(p.get('water_source'), p.get('water_source'))})"


def validate_understanding(raw, profile, today, followup=False):
    """Checks the model's JSON against the enums and the profile. Returns the understanding with `problems` (invalid
    fields) and the final needs_clarification. An invalid value -> needs_clarification (unless this is already the
    answer to a follow-up: at most one follow-up per question)."""
    raw = raw if isinstance(raw, dict) else {}
    problems, ask = [], []
    sites = {p["parcel_id"]: p for p in profile["parcels"]}

    def enum(name, allowed, nullable=True):
        v = raw.get(name)
        if v is None or v == "" or str(v).lower() == "null":
            return None if nullable else "__invalid__"
        v = str(v).strip()
        if v not in allowed:
            problems.append(f"{name} hors énumération : {v!r}")
            return "__invalid__"
        return v

    use = enum("water_use", USES)
    user_type = enum("user_type", USER_TYPES)
    resource = enum("resource", RESOURCES)
    intent = enum("intent", INTENTS)
    other_source = enum("other_source", ("reseau_public", "eau_de_pluie", "eaux_usees_traitees"))
    site_id = raw.get("site_id")
    if site_id is not None and site_id not in sites:
        problems.append(f"site_id inconnu : {site_id!r}")
        site_id = "__invalid__"

    # day
    day = today
    if raw.get("day"):
        try:
            day = date.fromisoformat(str(raw["day"])[:10])
            if day.year != 2022:
                problems.append(f"day hors 2022 : {raw['day']!r}")
                day = "__invalid__"
        except ValueError:
            problems.append(f"day illisible : {raw['day']!r}")
            day = "__invalid__"

    # site <-> resource (code decides when the model left it open)
    if site_id is None:  # left open by the model (an invalid id is asked about, never guessed)
        if len(sites) == 1:
            site_id = next(iter(sites))
        elif resource in RESOURCES:
            match = [k for k, p in sites.items() if C.SOURCE_TYPE.get(p.get("water_source")) == resource]
            site_id = match[0] if len(match) == 1 else site_id
    if site_id in (None, "__invalid__"):
        ask.append("site")
    elif resource in RESOURCES and C.SOURCE_TYPE.get(sites[site_id].get("water_source")) != resource:
        others = [k for k, p in sites.items() if C.SOURCE_TYPE.get(p.get("water_source")) == resource]
        if len(others) == 1:  # the resource named in the message wins over a site guessed from the crop
            site_id = others[0]
        else:
            problems.append(f"ressource {resource} différente de celle du site {site_id}")
            ask.append("site")
    if use in (None, "__invalid__"):
        ask.append("usage")
    for name, v in (("user_type", user_type), ("resource", resource), ("intent", intent), ("day", day)):
        if v == "__invalid__":
            ask.append(name)

    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence"))))
    except (TypeError, ValueError):
        conf = None
    model_asks = bool(raw.get("needs_clarification"))
    if intent == "hors_sujet":  # off-topic: nothing to look up, nothing to ask (advise() replies with a fixed text)
        ask, model_asks = [], False
    cq = (raw.get("clarification_question") or "").strip() or None
    needs = (model_asks or bool(ask)) and not followup
    if needs and not cq:
        cq = _code_question(ask, profile)
    site = sites.get(site_id) if site_id not in (None, "__invalid__") else None
    clean = lambda v: None if v == "__invalid__" else v  # noqa: E731
    return {
        "site_id": site["parcel_id"] if site else None,
        "water_use": clean(use),
        "user_type": clean(user_type) or (profile.get("user_type") if user_type is None else None),
        "user_type_from": "model" if user_type not in (None, "__invalid__") else "profile",
        "resource": (C.SOURCE_TYPE.get(site.get("water_source")) if site and resource in (None, "__invalid__")
                     else clean(resource)),
        "resource_from": "model" if resource in RESOURCES else "site",
        "other_source": clean(other_source),
        "day": (day if isinstance(day, date) else today).isoformat(),
        "intent": clean(intent) or "other",
        "confidence": conf,
        "needs_clarification": needs,
        "clarification_question": cq if needs else None,
        "model_asked": model_asks,
        "missing": sorted(set(ask)),
        "problems": problems,
        "followup": followup,
    }


def _code_question(ask, profile):
    if "site" in ask and len(profile["parcels"]) > 1:
        return "Pour quel site : " + " ou ".join(_site_label(p) for p in profile["parcels"]) + " ?"
    if "usage" in ask:
        return "Pour quel usage de l'eau exactement (irrigation, lavage, arrosage, process…) ?"
    return "Pouvez-vous préciser votre question (usage de l'eau et site concerné) ?"


def understand(question, profile, today, history=None, pending=None, model="nebius", chat=None):
    """Step (a). Returns {understanding, raw, tokens, model}. One model call."""
    chat = chat or llm.chat
    msgs = understand_messages(question, profile, today, history, pending)
    res, tok = _call(chat, model, msgs, UNDERSTAND_MAX_TOKENS)
    raw = A.parse_model_json(res.get("text"))
    u = validate_understanding(raw, profile, today, followup=pending is not None)
    if raw is None:
        u["problems"].append("réponse du modèle non JSON")
    return {"understanding": u, "raw": raw, "tokens": tok, "model": res.get("model")}


# =====================================================================================================================
# (b) facts — code only
# =====================================================================================================================

_TABLE_CACHE = {}


def _load_table(path):
    p = Path(path)
    if not p.exists():
        return []
    key = (str(p), p.stat().st_mtime)
    if key not in _TABLE_CACHE:
        try:
            _TABLE_CACHE[key] = RulesTable.model_validate_json(p.read_text()).rows
        except ValueError as e:
            raise RuntimeError(f"rules table {p} does not follow src/assistant/schema.py: {e}") from e
    return _TABLE_CACHE[key]


def load_all_rules():
    """Restriction-order rows (read on scanned orders by a vision model, E2) first, then the framework-order rows."""
    return list(_load_table(RESTRICTION_RULES_FILE)) + list(A.load_rules() or [])


def _pct(p):
    return None if p is None else f"{round(p * 100)} %"


def _slots(slots):
    return [f"{s.start}-{s.end}" for s in slots] or None


SEUILS_FILE = DATA / "regles" / "seuils_86.csv"
_STATION_WORDS = re.compile(r"^(?:piezometre|site hydrometrique|station|point nodal|indicateur|debit du|cl du|vn\d|tht|gr du|cr\d)")


def _key(name):
    """Station name -> comparable key (accents, case, the U+FFFD of badly decoded PDFs and punctuation removed)."""
    t = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


@lru_cache(maxsize=1)
def _reference_points():
    """{zone_code: {station keys}} for the zones' own reference points, and the set of every station named in the
    framework orders' threshold tables (data/regles/seuils_86.csv, `python -m src.regles.seuils 86`)."""
    own, every = {}, {}
    if not SEUILS_FILE.exists():
        return own, every
    with open(SEUILS_FILE, newline="") as f:
        for r in csv.DictReader(f):
            k = _key(r["station_name_in_text"])
            if not k:
                continue
            info = every.setdefault(k, {"roles": set(), "zones": set()})
            info["roles"].add(r["role"])
            info["zones"] |= {z.strip() for z in r["zone_code"].split(",") if z.strip()}
            if r["role"] == "reference" and r["zone_code"]:
                for z in r["zone_code"].split(","):
                    own.setdefault(z.strip(), set()).add(k)
    return own, every


def indicator_of(row):
    """The measuring point a row is tied to (its zone_text names a station), or None for a general rule."""
    zt = " ".join(str(row.zone_text or "").split())
    if not zt:
        return None
    k = _key(zt)
    _, every = _reference_points()
    if k in every or any(k.startswith(e) or e.startswith(k) for e in every if len(e) > 8) or _STATION_WORDS.match(k):
        return zt
    return None


def split_by_indicator(rows, zone_code):
    """(kept rows, excluded [{rule_id, point, raison}]). A row tied to a measuring point is kept only when that point is
    one of this zone's own reference points: the rows of another indicator (e.g. the infra-Toarcien piezometers of
    Bréjeuille infra and Choué, which have no VigiEau 2022 zone, or the basin's nodal point at Poitiers) do not apply
    to a site of this zone, never reach the model, the conflicts or the verdict."""
    own_all, every = _reference_points()
    own = own_all.get(zone_code, set())
    kept, excluded = [], []
    for r in rows:
        point = indicator_of(r)
        if point is None:
            kept.append(r)
            continue
        k = _key(point)
        if k in own or any(k.startswith(o) or o.startswith(k) for o in own if len(o) > 8):
            kept.append(r)
            continue
        info = every.get(k) or next((v for e, v in every.items() if len(e) > 8 and (k.startswith(e) or e.startswith(k))),
                                    None)
        if info is None:
            why = "autre indicateur, ne vise pas ce site"
        elif "nodal" in info["roles"]:
            why = "point nodal du bassin (seuils propres), pas un point de référence de cette zone"
        elif info["zones"]:
            why = f"point de référence d'une autre zone ({', '.join(sorted(info['zones']))})"
        else:
            why = "point de référence sans zone VigiEau 2022 (ex. nappe infra-toarcienne), pas de cette zone"
        excluded.append({"rule_id": r.rule_id, "point": point, "raison": why})
    return kept, excluded


def select_side(rows, zone_code, zone_type, level, day, use, gov, user_type):
    """[(row, period)] that apply on `day` at `level`: answer.select_rows (zone, level, use + general rows, user type,
    resource, Annexe 4 out), then the season resolved by allocation.row_period (spring / summer on each date)."""
    if not level or level == "aucune":
        return []
    out = []
    for r, _ in A.select_rows(rows, zone_code, level, day, use, gov, user_type=user_type or A.USER_TYPE,
                              limit=10_000, resource_type=zone_type):
        ps = AL.row_period(r, day)
        if ps is not None:
            out.append((r, ps))
    return out[:MAX_ROWS_SIDE]


def _row_fact(r, ps):
    d = {"rule_id": r.rule_id, "arrete": r.source.doc_numero,
         "type_arrete": "arrêté de restriction" if r.source.doc_type == "arrete_restriction" else "arrêté-cadre",
         "article": short_article(r.source.article), "page": r.source.page,
         "portee": ("générale (tous prélèvements)" if r.water_use.value == "tous_prelevements" else "propre à l'usage"),
         "usage": r.water_use.value, "usage_texte": r.use_text, "niveaux": [_lvl(l.value) for l in r.levels],
         "mesure": r.measure.value, "mesure_texte": " ".join(r.measure_text.split()),
         "saison": AL.period_label(r, ps)}
    opt = {"reduction_volume": f"{r.volume_reduction_pct} %" if r.volume_reduction_pct is not None else None,
           "creneaux_autorises": _slots(r.time_slots_allowed), "creneaux_interdits": _slots(r.time_slots_forbidden),
           "jours": r.days_rule, "exceptions": r.exceptions, "zone_texte": r.zone_text,
           "ressources": r.resource_types or None,
           "lu_par_vision": True if r.source.extraction_method == "vision" else None,
           "extrait": " ".join(r.source.source_excerpt.split())[:EXCERPT_CHARS]}
    d.update({k: v for k, v in opt.items() if v not in (None, [], "")})
    return d


def _order_fact(inf):
    o = inf.get("order")
    if not o:
        return {"niveau": _lvl(inf["level"]), "arrete": None,
                "note": "aucun arrêté de restriction en vigueur (VigiEau 2022)"}
    return {"niveau": _lvl(inf["level"]), "arrete": o["numero"], "depuis": _fr(o["date_debut"]),
            "jusqu_au": _fr_or_none(o.get("date_fin")), "pdf": o.get("pdf"), "source": "VigiEau 2022"}


def _season_bounds():
    sp = T.period_bounds(AL.SEASON_TEXT["ddt86"]["spring"], 2022)
    su = T.period_bounds(AL.SEASON_TEXT["ddt86"]["summer"], 2022)
    return {"printemps": f"du {_fr(sp[0])} au {_fr(sp[1])}", "ete": f"du {_fr(su[0])} au {_fr(su[1])}"}


def find_conflicts(sides, used, today, asked):
    """Rows of one same day (today, and the asked day when its order is known) that give different volume cuts or
    different forbidden time slots. Code only flags them; the model must say which one applies (or that it cannot
    tell), and verify() checks it did."""
    out = []
    for side, d in (("today", today), ("asked_day", asked)):
        ids = sides.get(side) or []
        if side == "asked_day" and d == today:
            continue
        label = "aujourd'hui" if side == "today" else f"le {_fr(d)}"
        pct = {i: f"{used[i][0].volume_reduction_pct:g} %" for i in ids if used[i][0].volume_reduction_pct is not None}
        pct = _same_coverage(pct, used)
        if len(set(pct.values())) > 1:
            out.append({"side": side, "day_label": label, "type": "reduction_volume",
                        "type_label": "réduction de volume", "values": pct})
        slots = {i: ", ".join(_slots(used[i][0].time_slots_forbidden)) for i in ids
                 if used[i][0].time_slots_forbidden}
        slots = _same_coverage(slots, used)
        if len(set(slots.values())) > 1:
            out.append({"side": side, "day_label": label, "type": "creneaux_interdits",
                        "type_label": "créneaux interdits", "values": slots})
    return out


def _covers_same(a, b):
    """Two rows cover the same withdrawals: same measuring point (or one is a general rule) and compatible resources."""
    ia, ib = indicator_of(a), indicator_of(b)
    if ia and ib and _key(ia) != _key(ib):
        return False
    ra, rb = set(a.resource_types or []), set(b.resource_types or [])
    return not ra or not rb or bool(ra & rb)


def _same_coverage(values, used):
    """Keep only the rows whose value differs from another row covering the same withdrawals."""
    ids = list(values)
    keep = {i for i in ids for j in ids if i != j and values[i] != values[j]
            and _covers_same(used[i][0], used[j][0])}
    return {i: v for i, v in values.items() if i in keep}


def gather_facts(profile, site, understanding, today, rules=None):
    """Step (b), code only. Returns a dict: `prompt` (the facts given to the model), `rows` {rule_id: RuleRow},
    `sides` (rule ids per side), the raw in-force / forecast blocks for the API, and flags for the deterministic paths."""
    rows = rules if rules is not None else load_all_rules()
    use = understanding["water_use"]
    user_type = understanding.get("user_type") or profile.get("user_type")
    want = understanding.get("resource") or C.SOURCE_TYPE.get(site.get("water_source"))
    asked = date.fromisoformat(understanding.get("day") or today.isoformat())

    cands = C.zones_at(site["lon"], site["lat"])
    zones = [z for z in cands if z["type"] == want] or C.parcel_zones(site)["zones"]
    if not zones:
        return {"no_zone": True, "today": today, "asked_day": asked}
    per_zone = [(z, C.level_in_force(z["code"], z["type"], today)) for z in zones]
    zone, inf = max(per_zone, key=lambda x: C.LEVEL_RANK.get(x[1]["level"], 0))
    code, ztype = zone["code"], zone["type"]
    rows, excluded = split_by_indicator(rows, code)  # only this zone's own measuring points (and general rules)
    related = A.RELATED_USES.get(use, {use}) | {"tous_prelevements"}
    by_id = {r.rule_id: r for r in (rules if rules is not None else load_all_rules())}
    excluded = [e for e in excluded  # reported: the rows that would otherwise have reached this site
                if A.zone_matches(by_id[e["rule_id"]], code, C.governing_docs(inf["order"]) or {
                    by_id[e["rule_id"]].source.doc_id})
                and by_id[e["rule_id"]].water_use.value in related
                and (not by_id[e["rule_id"]].resource_types or ztype in by_id[e["rule_id"]].resource_types)]
    gov_today = C.governing_docs(inf["order"])

    used, sides = {}, {}

    def keep(pairs):
        for r, ps in pairs:
            used.setdefault(r.rule_id, (r, ps))
        return [r.rule_id for r, _ in pairs]

    sides["today"] = keep(select_side(rows, code, ztype, inf["level"], today, use, gov_today, user_type))

    # asked day: known only when it is past, or tomorrow with the order already published (orders land the day before)
    asked_block, inf_asked = None, None
    if asked != today:
        if asked < today or asked <= today + timedelta(days=1):
            inf_asked = C.level_in_force(code, ztype, asked)
            sides["asked_day"] = keep(select_side(rows, code, ztype, inf_asked["level"], asked, use,
                                                  C.governing_docs(inf_asked["order"]), user_type))
            asked_block = {**_order_fact(inf_asked), "jour": _day_label(asked), "regles": sides["asked_day"]}
            if asked > today:
                asked_block["note"] = ("arrêté déjà publié dans VigiEau pour ce jour (les arrêtés sont publiés la veille "
                                       "de leur entrée en vigueur)") if inf_asked["order"] else asked_block.get("note")
        else:
            horizon = (asked - today).days
            asked_block = {"jour": _day_label(asked), "niveau": None,
                           "note": (f"niveau en vigueur ce jour-là pas encore connu (aucun arrêté publié) : voir la "
                                    f"prévision" + ("" if horizon <= max(C.HORIZONS) else
                                                    f" ; ce jour est au-delà de l'horizon de prévision "
                                                    f"({max(C.HORIZONS)} jours)"))}

    fc = C.forecast_for(code, today)
    fc_h = []
    for h in fc.get("horizons", []):
        if not h.get("available"):
            fc_h.append({"jours": h["horizon_days"], "disponible": False, "note": h.get("note")})
            continue
        fdate = date.fromisoformat(h["date"])
        gov = AL.forecast_gov_docs(code, ztype, inf["order"], fdate)
        ids = keep(select_side(rows, code, ztype, h["level"], fdate, use, gov, user_type))
        sides[f"forecast_{h['horizon_days']}"] = ids
        fc_h.append({"jours": h["horizon_days"], "date": _day_label(fdate),
                     "par_rapport_au_jour_demande": ("avant le jour demandé" if fdate < asked else
                                                     "le jour demandé" if fdate == asked else "après le jour demandé"),
                     "niveau_le_plus_probable": _lvl(h["level"]),
                     "probabilite_de_ce_niveau": _pct(h.get("probability")),
                     "p_au_moins_alerte": _pct(h.get("p_ge_alerte")),
                     "p_crise": _pct(h.get("p_ge_crise")) or "aucun seuil de crise applicable",
                     "regles_au_niveau_prevu": ids})

    prompt = {
        "aujourd_hui": _day_label(today),
        "jour_demande": _day_label(asked),
        "entreprise": {"nom": profile["name"], "type": profile.get("kind"), "type_usager": user_type},
        "site": {"site_id": site["parcel_id"], "nom": site["name"], "culture": site.get("crop"),
                 "activite": site.get("activity"), "ressource": SOURCE_LABEL.get(site.get("water_source"))},
        "usage_compris": {"usage": use, "libelle": A.USE_LABEL.get(use, use),
                          "origine_eau_autre": understanding.get("other_source")},
        "zone": {"code": code, "nom": zone["name"], "type": C.TYPE_LABEL.get(ztype, ztype)},
        "en_vigueur_aujourdhui": {**_order_fact(inf), "regles": sides["today"]},
        "en_vigueur_jour_demande": asked_block,
        "prevision": ({"disponible": True, "emise_le": _fr(fc["issued_on"]), "mesures_du": _fr_or_none(fc.get("data_date")),
                       "horizons": fc_h, "incertitude": C.uncertainty_note(),
                       "nature": "prévision de notre modèle, pas une décision du préfet"}
                      if fc.get("available") else
                      {"disponible": False, "note": fc.get("uncertainty")}),
        "saisons_2022_arretes_cadre": _season_bounds(),
        "regles": {rid: _row_fact(r, ps) for rid, (r, ps) in used.items()},
    }
    conflicts = find_conflicts(sides, used, today, asked)
    if conflicts:
        prompt["conflits_a_trancher"] = [{"jour": c["day_label"], "type": c["type_label"], "valeurs": c["values"]}
                                         for c in conflicts]
    if any(r.source.extraction_method == "vision" for r, _ in used.values()):
        prompt["note_vision"] = ("des règles viennent d'un arrêté de restriction scanné, lu par un modèle de vision : "
                                 "le dire dans la réponse")
    restriction_coming = (C.LEVEL_RANK.get(inf["level"], 0) > 0
                          or (inf_asked is not None and C.LEVEL_RANK.get(inf_asked["level"], 0) > 0)
                          or any(C.LEVEL_RANK.get(h.get("level"), 0) > 0 for h in fc.get("horizons", [])
                                 if h.get("available")))
    return {"no_zone": False, "prompt": prompt, "rows": {rid: r for rid, (r, _) in used.items()},
            "periods": {rid: ps for rid, (_, ps) in used.items()}, "sides": sides,
            "zone": zone, "per_zone": per_zone, "inf": inf, "inf_asked": inf_asked, "fc": fc,
            "today": today, "asked_day": asked, "use": use, "restriction_coming": restriction_coming,
            "conflicts": conflicts, "excluded": excluded,
            "candidates": cands}


# =====================================================================================================================
# (c) reasoning
# =====================================================================================================================

REASON_SYSTEM = """Tu es le conseiller Nivo pour une entreprise qui dépend de l'eau (Vienne, 86). Tu reçois la question, la situation comprise et des FAITS calculés par notre code : zone d'alerte, niveau en vigueur et arrêté, prévision à 7/14/21 jours avec son incertitude, et les lignes de règles des arrêtés (chacune avec un rule_id). Ton travail : raisonner sur ces faits pour donner un verdict et un plan d'action.

Règles strictes :
1. Utilise UNIQUEMENT les faits. N'écris aucun chiffre, pourcentage, horaire, date ou probabilité absent des faits ; ne calcule rien (pas de date, pas de pourcentage, pas de volume nouveaux) : recopie les valeurs telles qu'elles sont écrites, les dates au format JJ/MM/AAAA. Pour situer le jour demandé par rapport à la prévision, lis le champ par_rapport_au_jour_demande de chaque horizon (la prévision donne la probabilité d'atteindre un niveau d'ici la date de l'horizon) ; ne compare pas les dates toi-même.
2. Chaque affirmation sur la réglementation s'appuie sur une ligne fournie : mets son rule_id dans "cites" ; dans le texte, écris « art. <article> » ou « annexe <n> » de l'arrêté <arrete>. N'écris pas les rule_id dans le texte.
3. Conflits entre lignes : printemps contre été — seule la saison indiquée pour le jour compte ; arrêté de restriction contre arrêté-cadre — l'arrêté de restriction prime s'il a une ligne pour cet usage. Les faits listent dans conflits_a_trancher les lignes d'un même jour et pour ce même site qui donnent des valeurs différentes (réduction de volume, créneaux interdits). Pour CHACUN (règle par défaut, en attente de la décision de la personne) : dis laquelle s'applique seulement si l'arrêté lui-même le dit (cite la ligne qui le dit) ; sinon écris que tu ne peux pas trancher, nomme les deux règles (valeur et article) et renvoie vers la DDT de la Vienne. Remplis "conflicts" (applies = null quand tu ne tranches pas). Si une ligne est lu_par_vision, dis que l'arrêté a été lu sur un scan par un modèle de vision.
4. Dis clairement ce que tu ne peux pas trancher (usage absent des tableaux, exception à vérifier, saison « période à vérifier », eau qui ne vient pas d'un prélèvement en rivière ou nappe).
5. verdict_today : pour le jour demandé, selon le niveau en vigueur ce jour-là (en_vigueur_jour_demande s'il a un niveau, sinon en_vigueur_aujourdhui) : "oui", "non", "sous_conditions" (autorisé avec limites : créneaux, réduction de volume, jours, exceptions) ou "inconnu". La vigilance n'est pas une restriction : seulement de la sensibilisation.
6. answer : français simple, toujours en vouvoyant (jamais « tu », « ta », « ton »), style WhatsApp, 700 caractères maximum (au-delà de 900 la réponse est rejetée), le détail va dans le plan. Trois parties, dans cet ordre :
   « En vigueur aujourd'hui (JJ/MM) : <niveau de en_vigueur_aujourdhui> (arrêté <son numéro>) … » — seulement ce qui s'applique aujourd'hui, jamais le niveau d'un autre jour ;
   « Le JJ/MM (arrêté déjà publié) : <niveau> (arrêté <son numéro>) … » — seulement si en_vigueur_jour_demande a un niveau pour un autre jour ;
   « Prévision : … » — prévision de notre modèle, pas une décision du préfet, toujours avec son incertitude.
7. plan : 2 à 4 étapes concrètes et priorisées pour les 1 à 3 prochaines semaines, adaptées au métier et au site (culture, activité), dès qu'une restriction est en vigueur (aujourd'hui ou le jour demandé) ou annoncée par la prévision (niveau prévu au moins vigilance) ; sinon []. Si moins de 2 étapes ont du sens, dis pourquoi dans plan_note. Chaque étape : {"when": "aujourd'hui" / "avant le JJ/MM/AAAA" / "d'ici 7 jours"…, "action": ..., "why": ..., "cites": [rule_id ou "forecast"]}. Une étape « aujourd'hui » ne cite que des règles de en_vigueur_aujourdhui.regles (ou "forecast").
8. Le plan ne recommande JAMAIS de prélever, pomper, remplir, stocker ou irriguer davantage ou en avance pour devancer une restriction annoncée. Il dit ce qui est permis aujourd'hui et recommande la sobriété et la préparation (dérogation, organisation dans le cadre des règles, suivi des arrêtés).

Réponds uniquement avec un objet JSON, sans texte autour :
{"verdict_today": "oui"|"non"|"sous_conditions"|"inconnu", "answer": "...", "plan": [...], "plan_note": null, "conflicts": [{"rule_ids": ["..."], "applies": "rule_id ou null", "why": "..."}], "cites": ["rule_id", ...]}"""


def reason_messages(question, understanding, facts):
    ctx = {"question": question, "intent": understanding.get("intent"), "faits": facts["prompt"]}
    return [{"role": "system", "content": REASON_SYSTEM},
            {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)}]


# =====================================================================================================================
# verification — code
# =====================================================================================================================

MONTHS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
          "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}
_NUM = r"\d+(?:[.,]\d+)?"


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return s.replace(" ", " ").replace("\xa0", " ")


def _f(x):
    return float(x.replace(",", "."))


def number_tokens(text):
    """Typed numbers in a French text: ('date', month, day), ('hour', h, min), ('pct', v), ('num', v).
    Numbers inside a date / hour / percentage are not counted again as bare numbers."""
    t = _norm(text)
    toks, spans = set(), []

    def mark(m):
        spans.append(m.span())

    for m in re.finditer(r"\b(20\d\d)-(\d\d)-(\d\d)\b", t):
        toks |= {("date", int(m[2]), int(m[3])), ("num", float(m[1]))}
        mark(m)
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t):
        toks.add(("date", int(m[2]), int(m[1])))
        mark(m)
    for m in re.finditer(r"\b(\d{1,2})(?:er|e|eme)?\s+(" + "|".join(MONTHS) + r")(?:\s+(\d{4}))?\b", t):
        toks.add(("date", MONTHS[m[2]], int(m[1])))
        mark(m)
    for m in re.finditer(r"\b(\d{1,2}):(\d{2})\b", t):
        toks.add(("hour", int(m[1]), int(m[2])))
        mark(m)
    for m in re.finditer(r"\b(\d{1,2})\s?(?:h|heures?)\s?(\d{2})?(?![a-z0-9])", t):
        toks.add(("hour", int(m[1]), int(m[2] or 0)))
        mark(m)
    pct_num = r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)"  # a percentage has at most 3 digits ("2022 et 93 %" is no range)
    for m in re.finditer(pct_num + r"\s*%?\s*(?:a|-|et)\s*" + pct_num + r"\s*%", t):
        toks |= {("pct", _f(m[1])), ("pct", _f(m[2]))}
        mark(m)
    for m in re.finditer(r"(" + _NUM + r")\s*%", t):
        toks.add(("pct", _f(m[1])))
        mark(m)
    for m in re.finditer(_NUM, t):
        if not any(a <= m.start() < b for a, b in spans):
            toks.add(("num", _f(m[0])))
    return toks


def allowed_numbers(facts, extra_texts=()):
    """Every number the model may write: those in the facts given to it (and the question)."""
    text = json.dumps(facts["prompt"], ensure_ascii=False) + " " + " ".join(extra_texts)
    toks = number_tokens(text)
    # bare numbers may repeat any component (e.g. "le 20" for 2022-05-20, "11" for 11h)
    for k in list(toks):
        for v in k[1:]:
            toks.add(("num", float(v)))
    return toks


def _strip_ids(text, facts):
    """Remove identifiers whose digits are not claims: rule ids, order numbers, articles, pages, zone codes."""
    t = _norm(text)
    ids = list(facts["rows"]) + [facts["zone"]["code"]] if facts.get("rows") is not None else []
    for r in (facts.get("rows") or {}).values():
        ids += [r.source.doc_numero, r.source.article]
    for inf in (facts.get("inf"), facts.get("inf_asked")):
        if inf and inf.get("order"):
            ids.append(inf["order"]["numero"])
    for s in sorted({_norm(x) for x in ids if x}, key=len, reverse=True):
        t = t.replace(s, " ")
    t = re.sub(r"\S*_\S*", " ", t)  # any token with an underscore (order numbers, codes)
    t = re.sub(r"\b(?:art(?:icle)?s?\.?|annexes?)\s*(?:n\s*[°o]\s*)?(?:\d+|[ivx]+)(?:\s*[.\-]\s*\d+)*", " ", t)
    t = re.sub(r"\b(?:pages?|p\.)\s*\d+", " ", t)
    return t


def check_numbers(texts, facts, allowed):
    bad = []
    for txt in texts:
        for k in sorted(number_tokens(_strip_ids(txt, facts)), key=str):
            if k[0] == "num" and k in allowed:
                continue
            if k[0] != "num" and k in allowed:
                continue
            if k[0] == "date" and k == ("date", facts["asked_day"].month, facts["asked_day"].day):
                continue
            if k[0] == "num" and k[1] == 2022:
                continue
            bad.append(_fmt_tok(k))
    return sorted(set(bad))


def _fmt_tok(k):
    if k[0] == "date":
        return f"date {k[2]:02d}/{k[1]:02d}"
    if k[0] == "hour":
        return f"heure {k[1]}h{k[2]:02d}"
    if k[0] == "pct":
        return f"{k[1]:g} %"
    return f"{k[1]:g}"


def _article_keys(art):
    return A.article_keys(art) or A.article_keys("article " + art)


def check_articles(text, facts):
    """Articles named in the text must be the article of a row given (bare '4.1.1' articles handled)."""
    allowed = set()
    for r in facts["rows"].values():
        allowed |= _article_keys(r.source.article) | _article_keys(short_article(r.source.article))
    return [f"{k[0]} {k[1]}" for k in sorted(A.article_keys(text or "")) if not A._key_ok(k, allowed)]


RETRY_KEYS = ("parse", "numbers", "articles", "length", "structure", "conflicts", "drawdown", "tutoiement",
              "plan_size", "timing", "grounding")
FATAL_KEYS = ("parse", "numbers", "articles")  # still failing after the retry -> deterministic summary
PROBLEM_KEYS = RETRY_KEYS + ("cites", "other")

LEVEL_WORDS = {"aucune": r"\baucun", "vigilance": r"\bvigilance\b", "alerte": r"\balerte\b(?!\s+renforcee)",
               "alerte_renforcee": r"\balerte\s+renforcee\b", "crise": r"\bcrise\b"}
RESOLVE_WORDS = r"s.?appliqu|\bprime\b|\bretenu|plus strict|\bprevaut\b|\bl.?emporte\b"
UNDECIDED_WORDS = r"ne (?:peux|peut|pouvons) pas trancher|impossible de trancher|ne sais pas laquelle|a verifier|a confirmer"
TUTOIEMENT = re.compile(r"\b(tu|ta|ton|tes|toi)\b")
_DRAW_VERBS = (r"remplir|remplissez|remplis|stocker|stockez|faire le plein|faites le plein|pomper|pompez|prelever|"
               r"prelevez|irriguer|irriguez|arroser|arrosez")
_DRAW_WHEN = (r"maintenant|des aujourd|tout de suite|en avance|par anticipation|avant (?:la |le |l.|que )?"
              r"(?:interdiction|crise|restriction|passage|arrete|alerte|coupure)|tant que|davantage|plus d.eau|"
              r"au maximum|a fond")
DRAWDOWN = [re.compile(rf"\b(?:{_DRAW_VERBS})\b[^.;]{{0,60}}\b(?:{_DRAW_WHEN})"),
            re.compile(rf"(?:en avance|par anticipation|avant (?:la |le |l.|que )?(?:interdiction|crise|restriction|"
                       rf"coupure))[^.;]{{0,40}}\b(?:{_DRAW_VERBS})\b")]
# "n'attendez pas pour remplir", "remplissez au plus vite": pushing to act, not a negation
_URGE = r"n.?attende?z? pas|ne tarde[sz]? pas|n.?hesite[sz]? pas|sans attendre|au plus vite|des que possible|depechez"
DRAWDOWN += [re.compile(rf"(?:{_URGE})[^.;]{{0,40}}\b(?:{_DRAW_VERBS})\b"),
             re.compile(rf"\b(?:{_DRAW_VERBS})\b[^.;]{{0,60}}(?:{_URGE})")]


def _fr_dates(text):
    """ISO dates written by the model -> JJ/MM/AAAA (the format of the facts)."""
    return re.sub(r"\b(20\d\d)-(\d\d)-(\d\d)\b", r"\3/\2/\1", text or "")


NEGATION = re.compile(r"\b(?:sans|ne|n'|jamais|pas|eviter|evitez|ni|aucun|aucune|plutot que)\b|\bn'")


def anticipatory_drawdown(text):
    """True when a text recommends drawing more water ahead of a coming restriction (product rule: never).
    A match negated in its own clause ("sans pomper davantage", "ne rien stocker ni prélever en avance") is not one."""
    t = _norm(text).replace("’", "'")
    for p in DRAWDOWN:
        for m in p.finditer(t):
            clause = re.split(r"[.;:,!?]", t[max(0, m.start() - 40):m.start()])[-1]
            clause = re.sub(_URGE, " ", clause)  # "n'attendez pas pour remplir" is no negation
            if not NEGATION.search(clause):
                return True
    return False


def _asked_marker(t, d):
    return re.search(rf"\ble {d.day}/{d.month:02d}\b|\ble {d.day:02d}/{d.month:02d}\b", t)


def check_structure(text, facts):
    """The in-force part names today's level; the asked day (order already published) has its own part naming its
    level. Returns a list of problems."""
    t = _norm(text)
    probs = []
    i = t.find("en vigueur aujourd")
    today_level = facts["inf"]["level"]
    asked = facts.get("inf_asked") if facts.get("asked_day") != facts.get("today") else None
    m = _asked_marker(t, facts["asked_day"]) if asked else None
    if i < 0:
        return [f"la partie « En vigueur aujourd'hui : … » est absente (niveau aujourd'hui : {_lvl(today_level)})"]
    p = t.find("prevision", i)
    ends = [x for x in ((m.start() if m and m.start() > i else None), (p if p > i else None)) if x is not None]
    seg = t[i:min(ends) if ends else len(t)]
    if not re.search(LEVEL_WORDS.get(today_level, re.escape(_norm(_lvl(today_level)))), seg):
        probs.append(f"la partie « En vigueur aujourd'hui » ne dit pas le niveau en vigueur aujourd'hui "
                     f"({_lvl(today_level)}) ; n'y mets pas le niveau d'un autre jour")
    o = facts["inf"].get("order")
    if o and _norm(o["numero"]) not in seg:
        probs.append(f"la partie « En vigueur aujourd'hui » ne nomme pas l'arrêté en vigueur aujourd'hui "
                     f"({o['numero']})")
    if asked:
        lab = f"Le {_fr(facts['asked_day'])[:5]} (arrêté déjà publié)"
        if not m:
            probs.append(f"le jour demandé n'a pas sa propre partie « {lab} : {_lvl(asked['level'])} … »")
        else:
            p2 = t.find("prevision", m.start())
            seg2 = t[m.start():p2 if p2 > m.start() else len(t)]
            if not re.search(LEVEL_WORDS.get(asked["level"], re.escape(_norm(_lvl(asked["level"])))), seg2):
                probs.append(f"la partie « {lab} » ne dit pas le niveau de ce jour ({_lvl(asked['level'])})")
            if asked.get("order") and _norm(asked["order"]["numero"]) not in seg2:
                probs.append(f"la partie « {lab} » ne nomme pas l'arrêté de ce jour ({asked['order']['numero']})")
    return probs


GROUNDED_TERMS = {"dérogation": r"derogation", "interdiction": r"\binterdi"}


def _row_text(r):
    return _norm(" ".join([r.measure_text or "", " ".join(r.exceptions or []), r.source.source_excerpt or ""]))


def ungrounded(text, cited_rows):
    """Terms ('dérogation', 'interdiction') a text asserts without any cited row saying so. A negated mention ("pas
    d'interdiction", "aucune dérogation") is not an assertion."""
    t = _norm(text).replace("’", "'")
    out = []
    for term, pat in GROUNDED_TERMS.items():
        asserted = False
        for m in re.finditer(pat, t):
            clause = re.split(r"[.;:,!?]", t[max(0, m.start() - 30):m.start()])[-1]
            if not NEGATION.search(clause):
                asserted = True
        if asserted and not any(re.search(pat, _row_text(r)) or (term == "interdiction" and r.measure.value == "interdit")
                                for r in cited_rows):
            out.append(term)
    return out


def check_conflicts(parsed, text, facts):
    """Every conflict flagged by code is resolved in `conflicts` and in the answer text (value kept + why), or the
    answer says it cannot decide."""
    probs = []
    given = [e for e in (parsed.get("conflicts") or []) if isinstance(e, dict)] if isinstance(
        parsed.get("conflicts"), list) else []
    t = _norm(text)
    toks = number_tokens(text)
    for c in facts.get("conflicts") or []:
        ids = set(c["values"])
        what = f"{c['type_label']} {c['day_label']} : " + " / ".join(f"{v} ({k})" for k, v in c["values"].items())
        e = next((e for e in given if ids & set(x for x in (e.get("rule_ids") or []) if isinstance(x, str))), None)
        if e is None:
            probs.append(f"conflit non tranché ({what}) : dis laquelle s'applique ou que tu ne peux pas trancher")
            continue
        a = e.get("applies")
        if a in (None, "", "null"):
            if not re.search(UNDECIDED_WORDS, t):
                probs.append(f"conflit ({what}) laissé ouvert : la réponse doit dire que tu ne peux pas trancher")
        elif a not in ids:
            probs.append(f"conflit ({what}) : la règle retenue {a!r} n'est pas une des lignes en conflit")
        elif not number_tokens(c["values"][a]) <= toks or not re.search(RESOLVE_WORDS, t):
            probs.append(f"conflit ({what}) : la réponse doit écrire la valeur retenue ({c['values'][a]}) et dire "
                         f"qu'elle s'applique, et pourquoi")
    return probs


def verify(parsed, facts, understanding, question):
    """Returns (clean output, problems dict). Invalid cites are dropped (plan steps left without any cite too)."""
    rows = facts["rows"]
    out = {"verdict": "inconnu", "answer": "", "plan": [], "cites": [], "plan_note": None, "conflicts": []}
    prob = {k: [] for k in PROBLEM_KEYS}
    if not isinstance(parsed, dict):
        prob["parse"].append("réponse du modèle non JSON")
        return out, prob
    v = str(parsed.get("verdict_today") or "").strip().lower().replace(" ", "_")
    if v not in VERDICTS:
        prob["other"].append(f"verdict hors énumération : {parsed.get('verdict_today')!r}")
        v = "inconnu"
    out["verdict"] = v
    text = _fr_dates(str(parsed.get("answer") or "").strip())
    if not text:
        prob["parse"].append("réponse vide")
    out["answer"] = text
    if len(text) > ANSWER_MAX_CHARS:
        prob["length"].append(f"réponse de {len(text)} caractères, au-delà de {ANSWER_MAX_CHARS} (format WhatsApp)")
    cites = parsed.get("cites") if isinstance(parsed.get("cites"), list) else []
    out["cites"] = list(dict.fromkeys(c for c in cites if isinstance(c, str) and c in rows))
    prob["cites"] = [f"rule_id cité absent des règles fournies : {c!r}" for c in cites
                     if not (isinstance(c, str) and (c in rows or c == "forecast"))]
    for rid in re.findall(r"\b\d{4,6}-p\d+-\d+\b", text):  # rule ids written in the text
        if rid not in rows:
            prob["cites"].append(f"rule_id dans le texte absent des règles fournies : {rid!r}")
    today_ids = set(facts["sides"].get("today") or [])
    plan = parsed.get("plan") if isinstance(parsed.get("plan"), list) else []
    for step in plan[:4]:
        if not isinstance(step, dict):
            continue
        sc = [c for c in step.get("cites") if isinstance(c, str)] if isinstance(step.get("cites"), list) else []
        good = [c for c in sc if c in rows or c == "forecast"]
        bad = [c for c in sc if c not in good]
        if bad:
            prob["cites"].append(f"étape du plan : rule_id absents des règles fournies {bad}")
        when = _fr_dates(str(step.get("when") or ""))
        if "aujourd" in _norm(when):  # a step for today cites only rules in force today (or the forecast)
            late = [c for c in good if c != "forecast" and c not in today_ids]
            if late:
                prob["timing"].append(f"étape « {when} » : {late} ne sont pas en vigueur aujourd'hui")
                good = [c for c in good if c not in late]
        if not good:
            prob["cites"].append(f"étape du plan sans citation valide retirée : {step.get('action')!r}")
            continue
        out["plan"].append({"when": when, "action": _fr_dates(str(step.get("action") or "")),
                            "why": _fr_dates(str(step.get("why") or "")), "cites": good})
    out["plan_note"] = (str(parsed.get("plan_note")).strip() or None) if parsed.get("plan_note") else None
    out["conflicts"] = [e for e in (parsed.get("conflicts") or []) if isinstance(e, dict)] if isinstance(
        parsed.get("conflicts"), list) else []
    if rows and not out["cites"]:
        prob["parse"].append("aucun rule_id valide cité")
    allowed = allowed_numbers(facts, [question, understanding.get("day") or ""])
    texts = [text] + [f"{s['when']} {s['action']} {s['why']}" for s in out["plan"]]
    prob["numbers"] = [f"chiffre absent des faits : {b}" for b in check_numbers(texts, facts, allowed)]
    prob["articles"] = [f"{a} ne figure dans aucune des règles fournies" for a in check_articles(" ".join(texts), facts)]
    prob["structure"] = check_structure(text, facts)
    for s in out["plan"]:  # a plan step may say "dérogation" / "interdiction" only when a row it cites says so
        bad = ungrounded(f"{s['action']} {s['why']}", [rows[c] for c in s["cites"] if c in rows])
        if bad:
            prob["grounding"].append(f"étape « {s['action']} » : {', '.join(bad)} dit sans qu'aucune règle citée par "
                                     f"l'étape ne le dise")
    bad = ungrounded(text, [rows[c] for c in out["cites"]])
    if bad:
        prob["grounding"].append(f"la réponse dit {', '.join(bad)} sans qu'aucune règle citée ne le dise")
    prob["conflicts"] = check_conflicts(parsed, text, facts)
    prob["drawdown"] = [f"étape qui pousse à prélever plus ou en avance avant une restriction : {s['action']!r}"
                        for s in out["plan"] if anticipatory_drawdown(f"{s['action']} {s['why']}")]
    if anticipatory_drawdown(text):
        prob["drawdown"].append("la réponse pousse à prélever plus ou en avance avant une restriction")
    if TUTOIEMENT.search(_norm(" ".join(texts))):
        prob["tutoiement"].append("la réponse tutoie : vouvoie (« vous », « votre »)")
    if facts.get("restriction_coming") and len(out["plan"]) < 2 and not out["plan_note"]:
        prob["plan_size"].append(f"plan de {len(out['plan'])} étape(s) : 2 à 4 étapes, ou dis pourquoi dans plan_note")
    return out, prob


def _needs_retry(prob):
    return any(prob.get(k) for k in RETRY_KEYS)


def _is_fatal(prob):
    return any(prob.get(k) for k in FATAL_KEYS)


def _problems(prob):
    return [p for k in PROBLEM_KEYS for p in prob.get(k, [])]


def _retry_message(prob):
    errs = _problems(prob)
    return ("Votre réponse a été rejetée par la vérification automatique : " + " ; ".join(errs) + ". Corrigez-la : "
            "n'écrivez que des chiffres, dates, horaires et pourcentages présents dans les faits, ne citez que des "
            "rule_id et des articles des règles fournies, respectez les trois parties (aujourd'hui / jour déjà publié / "
            "prévision) et tranchez chaque conflit. Renvoyez l'objet JSON complet.")


# =====================================================================================================================
# deterministic pieces
# =====================================================================================================================

def _in_force_block(inf, zone, rows):
    articles = sorted({short_article(r.source.article) for r in rows})
    b = A._in_force_block(inf, zone, articles)
    if b.get("order"):
        b["order"]["article"] = (", ".join(a if a.startswith("Annexe") else f"art. {a}" for a in articles)
                                 if articles else "article non cité (voir le PDF de l'arrêté)")
    return b


def _forecast_block(facts):
    fc = facts["fc"]
    b = A._forecast_block(fc)
    if fc.get("available"):
        b["uncertainty_note"] = C.uncertainty_note()
    b["rules_at_forecast_level"] = {k.split("_")[1]: v for k, v in facts["sides"].items() if k.startswith("forecast_")}
    return b


def _citation(r, ps):
    c = A._citation(r)
    c.update({"extraction_method": r.source.extraction_method, "season": AL.period_label(r, ps),
              "article_label": short_article(r.source.article),
              "scope": "générale (tous prélèvements)" if r.water_use.value == "tous_prelevements" else "usage"})
    return c


def _order_citation(inf):
    o = inf.get("order")
    if not o:
        return None
    return {"rule_id": None, "title": o["title"], "article": None, "doc_numero": o["numero"],
            "doc_type": "arrete_restriction", "doc_id": o["arrete_id"], "page": None, "pdf": o["pdf"],
            "excerpt": None}


def _where(facts):
    z = facts["zone"]
    return f"la zone {z['name']} ({z['code']}, {C.TYPE_LABEL.get(z['type'], z['type'])})"


def _order_sentence(inf):
    return A._order_sentence(inf)


def _art_ref(r):
    a = short_article(r.source.article)
    return f"{'annexe ' + a.split()[1] if a.startswith('Annexe') else 'art. ' + a} de l'arrêté {r.source.doc_numero}"


def fallback_answer(facts):
    """Deterministic summary from the facts (no model): level in force, strictest rows per side, forecast."""
    today, use = facts["today"], facts["use"]
    lines = [f"En vigueur aujourd'hui ({_fr(today)}) pour {_where(facts)} : {_order_sentence(facts['inf'])}."]
    pairs = [(facts["rows"][i], facts["periods"][i]) for i in facts["sides"]["today"]]
    cites = []
    if pairs:
        s = AL.summarise(pairs, use)
        top = [facts["rows"][i] for i in s.get("strictest_rule_ids", [])[:2]]
        cites += [r.rule_id for r in top]
        lines.append(f"Pour {A.USE_LABEL.get(use, use)} : {s['summary']} — « {s['measure_text']} » "
                     f"({'; '.join(_art_ref(r) for r in top)}).")
    elif facts["inf"]["level"] != "aucune":
        lines.append(f"Aucune règle trouvée pour {A.USE_LABEL.get(use, use)} à ce niveau.")
    if facts.get("inf_asked") and facts["asked_day"] != today:
        lines.append(f"Le {_fr(facts['asked_day'])} (arrêté déjà publié) : {_order_sentence(facts['inf_asked'])}.")
        pairs = [(facts["rows"][i], facts["periods"][i]) for i in facts["sides"].get("asked_day", [])]
        if pairs:
            s = AL.summarise(pairs, use)
            top = [facts["rows"][i] for i in s.get("strictest_rule_ids", [])[:2]]
            cites += [r.rule_id for r in top if r.rule_id not in cites]
            lines.append(f"Ce jour-là, pour {A.USE_LABEL.get(use, use)} : {s['summary']} — « {s['measure_text']} » "
                         f"({'; '.join(_art_ref(r) for r in top)}).")
    lines.append(C.forecast_text(facts["fc"]))
    return "\n".join(lines), cites


VERDICT_OF_MEASURE = {"interdit": "non", "restreint": "sous_conditions", "autorise": "oui", "sensibilisation": "oui"}


def deterministic_verdict(facts):
    """Script baseline verdict: the strictest measure among the rows of the governing day (asked day when its order
    is known, else today). No rule interpretation beyond 'the strictest row wins'."""
    side = "asked_day" if "asked_day" in facts["sides"] else "today"
    inf = facts["inf_asked"] if side == "asked_day" else facts["inf"]
    if inf["level"] == "aucune":
        return "oui"
    pairs = [(facts["rows"][i], facts["periods"][i]) for i in facts["sides"].get(side, [])]
    if not pairs:
        return "inconnu"
    return VERDICT_OF_MEASURE.get(AL.summarise(pairs, facts["use"])["measure"], "inconnu")


def _structure_prefix(facts):
    lines = [f"En vigueur aujourd'hui ({_fr(facts['today'])}) : {_order_sentence(facts['inf'])}."]
    if facts.get("inf_asked") and facts["asked_day"] != facts["today"]:
        lines.append(f"Le {_fr(facts['asked_day'])} (arrêté déjà publié) : {_order_sentence(facts['inf_asked'])}.")
    return "\n".join(lines)


def _conflict_note(facts):
    parts = []
    for c in facts.get("conflicts") or []:
        refs = " / ".join(f"{v} ({_art_ref(facts['rows'][k])})" for k, v in c["values"].items())
        parts.append(f"{c['type_label']} {c['day_label']} : {refs}")
    return ("Attention, des règles différentes s'appliquent au même jour (" + " ; ".join(parts) + ") : je ne peux "
            "pas dire avec certitude laquelle vaut pour votre site ; vérifiez auprès de la DDT de la Vienne.")


def _ensure_forecast(text, facts):
    """The forecast part is always there and always carries its uncertainty."""
    fc = facts["fc"]
    low = _norm(text)
    if "prevision" not in low:
        return text + "\n" + C.forecast_text(fc), "partie prévision absente : texte déterministe ajouté"
    if fc.get("available") and not any(w in low for w in ("incertain", "incertitude", "trop sur", "intervalle a 90")):
        return text + "\nIncertitude : " + C.uncertainty_note(), "incertitude absente : note déterministe ajoutée"
    return text, None


def _ensure_vision(text, facts, cited):
    if any(facts["rows"][c].source.extraction_method == "vision" for c in cited if c in facts["rows"]):
        if "vision" not in _norm(text) and "scann" not in _norm(text):
            return text + ("\n(Règles de l'arrêté de restriction lues sur un arrêté scanné par un modèle de vision : à "
                           "vérifier sur le PDF.)")
    return text


# =====================================================================================================================
# main entry
# =====================================================================================================================

OUT_OF_SCOPE_ANSWER = ("Je réponds seulement aux questions sur l'eau que prélèvent vos sites et sur les restrictions "
                       "sécheresse (arrêtés en vigueur, prévision de restriction) ; je ne donne pas de prévisions "
                       "météo ni d'autres informations. Par exemple : « Puis-je irriguer demain avec le forage ? »")


def _base(question, today, profile, cid):
    return {"sample": False, "conversation_id": cid, "question": question, "day": today.isoformat(),
            "profile": {"profile_id": profile["profile_id"], "name": profile["name"], "fictitious": True},
            "understanding": None, "clarification_question": None, "plan": [], "verification": None,
            "status": None, "allowed": "inconnu", "answer": "", "in_force_today": None, "in_force_asked_day": None,
            "forecast": None, "citations": [], "model": None, "tokens": {"understanding": {}, "reasoning": {},
                                                                        "total": 0}, "notes": []}


def _det(path="deterministic"):
    return {"citations_ok": True, "numbers_ok": True, "retries": 0, "path": path, "problems": []}


def _prepare(profile, u, today, rules):
    """Shared by the advisor and the script baseline: site, facts, and the deterministic early answers."""
    site = next(p for p in profile["parcels"] if p["parcel_id"] == u["site_id"])
    out = {"site": {k: site.get(k) for k in ("parcel_id", "name", "crop", "activity", "water_source", "lon", "lat")},
           "tokens_reasoning": {}, "model": None}
    if not u.get("water_use"):
        out.update(status="use_not_understood", allowed="inconnu", plan=[], citations=[], verification=_det(),
                   answer="Je n'ai pas compris pour quel usage de l'eau vous posez la question : je ne peux pas "
                          "chercher la règle. Reformulez avec l'usage (irrigation, lavage, arrosage, process…).")
        return out, None
    facts = gather_facts(profile, site, u, today, rules=rules)
    if facts["no_zone"]:
        out.update(status="no_zone", allowed="inconnu", plan=[], citations=[], verification=_det(),
                   answer="Je ne trouve pas la zone d'alerte de ce site : je ne peux pas répondre.")
        return out, None
    inf, zone = facts["inf"], facts["zone"]
    all_rows = list(facts["rows"].values())
    out.update({"zone": {"code": zone["code"], "type": zone["type"], "name": zone["name"],
                         "type_label": C.TYPE_LABEL.get(zone["type"])},
                "forecast": _forecast_block(facts),
                "in_force_asked_day": ({**_in_force_block(facts["inf_asked"], zone,
                                                          [facts["rows"][i] for i in facts["sides"].get("asked_day", [])]),
                                        "day": facts["asked_day"].isoformat()} if facts["inf_asked"] else None),
                "facts_rule_ids": facts["sides"], "conflicts": facts["conflicts"],
                "excluded_rules": facts["excluded"]})
    fc_text = C.forecast_text(facts["fc"])
    if not all_rows and not facts["restriction_coming"]:  # no order in force and nothing coming
        out.update(status="no_order_in_force", allowed="oui", plan=[], verification=_det(),
                   in_force_today=_in_force_block(inf, zone, []), citations=[],
                   answer=(f"En vigueur aujourd'hui ({_fr(today)}) : aucun arrêté de restriction sécheresse n'est en "
                           f"vigueur pour {_where(facts)} selon VigiEau (données 2022) ; vos autorisations de "
                           f"prélèvement habituelles s'appliquent.\n{fc_text}"))
        return out, None
    if not all_rows:  # no rule row at all for the use (never guessed)
        txt = (f"Je n'ai trouvé aucune règle pour cet usage ({A.USE_LABEL.get(u['water_use'], u['water_use'])}) dans "
               f"les arrêtés que nous avons pu lire, ni pour le niveau en vigueur ni pour les niveaux prévus : je ne "
               f"peux pas dire si c'est autorisé. En vigueur aujourd'hui ({_fr(today)}) pour {_where(facts)} : "
               f"{_order_sentence(inf)}. Vérifiez l'arrêté ou demandez à la DDT de la Vienne.\n{fc_text}")
        oc = _order_citation(inf)
        out.update(status="no_matching_rule", allowed="inconnu", plan=[], verification=_det(), answer=txt,
                   in_force_today=_in_force_block(inf, zone, []), citations=[oc] if oc else [])
        return out, None
    return out, facts


def script_answer(profile, u, today, rules=None):
    """Script baseline (no model at all): same facts as the advisor, the deterministic summary (fallback_answer) and
    the verdict of the strictest row (deterministic_verdict). Used by eval/run.py --pipeline advisor."""
    t0 = time.perf_counter()
    out, facts = _prepare(profile, u, today, rules)
    if facts is not None:
        text, cites = fallback_answer(facts)
        out.update(status="script", allowed=deterministic_verdict(facts), answer=text, plan=[],
                   in_force_today=_in_force_block(facts["inf"], facts["zone"], [facts["rows"][c] for c in cites
                                                                                if c in facts["sides"]["today"]]),
                   citations=[_citation(facts["rows"][c], facts["periods"][c]) for c in cites],
                   verification=_det("script"))
    out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


def answer_from_understanding(question, profile, u, today, model="nebius", chat=None, rules=None):
    """Steps (b) + (c) + verification for an understanding that needs no clarification. Returns the response pieces
    (without conversation fields). Deterministic paths make no model call."""
    chat = chat or llm.chat
    out, facts = _prepare(profile, u, today, rules)
    if facts is None:
        return out
    inf, zone = facts["inf"], facts["zone"]
    miss = llm.missing(model)
    if miss:
        raise ModelUnavailable(f"model {model!r} is not configured: set {', '.join(miss)} in .env")
    msgs = reason_messages(question, u, facts)
    tokens, retries, clean, prob, first_problems = {}, 0, None, None, []
    for attempt in range(2):
        res, tok = _call(chat, model, msgs, REASON_MAX_TOKENS)
        _add_tokens(tokens, tok)
        out["model"] = res.get("model")
        clean, prob = verify(A.parse_model_json(res.get("text")), facts, u, question)
        if not _needs_retry(prob):
            break
        if attempt == 0:
            retries = 1
            first_problems = _problems(prob)
            msgs = msgs + [{"role": "assistant", "content": res.get("text") or ""},
                           {"role": "user", "content": _retry_message(prob)}]
    out["tokens_reasoning"] = tokens
    problems = _problems(prob)
    if _is_fatal(prob):  # still wrong after one retry: deterministic summary, no model text shown
        text, cites = fallback_answer(facts)
        out.update(status="fallback", allowed="inconnu", plan=[], answer=text,
                   in_force_today=_in_force_block(inf, zone, [facts["rows"][c] for c in cites
                                                              if c in facts["sides"]["today"]]),
                   citations=[_citation(facts["rows"][c], facts["periods"][c]) for c in cites],
                   verification={"citations_ok": not prob["cites"], "numbers_ok": not prob["numbers"],
                                 "articles_ok": not prob["articles"], "retries": retries, "path": "fallback",
                                 "problems": problems, "first_attempt_problems": first_problems})
        return out
    # still imperfect after the retry but no invented fact: code repairs what it can, and says so in `problems`
    text = clean["answer"]
    if ungrounded(text, [facts["rows"][c] for c in clean["cites"]]):  # unsupported ban / dérogation sentences go
        sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
        cited_rows = [facts["rows"][c] for c in clean["cites"]]
        kept_s = [x for x in sentences if not ungrounded(x, cited_rows)]
        text = " ".join(kept_s).strip()
        problems.append(f"{len(sentences) - len(kept_s)} phrase(s) retirée(s) : dérogation ou interdiction sans règle "
                        f"citée")
    if anticipatory_drawdown(text):  # the answer text itself pushes to draw more, earlier: those sentences go
        sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
        kept_s = [x for x in sentences if not anticipatory_drawdown(x)]
        text = " ".join(kept_s).strip()
        problems.append(f"{len(sentences) - len(kept_s)} phrase(s) retirée(s) de la réponse : prélever plus ou en "
                        f"avance n'est jamais conseillé")
    if text != clean["answer"] and check_structure(text, facts):  # a removed sentence carried a required part
        prob["structure"] = prob["structure"] or ["structure perdue après retrait"]
    if prob["structure"]:  # the level in force today (and on the published asked day) is always stated
        text = _structure_prefix(facts) + "\n" + text
        problems.append("niveaux en vigueur ajoutés par le code")
    if prob["conflicts"]:
        text = text + "\n" + _conflict_note(facts)
        problems.append("conflit non tranché par le modèle : note du code ajoutée")
    text, fc_note = _ensure_forecast(text, facts)
    text = _ensure_vision(text, facts, clean["cites"])
    if fc_note:
        problems.append(fc_note)
    plan = clean["plan"] if facts["restriction_coming"] else []
    if clean["plan"] and not plan:
        problems.append("plan retiré : pas de restriction en vigueur ni annoncée")
    kept = [s for s in plan if not anticipatory_drawdown(f"{s['action']} {s['why']}")]
    if len(kept) < len(plan):
        problems.append(f"{len(plan) - len(kept)} étape(s) retirée(s) : prélever plus ou en avance n'est jamais conseillé")
    plan = kept
    kept = [s for s in plan if not ungrounded(f"{s['action']} {s['why']}",
                                              [facts["rows"][c] for c in s["cites"] if c in facts["rows"]])]
    if len(kept) < len(plan):
        problems.append(f"{len(plan) - len(kept)} étape(s) retirée(s) : dérogation ou interdiction sans règle citée")
    plan = kept
    unc = C.uncertainty_note()
    for s in plan:
        if "forecast" in s["cites"]:
            s["uncertainty"] = unc
    cited = list(dict.fromkeys(clean["cites"] + [c for s in plan for c in s["cites"] if c != "forecast"]))
    out.update(status="answered", allowed=clean["verdict"], answer=text, plan=plan, plan_note=clean["plan_note"],
               conflicts_resolution=clean["conflicts"],
               in_force_today=_in_force_block(inf, zone, [facts["rows"][c] for c in
                                                          ([c for c in cited if c in facts["sides"]["today"]]
                                                           or facts["sides"]["today"])]),
               citations=[_citation(facts["rows"][c], facts["periods"][c]) for c in cited],
               verification={"citations_ok": not prob["cites"], "numbers_ok": True, "articles_ok": True,
                             "structure_ok": not prob["structure"], "conflicts_ok": not prob["conflicts"],
                             "plan_rule_ok": not prob["drawdown"], "grounding_ok": not prob["grounding"],
                             "uncertainty_ok": True, "retries": retries,
                             "path": "model", "problems": problems, "first_attempt_problems": first_problems})
    return out


def _site_unknown_answer(profile):
    sites = " ; ".join(_site_label(p) for p in profile["parcels"])
    return (f"Je n'ai pas pu identifier le site concerné, donc je ne peux pas vous répondre sans risquer de me tromper. "
            f"Vos sites : {sites}. Reposez la question en nommant le site ou la ressource (forage ou rivière).")


def advise(question, profile_id=None, day=None, conversation_id=None, model="nebius", chat=None, rules=None,
           store=None):
    """One message of a conversation. Returns the /ask response (see docs/advisor.md)."""
    t0 = time.perf_counter()
    question = (question or "").strip()
    if not question:
        raise ValueError("empty question")
    today = day or C.DEMO_TODAY
    if isinstance(today, str):
        today = date.fromisoformat(today)
    if today.year != 2022:
        raise ValueError(f"day={today} is outside 2022: the demo replays 2022 only")
    chat = chat or llm.chat
    store = store or CV.Store()
    cid = conversation_id or CV.new_id()
    profile, _ = C.get_parcel(profile_id, None)
    if llm.missing(model):
        raise ModelUnavailable(f"model {model!r} is not configured: set {', '.join(llm.missing(model))} in .env")

    state = store.load(cid)
    if state.get("profile_id") != profile["profile_id"]:  # another profile: start afresh
        state = {**state, "profile_id": profile["profile_id"], "turns": [], "pending": None}
    pending = state.get("pending")
    history = state.get("turns", [])
    out = _base(question, today, profile, cid)

    step_a = understand(question, profile, today, history=history, pending=pending, model=model, chat=chat)
    u = step_a["understanding"]
    out["understanding"] = u
    out["model"] = step_a["model"]
    out["tokens"]["understanding"] = step_a["tokens"]
    out["tokens"]["total"] = step_a["tokens"]["total"]
    full_q = question if not pending else (f"{pending['question']} (précision demandée : "
                                           f"{pending['clarification_question']} — réponse : {question})")
    CV.add_turn(state, "user", question, today.isoformat())

    def finish(**kw):
        out.update(kw)
        CV.add_turn(state, "assistant", out["answer"], today.isoformat())
        store.save(cid, state)
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000)
        return out

    if u["intent"] == "hors_sujet":  # fixed reply, no reasoning call
        state["pending"] = None
        return finish(status="out_of_scope", allowed="inconnu", answer=OUT_OF_SCOPE_ANSWER, verification=_det())
    if u["needs_clarification"]:
        state["pending"] = {"question": question, "clarification_question": u["clarification_question"],
                            "day": today.isoformat()}
        return finish(status="clarification", clarification_question=u["clarification_question"],
                      answer=u["clarification_question"], verification=_det("clarification"))
    state["pending"] = None
    if not u["site_id"]:  # the follow-up did not identify the site either: say so, never guess (no reasoning call)
        return finish(status="site_not_identified", allowed="inconnu", answer=_site_unknown_answer(profile),
                      verification=_det())
    res = answer_from_understanding(full_q, profile, u, today, model=model, chat=chat, rules=rules)
    out.update({k: v for k, v in res.items() if k not in ("tokens_reasoning",)})
    out["question"] = question
    out["model"] = res.get("model") or out["model"]
    out["tokens"]["reasoning"] = res.get("tokens_reasoning") or {}
    out["tokens"]["total"] = step_a["tokens"]["total"] + (res.get("tokens_reasoning") or {}).get("total", 0)
    return finish()
