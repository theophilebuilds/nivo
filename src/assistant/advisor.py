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

import json
import re
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path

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
INTENTS = ("can_i", "plan", "what_changes", "other")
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
    pt, ct = res.get("prompt_tokens") or 0, res.get("completion_tokens") or 0
    return res, {"prompt": pt, "completion": ct, "total": pt + ct,
                 "latency_ms": round((res.get("latency_s") or 0) * 1000)}


def _add_tokens(acc, t):
    for k in ("prompt", "completion", "total", "latency_ms"):
        acc[k] = acc.get(k, 0) + t.get(k, 0)
    acc["calls"] = acc.get("calls", 0) + 1
    return acc


def _day_label(d):
    return f"{d.isoformat()} ({WEEKDAYS[d.weekday()]})"


def _fr(d):
    return d.strftime("%d/%m/%Y") if isinstance(d, date) else ("/".join(reversed(d.split("-"))) if d else "?")


# =====================================================================================================================
# (a) understanding
# =====================================================================================================================

UNDERSTAND_SYSTEM = """Tu es l'analyste de Nivo, un assistant pour les entreprises qui dépendent de l'eau (exploitations irrigantes, golfs, sites industriels) dans la Vienne (86). Tu lis le message d'un professionnel et tu décris sa situation pour qu'un programme aille chercher les règles des arrêtés sécheresse. Tu ne réponds PAS à la question.

Champs à remplir :
- site_id : l'identifiant du site concerné parmi ceux du profil (indices : la ressource nommée — forage, puits, nappe = SOU ; rivière, nom de la rivière, prise d'eau = SUP — la culture, l'activité). null si le profil a plusieurs sites et que rien ne permet de choisir.
- water_use : l'usage, avec les catégories des arrêtés :
  irrigation_agricole (irriguer des cultures : enrouleur, pivot, rampe, aspersion) ; micro_irrigation (goutte-à-goutte, micro-aspersion) ; abreuvement (faire boire les animaux) ; prelevement_agricole_autre (autre prélèvement de la ferme : remplir le pulvérisateur…) ; arrosage_jardins_espaces_verts (pelouses, massifs, potager, espaces verts, y compris autour d'un site) ; golfs_terrains_sport (greens, fairways, départs, terrains de sport) ; lavage_vehicules (laver véhicules, camions, tracteurs, engins) ; remplissage_piscines ; nettoyage_voiries_facades (nettoyer à grande eau façades, toitures, cours, sols et bâtiments) ; fontaines ; industrie (process industriel, refroidissement, nettoyage des lignes et cuves de production) ; eau_potable (production d'eau potable) ; autre (tout le reste : remplir un plan d'eau, un étang ou une réserve, brumiser, creuser un forage, céder du volume, travaux en rivière…).
- user_type : exploitation_agricole (activité de la ferme), entreprise (golf, industrie, commerce, gîte ouvert à des clients), particulier (usage privé du foyer), collectivite. null si on ne peut pas le dire.
- resource : "SUP" (rivière), "SOU" (forage, puits, nappe) ou null si le message ne le dit pas.
- other_source : "reseau_public" (eau du robinet, réseau d'eau potable), "eau_de_pluie" (cuve d'eau de pluie), "eaux_usees_traitees" (eaux usées traitées, station d'épuration) si l'eau ne vient pas d'un prélèvement en rivière ou en nappe ; sinon null.
- day : le jour visé, au format AAAA-MM-JJ, en résolvant « aujourd'hui », « demain », « mardi », « la semaine prochaine » (= le lundi suivant) à partir de la date du jour donnée. Si rien n'est dit : la date du jour.
- intent : "can_i" (ai-je le droit, puis-je), "plan" (comment m'organiser, que prévoir), "what_changes" (qu'est-ce qui change, va changer), "other".
- confidence : entre 0 et 1.
- needs_clarification / clarification_question : pose UNE question courte en français (vouvoiement) seulement si la réponse en dépend et que ni le message, ni le profil, ni la conversation ne permettent de trancher :
  * le site ou la ressource, quand le profil a plusieurs sites alimentés différemment (« Avec le forage ou en pompant dans la rivière ? ») ;
  * l'usage, quand il hésite entre deux catégories aux règles différentes (« La piscine est-elle privée ou ouverte au public ? », « Nettoyage des installations de production ou des extérieurs ? ») ;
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
    ctx = {"date_du_jour": _day_label(today), "profil": _profile_for_prompt(profile)}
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
         "article": r.source.article, "page": r.source.page,
         "portee": ("générale (tous prélèvements)" if r.water_use.value == "tous_prelevements" else "propre à l'usage"),
         "usage": r.water_use.value, "usage_texte": r.use_text, "niveaux": [l.value for l in r.levels],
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
        return {"niveau": inf["level"], "arrete": None, "note": "aucun arrêté de restriction en vigueur (VigiEau 2022)"}
    return {"niveau": inf["level"], "arrete": o["numero"], "depuis": o["date_debut"], "jusqu_au": o.get("date_fin"),
            "pdf": o.get("pdf"), "source": "VigiEau 2022"}


def _season_bounds():
    sp = T.period_bounds(AL.SEASON_TEXT["ddt86"]["spring"], 2022)
    su = T.period_bounds(AL.SEASON_TEXT["ddt86"]["summer"], 2022)
    return {"printemps": f"du {sp[0].isoformat()} au {sp[1].isoformat()}",
            "ete": f"du {su[0].isoformat()} au {su[1].isoformat()}"}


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
                     "niveau_le_plus_probable": h["level"], "probabilite_de_ce_niveau": _pct(h.get("probability")),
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
        "prevision": ({"disponible": True, "emise_le": fc["issued_on"], "mesures_du": fc.get("data_date"),
                       "horizons": fc_h, "incertitude": C.uncertainty_note(),
                       "nature": "prévision de notre modèle, pas une décision du préfet"}
                      if fc.get("available") else
                      {"disponible": False, "note": fc.get("uncertainty")}),
        "saisons_2022_arretes_cadre": _season_bounds(),
        "regles": {rid: _row_fact(r, ps) for rid, (r, ps) in used.items()},
    }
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
            "candidates": cands}


# =====================================================================================================================
# (c) reasoning
# =====================================================================================================================

REASON_SYSTEM = """Tu es le conseiller Nivo pour une entreprise qui dépend de l'eau (Vienne, 86). Tu reçois la question, la situation comprise et des FAITS calculés par notre code : zone d'alerte, niveau en vigueur et arrêté, prévision à 7/14/21 jours avec son incertitude, et les lignes de règles des arrêtés (chacune avec un rule_id). Ton travail : raisonner sur ces faits pour donner un verdict et un plan d'action.

Règles strictes :
1. Utilise UNIQUEMENT les faits. N'écris aucun chiffre, pourcentage, horaire, date ou probabilité absent des faits ; ne calcule rien (pas de date, pas de pourcentage, pas de volume nouveaux) : recopie les valeurs telles qu'elles sont écrites. Pour situer le jour demandé par rapport à la prévision, lis le champ par_rapport_au_jour_demande de chaque horizon (la prévision donne la probabilité d'atteindre un niveau d'ici la date de l'horizon) ; ne compare pas les dates toi-même.
2. Chaque affirmation sur la réglementation s'appuie sur une ligne fournie : mets son rule_id dans "cites" ; dans le texte, écris « art. <article> de l'arrêté <arrete> ». N'écris pas les rule_id dans le texte.
3. Résous explicitement les conflits entre lignes : règle propre à l'usage contre règle générale (portée « tous prélèvements ») — la plus stricte qui vise le cas s'applique ; printemps contre été — seule la saison indiquée pour le jour compte ; arrêté de restriction contre arrêté-cadre — l'arrêté de restriction prime s'il a une ligne pour cet usage. Si une ligne est lu_par_vision, dis que l'arrêté a été lu sur un scan par un modèle de vision.
4. Dis clairement ce que tu ne peux pas trancher (usage absent des tableaux, exception à vérifier, saison « période à vérifier », eau qui ne vient pas d'un prélèvement en rivière ou nappe).
5. verdict_today : pour le jour demandé, selon le niveau en vigueur ce jour-là (en_vigueur_jour_demande s'il a un niveau, sinon en_vigueur_aujourdhui) : "oui", "non", "sous_conditions" (autorisé avec limites : créneaux, réduction de volume, jours, exceptions) ou "inconnu".
6. answer : français simple, style WhatsApp, 900 caractères maximum, en deux parties : « En vigueur aujourd'hui : … » puis « Prévision : … » (prévision de notre modèle, pas une décision du préfet, toujours avec son incertitude).
7. plan : 2 à 4 étapes concrètes et priorisées pour les 1 à 3 prochaines semaines, adaptées au métier et au site (culture, activité), seulement si intent vaut can_i ou plan ET qu'une restriction est en vigueur ou annoncée par la prévision ; sinon []. Chaque étape : {"when": "aujourd'hui" / "avant le <date des faits>" / "d'ici 7 jours"…, "action": ..., "why": ..., "cites": [rule_id ou "forecast"]}.

Réponds uniquement avec un objet JSON, sans texte autour :
{"verdict_today": "oui"|"non"|"sous_conditions"|"inconnu", "answer": "...", "plan": [...], "cites": ["rule_id", ...]}"""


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
    for m in re.finditer(r"(" + _NUM + r")\s*%?\s*(?:a|-|et)\s*(" + _NUM + r")\s*%", t):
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
        allowed |= _article_keys(r.source.article)
    return [f"{k[0]} {k[1]}" for k in sorted(A.article_keys(text or "")) if not A._key_ok(k, allowed)]


def verify(parsed, facts, understanding, question):
    """Returns (clean output, problems dict). Invalid cites are dropped (plan steps left without any cite too)."""
    rows = facts["rows"]
    out = {"verdict": "inconnu", "answer": "", "plan": [], "cites": []}
    prob = {"parse": [], "cites": [], "numbers": [], "articles": [], "other": []}
    if not isinstance(parsed, dict):
        prob["parse"].append("réponse du modèle non JSON")
        return out, prob
    v = str(parsed.get("verdict_today") or "").strip().lower().replace(" ", "_")
    if v not in VERDICTS:
        prob["other"].append(f"verdict hors énumération : {parsed.get('verdict_today')!r}")
        v = "inconnu"
    out["verdict"] = v
    text = str(parsed.get("answer") or "").strip()
    if not text:
        prob["parse"].append("réponse vide")
    out["answer"] = text
    cites = parsed.get("cites") if isinstance(parsed.get("cites"), list) else []
    out["cites"] = list(dict.fromkeys(c for c in cites if isinstance(c, str) and c in rows))
    prob["cites"] = [f"rule_id cité absent des règles fournies : {c!r}" for c in cites
                     if not (isinstance(c, str) and (c in rows or c == "forecast"))]
    # rule ids written in the text
    for rid in re.findall(r"\b\d{4,6}-p\d+-\d+\b", text):
        if rid not in rows:
            prob["cites"].append(f"rule_id dans le texte absent des règles fournies : {rid!r}")
    plan = parsed.get("plan") if isinstance(parsed.get("plan"), list) else []
    for step in plan[:4]:
        if not isinstance(step, dict):
            continue
        sc = [c for c in step.get("cites") if isinstance(c, str)] if isinstance(step.get("cites"), list) else []
        good = [c for c in sc if c in rows or c == "forecast"]
        bad = [c for c in sc if c not in good]
        if bad:
            prob["cites"].append(f"étape du plan : rule_id absents des règles fournies {bad}")
        if not good:
            prob["cites"].append(f"étape du plan sans citation valide retirée : {step.get('action')!r}")
            continue
        out["plan"].append({"when": str(step.get("when") or ""), "action": str(step.get("action") or ""),
                            "why": str(step.get("why") or ""), "cites": good})
    if rows and not out["cites"]:
        prob["parse"].append("aucun rule_id valide cité")
    allowed = allowed_numbers(facts, [question, understanding.get("day") or ""])
    texts = [text] + [f"{s['when']} {s['action']} {s['why']}" for s in out["plan"]]
    prob["numbers"] = [f"chiffre absent des faits : {b}" for b in check_numbers(texts, facts, allowed)]
    prob["articles"] = [f"{a} ne figure dans aucune des règles fournies" for a in check_articles(" ".join(texts), facts)]
    return out, prob


def _needs_retry(prob):
    return bool(prob["parse"] or prob["numbers"] or prob["articles"])


def _retry_message(prob):
    errs = prob["parse"] + prob["numbers"] + prob["articles"] + prob["cites"]
    return ("Ta réponse a été rejetée par la vérification automatique : " + " ; ".join(errs) + ". Corrige-la : "
            "n'écris que des chiffres, dates, horaires et pourcentages présents dans les faits, ne cite que des rule_id "
            "et des articles des règles fournies. Renvoie l'objet JSON complet.")


# =====================================================================================================================
# deterministic pieces
# =====================================================================================================================

def _in_force_block(inf, zone, rows):
    articles = sorted({r.source.article for r in rows})
    b = A._in_force_block(inf, zone, articles)
    if b.get("order"):
        b["order"]["article"] = (", ".join(f"art. {a}" for a in articles) if articles else
                                 "article non cité (voir le PDF de l'arrêté)")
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
        refs = "; ".join(f"art. {r.source.article} de l'arrêté {r.source.doc_numero}" for r in top)
        lines.append(f"Pour {A.USE_LABEL.get(use, use)} : {s['summary']} — « {s['measure_text']} » ({refs}).")
    elif facts["inf"]["level"] != "aucune":
        lines.append(f"Aucune règle trouvée pour {A.USE_LABEL.get(use, use)} à ce niveau.")
    if facts.get("inf_asked") and facts["asked_day"] != today:
        lines.append(f"Le {_fr(facts['asked_day'])} : {_order_sentence(facts['inf_asked'])}.")
    lines.append(C.forecast_text(facts["fc"]))
    return "\n".join(lines), cites


def _ensure_forecast(text, facts):
    """The forecast part is always there and always carries its uncertainty."""
    fc = facts["fc"]
    low = _norm(text)
    if "prevision" not in low:
        return text + "\n" + C.forecast_text(fc), "partie prévision absente : texte déterministe ajouté"
    if fc.get("available") and not any(w in low for w in ("incertain", "trop sur", "intervalle a 90")):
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

def _base(question, today, profile, cid):
    return {"sample": False, "conversation_id": cid, "question": question, "day": today.isoformat(),
            "profile": {"profile_id": profile["profile_id"], "name": profile["name"], "fictitious": True},
            "understanding": None, "clarification_question": None, "plan": [], "verification": None,
            "status": None, "allowed": "inconnu", "answer": "", "in_force_today": None, "in_force_asked_day": None,
            "forecast": None, "citations": [], "model": None, "tokens": {"understanding": {}, "reasoning": {},
                                                                        "total": 0}, "notes": []}


def answer_from_understanding(question, profile, u, today, model="nebius", chat=None, rules=None):
    """Steps (b) + (c) + verification for an understanding that needs no clarification. Returns the response pieces
    (without conversation fields). Deterministic paths make no model call."""
    chat = chat or llm.chat
    site = next(p for p in profile["parcels"] if p["parcel_id"] == u["site_id"])
    out = {"site": {k: site.get(k) for k in ("parcel_id", "name", "crop", "activity", "water_source", "lon", "lat")},
           "tokens_reasoning": {}, "model": None}
    if not u.get("water_use"):
        out.update(status="use_not_understood", allowed="inconnu", plan=[], citations=[],
                   answer="Je n'ai pas compris pour quel usage de l'eau vous posez la question : je ne peux pas "
                          "chercher la règle. Reformulez avec l'usage (irrigation, lavage, arrosage, process…).",
                   verification={"citations_ok": True, "numbers_ok": True, "retries": 0, "path": "deterministic"})
        return out
    facts = gather_facts(profile, site, u, today, rules=rules)
    if facts["no_zone"]:
        out.update(status="no_zone", allowed="inconnu", plan=[], citations=[],
                   answer="Je ne trouve pas la zone d'alerte de ce site : je ne peux pas répondre.",
                   verification={"citations_ok": True, "numbers_ok": True, "retries": 0, "path": "deterministic"})
        return out
    inf, zone = facts["inf"], facts["zone"]
    all_rows = list(facts["rows"].values())
    out.update({"zone": {"code": zone["code"], "type": zone["type"], "name": zone["name"],
                         "type_label": C.TYPE_LABEL.get(zone["type"])},
                "forecast": _forecast_block(facts),
                "in_force_asked_day": ({**_in_force_block(facts["inf_asked"], zone, []),
                                        "day": facts["asked_day"].isoformat()} if facts["inf_asked"] else None),
                "facts_rule_ids": facts["sides"]})
    fc_text = C.forecast_text(facts["fc"])
    det = {"citations_ok": True, "numbers_ok": True, "retries": 0, "path": "deterministic", "problems": []}

    # deterministic: no order in force and nothing coming
    if not all_rows and not facts["restriction_coming"]:
        out.update(status="no_order_in_force", allowed="oui", plan=[], verification=det,
                   in_force_today=_in_force_block(inf, zone, []), citations=[],
                   answer=(f"En vigueur aujourd'hui ({_fr(today)}) : aucun arrêté de restriction sécheresse n'est en "
                           f"vigueur pour {_where(facts)} selon VigiEau (données 2022) ; vos autorisations de "
                           f"prélèvement habituelles s'appliquent.\n{fc_text}"))
        return out
    # deterministic: no rule row at all for the use (never guessed)
    if not all_rows:
        txt = (f"Je n'ai trouvé aucune règle pour cet usage ({A.USE_LABEL.get(u['water_use'], u['water_use'])}) dans "
               f"les arrêtés que nous avons pu lire, ni pour le niveau en vigueur ni pour les niveaux prévus : je ne "
               f"peux pas dire si c'est autorisé. En vigueur aujourd'hui ({_fr(today)}) pour {_where(facts)} : "
               f"{_order_sentence(inf)}. Vérifiez l'arrêté ou demandez à la DDT de la Vienne.\n{fc_text}")
        oc = _order_citation(inf)
        out.update(status="no_matching_rule", allowed="inconnu", plan=[], verification=det, answer=txt,
                   in_force_today=_in_force_block(inf, zone, []), citations=[oc] if oc else [])
        return out

    miss = llm.missing(model)
    if miss:
        raise ModelUnavailable(f"model {model!r} is not configured: set {', '.join(miss)} in .env")
    msgs = reason_messages(question, u, facts)
    tokens, retries, clean, prob = {}, 0, None, None
    for attempt in range(2):
        res, tok = _call(chat, model, msgs, REASON_MAX_TOKENS)
        _add_tokens(tokens, tok)
        out["model"] = res.get("model")
        clean, prob = verify(A.parse_model_json(res.get("text")), facts, u, question)
        if not _needs_retry(prob):
            break
        if attempt == 0:
            retries = 1
            msgs = msgs + [{"role": "assistant", "content": res.get("text") or ""},
                           {"role": "user", "content": _retry_message(prob)}]
    out["tokens_reasoning"] = tokens
    problems = [p for k in ("parse", "cites", "numbers", "articles", "other") for p in prob[k]]
    if _needs_retry(prob):  # still wrong after one retry: deterministic summary, no model text shown
        text, cites = fallback_answer(facts)
        out.update(status="fallback", allowed="inconnu", plan=[], answer=text,
                   in_force_today=_in_force_block(inf, zone, [facts["rows"][c] for c in cites]),
                   citations=[_citation(facts["rows"][c], facts["periods"][c]) for c in cites],
                   verification={"citations_ok": not prob["cites"], "numbers_ok": not prob["numbers"],
                                 "articles_ok": not prob["articles"], "retries": retries, "path": "fallback",
                                 "problems": problems})
        return out
    text = clean["answer"]
    text, fc_note = _ensure_forecast(text, facts)
    text = _ensure_vision(text, facts, clean["cites"])
    if fc_note:
        problems.append(fc_note)
    plan = clean["plan"] if (u.get("intent") in ("can_i", "plan") and facts["restriction_coming"]) else []
    if clean["plan"] and not plan:
        problems.append("plan retiré : pas de restriction en vigueur ni annoncée, ou question sans demande d'action")
    unc = C.uncertainty_note()
    for s in plan:
        if "forecast" in s["cites"]:
            s["uncertainty"] = unc
    cited = list(dict.fromkeys(clean["cites"] + [c for s in plan for c in s["cites"] if c != "forecast"]))
    out.update(status="answered", allowed=clean["verdict"], answer=text, plan=plan,
               in_force_today=_in_force_block(inf, zone, [facts["rows"][c] for c in cited]),
               citations=[_citation(facts["rows"][c], facts["periods"][c]) for c in cited],
               verification={"citations_ok": not prob["cites"], "numbers_ok": True, "articles_ok": True,
                             "uncertainty_ok": True, "retries": retries, "path": "model", "problems": problems})
    return out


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
    full_q = question if not pending else (f"{pending['question']} (précision demandée : "
                                           f"{pending['clarification_question']} — réponse : {question})")
    CV.add_turn(state, "user", question, today.isoformat())

    if u["needs_clarification"]:
        state["pending"] = {"question": question, "clarification_question": u["clarification_question"],
                            "day": today.isoformat()}
        CV.add_turn(state, "assistant", u["clarification_question"], today.isoformat())
        store.save(cid, state)
        out.update(status="clarification", clarification_question=u["clarification_question"],
                   answer=u["clarification_question"],
                   verification={"citations_ok": True, "numbers_ok": True, "retries": 0, "path": "clarification"})
        out["tokens"]["total"] = step_a["tokens"]["total"]
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000)
        return out

    state["pending"] = None
    if not u["site_id"]:  # follow-up answered but the site is still unknown: first site, said so
        u["site_id"] = profile["parcels"][0]["parcel_id"]
        out["notes"].append(f"Site non précisé : réponse pour {profile['parcels'][0]['name']}.")
    res = answer_from_understanding(full_q, profile, u, today, model=model, chat=chat, rules=rules)
    out.update({k: v for k, v in res.items() if k not in ("tokens_reasoning",)})
    out["question"] = question
    out["model"] = res.get("model") or out["model"]
    out["tokens"]["reasoning"] = res.get("tokens_reasoning") or {}
    out["tokens"]["total"] = step_a["tokens"]["total"] + (res.get("tokens_reasoning") or {}).get("total", 0)
    CV.add_turn(state, "assistant", out["answer"], today.isoformat())
    store.save(cid, state)
    out["latency_ms"] = round((time.perf_counter() - t0) * 1000)
    return out
