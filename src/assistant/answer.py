"""Answer stage: "can I do X on parcel Y on day Z?".

Code does everything that decides: parcel -> zone -> level in force on the day -> matching rows of the rules table
(data/rules/rules_86.json, built once by src/assistant/extract.py) + our forecast for the zone, kept apart.
The model only writes a short French answer from those rows and cites their article; it never reads a PDF and never
computes a number. No level in force, no rules table or no matching row -> deterministic answer, no model call.
"""

import json
import os
import re
import time
import unicodedata
from datetime import date
from pathlib import Path

from src import llm
from src.assistant import context as C
from src.assistant.schema import RulesTable, WaterUse
from src.forecast import thresholds as T

ROOT = Path(__file__).resolve().parents[2]
from src.collecte.common import DATA  # noqa: E402
RULES_FILE = DATA / "rules" / "rules_86.json"
MAX_ROWS = 15
MAX_TOKENS = 700
ALLOWED = ("oui", "non", "sous_conditions", "inconnu")
USER_TYPE = "exploitation_agricole"  # the demo profiles are farms
MODELS = ("nebius", "baseline")


class ModelUnavailable(RuntimeError):
    """The requested model is not configured (missing .env entries) or over its budget."""


# ---------- rules table ----------

_RULES_CACHE = {}


def rules_path():
    return Path(os.getenv("NIVO_RULES_FILE") or RULES_FILE)


def load_rules(path=None):
    """Rows of the rules table (validated against the shared schema), cached by file mtime. None if the file is missing."""
    p = Path(path) if path else rules_path()
    if not p.exists():
        return None
    key = (str(p), p.stat().st_mtime)
    if key not in _RULES_CACHE:
        _RULES_CACHE.clear()
        try:
            _RULES_CACHE[key] = RulesTable.model_validate_json(p.read_text()).rows
        except ValueError as e:  # pydantic ValidationError / bad JSON: a broken table is a server error, not a bad request
            raise RuntimeError(f"rules table {p} does not follow src/assistant/schema.py: {e}") from e
    return _RULES_CACHE[key]


# ---------- water use of the question (deterministic keywords) ----------

def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[\s\-_’']+", " ", s)


# Order matters: the first match wins (specific before generic).
USE_KEYWORDS = [
    (WaterUse.micro_irrigation, ["goutte a goutte", "micro irrigation", "micro aspersion", "microaspersion",
                                 "goutte goutte", "irrigation localisee"]),
    (WaterUse.abreuvement, ["abreuv", "betail", "betes", "vaches", "troupeau", "animaux", "brebis", "moutons",
                            "chevaux", "volailles"]),
    (WaterUse.remplissage_piscines, ["piscine"]),
    (WaterUse.lavage_vehicules, ["laver ma voiture", "laver la voiture", "lavage de voiture", "laver mes vehicules",
                                 "laver les vehicules", "lavage des vehicules", "lavage de vehicule",
                                 "laver mon vehicule", "laver le vehicule"]),
    (WaterUse.prelevement_agricole_autre, ["laver le materiel", "laver mon materiel", "lavage du materiel",
                                           "laver le pulverisateur", "laver mon pulverisateur", "laver le tracteur",
                                           "laver mon tracteur", "laver les engins", "lavage des engins",
                                           "nettoyer le materiel", "nettoyer mon materiel", "nettoyage du materiel"]),
    (WaterUse.arrosage_jardins_espaces_verts, ["jardin", "potager", "pelouse", "espaces verts", "massifs"]),
    (WaterUse.golfs_terrains_sport, ["golf", "terrain de sport", "stade", "green", "fairway", "parcours"]),
    (WaterUse.industrie, ["industri", "usine", "process", "refroidissement", "procede", "fabrication", "laiterie"]),
    (WaterUse.fontaines, ["fontaine"]),
    (WaterUse.nettoyage_voiries_facades, ["voirie", "facade", "terrasse"]),
    (WaterUse.irrigation_agricole, ["irrig", "arroser", "arrosage", "aspersion", "enrouleur", "pivot", "rampe"]),
]

USE_LABEL = {
    "irrigation_agricole": "irrigation agricole", "micro_irrigation": "irrigation au goutte-à-goutte",
    "abreuvement": "abreuvement des animaux", "prelevement_agricole_autre": "autre prélèvement agricole",
    "arrosage_jardins_espaces_verts": "arrosage des jardins et espaces verts",
    "golfs_terrains_sport": "arrosage des golfs et terrains de sport", "lavage_vehicules": "lavage des véhicules",
    "remplissage_piscines": "remplissage des piscines", "nettoyage_voiries_facades": "nettoyage des voiries et façades",
    "fontaines": "fontaines", "industrie": "usage industriel", "eau_potable": "eau potable",
    "tous_prelevements": "tous les prélèvements", "autre": "autre usage",
}

# Rows that also answer a question about a given use (the general rule and its exceptions).
RELATED_USES = {
    "irrigation_agricole": {"irrigation_agricole", "micro_irrigation", "tous_prelevements"},
    "micro_irrigation": {"micro_irrigation", "irrigation_agricole", "tous_prelevements"},
}


def detect_use(question):
    """(water use value, matched keyword) or (None, None) when the use is not recognised."""
    q = _norm(question)
    for use, kws in USE_KEYWORDS:
        for kw in kws:
            if kw in q:
                return use.value, kw
    return None, None


# ---------- rule selection ----------

def period_status(row, day):
    """'dates' / 'period_text' when the row's period covers the day, 'unresolved' when it cannot be told (row kept,
    period_text passed to the model), 'none' when the row has no period, None when the period excludes the day."""
    if row.start_date or row.end_date:
        if row.start_date and day < row.start_date:
            return None
        if row.end_date and day > row.end_date:
            return None
        return "dates"
    if row.period_text:
        try:
            a, b = T.period_bounds(row.period_text, day.year)
        except ValueError:
            return "unresolved"
        return "period_text" if a <= day <= b else None
    return "none"


def zone_matches(row, zone_code, gov_docs):
    """The row concerns the zone: a restriction-order row must come from the order in force; a framework-order row
    names the zone, or applies to all its zones and the zone is governed by that framework order."""
    doc_id = row.source.doc_id
    if row.source.doc_type == "arrete_restriction" and doc_id not in gov_docs:
        return False
    if zone_code in row.zone_codes:
        return True
    return bool(row.applies_to_all_zones and doc_id in gov_docs)


# In the four DDT 86 framework orders, Annexe 4 lists measures for water taken from the public drinking-water network
# (AEP), not from rivers or groundwater (Annexe 3); its title says so ("prélèvements dans le réseau d'alimentation en
# eau potable"). The demo parcels all draw from the environment (riviere / nappe), so those rows never apply to them.
NETWORK_SUPPLY_DOCS = {"29769", "29791", "30005", "29799", "29800"}


def is_network_supply(row):
    return row.source.doc_id in NETWORK_SUPPLY_DOCS and row.source.article.strip().lower().startswith("annexe 4")


def select_rows(rows, zone_code, level, day, use, gov_docs, user_type=USER_TYPE, limit=MAX_ROWS, resource_type=None):
    """Matching rows as [(row, period_status)], most specific first, at most `limit`. use=None -> every use.
    resource_type 'SUP' / 'SOU' (the parcel's zone type): a row restricted to the other resource is skipped."""
    uses = None if use is None else RELATED_USES.get(use, {use, "tous_prelevements"})
    out = []
    for r in rows:
        if not zone_matches(r, zone_code, gov_docs):
            continue
        if level not in [l.value for l in r.levels]:
            continue
        if uses is not None and r.water_use.value not in uses:
            continue
        if r.user_types and user_type not in [u.value for u in r.user_types]:
            continue
        if resource_type and r.resource_types and resource_type not in r.resource_types:
            continue
        if is_network_supply(r):  # public-network (AEP) measures: not for a parcel drawing from river or groundwater
            continue
        ps = period_status(r, day)
        if ps is None:
            continue
        out.append((r, ps))
    out.sort(key=lambda x: (zone_code not in x[0].zone_codes,                       # explicit zone first
                            x[0].source.doc_type != "arrete_restriction",            # order in force before cadre
                            use is not None and x[0].water_use.value != use))       # exact use first
    return out[:limit]


# ---------- citation check ----------

_ART_RE = re.compile(r"\b(article|art|annexe)\.?\s*(?:n\s*[°o]?\s*)?([0-9]+(?:\s*[.\-]\s*[0-9]+)*|[ivx]+)\b")


def article_keys(text):
    """Normalised article / annex references found in a text: {('article', '2'), ('annexe', '2.1'), ...}."""
    t = _norm(text).replace("1er", "1").replace("°", "")
    keys = set()
    for kind, num in _ART_RE.findall(t):
        kind = "annexe" if kind == "annexe" else "article"
        keys.add((kind, re.sub(r"\s+", "", num).replace("-", ".")))
    return keys


def _key_ok(k, allowed):
    return any(k == a or (k[0] == a[0] and a[1].startswith(k[1] + ".")) for a in allowed)


def check_citations(cited, answer_text, rows):
    """Every article the model cites (in `articles` or in the text) must be the article of a row it was given.
    Returns (status, problems): 'ok' or 'failed'."""
    allowed = set()
    for r in rows:
        allowed |= article_keys(r.source.article) or {("raw", _norm(r.source.article).strip())}
    problems = []
    if not cited:
        problems.append("aucun article cité")
    found = set()
    for c in cited or []:
        ks = article_keys(str(c))
        if not ks:
            if ("raw", _norm(str(c)).strip()) not in allowed:
                problems.append(f"citation non reconnue : {c!r}")
            continue
        found |= ks
    found |= article_keys(answer_text or "")
    for k in sorted(found):
        if not _key_ok(k, allowed):
            problems.append(f"{k[0]} {k[1]} ne figure dans aucune des règles transmises")
    return ("ok" if not problems else "failed"), problems


# ---------- prompt ----------

SYSTEM = """Tu es l'assistant Nivo pour des agriculteurs irrigants de la Vienne (86). Tu réponds à la question « puis-je faire X sur ma parcelle tel jour ? ».

Règles strictes :
- Réponds UNIQUEMENT à partir des règles fournies (lignes extraites des arrêtés). N'invente aucune règle, aucun chiffre, aucune date, aucun horaire. Si les règles ne permettent pas de trancher, dis-le et mets "inconnu".
- Donne un verdict clair pour l'usage et le jour demandés : "oui", "non" ou "sous_conditions" (autorisé avec des limites : créneaux horaires, réduction de volume, jours, exceptions).
- Reprends les créneaux horaires, réductions de volume et exceptions tels qu'ils figurent dans les règles.
- Pour chaque affirmation sur la réglementation, cite « article X de l'arrêté N° … » en reprenant exactement l'article et le numéro d'arrêté des règles fournies. Ne cite aucun autre article.
- Si une règle porte "periode_a_verifier", précise que sa période d'application (period_text) est à vérifier.
- Sépare deux parties : « En vigueur le <jour> : … » (niveau et règles) puis « Prévision : … ».
- Prévision : explique les probabilités fournies (ce sont des prévisions de notre modèle, pas une décision du préfet) et dis leur incertitude (probabilités trop sûres d'elles en 2022). Ne calcule rien de nouveau, n'ajoute aucun chiffre.
- Réponse courte (5 phrases maximum), en français simple.

Réponds uniquement avec un objet JSON, sans texte autour :
{"answer": "<réponse en français>", "allowed": "oui" | "non" | "sous_conditions" | "inconnu", "articles": ["Article X", ...]}"""


def _row_for_prompt(r, ps):
    d = {"rule_id": r.rule_id, "arrete": r.source.doc_numero, "type_arrete": r.source.doc_type,
         "article": r.source.article, "page": r.source.page, "usage": r.water_use.value, "usage_texte": r.use_text,
         "niveaux": [l.value for l in r.levels], "mesure": r.measure.value, "mesure_texte": r.measure_text,
         "extrait": r.source.source_excerpt}
    opt = {"reduction_volume_pct": r.volume_reduction_pct,
           "creneaux_autorises": [f"{s.start}-{s.end}" for s in r.time_slots_allowed] or None,
           "creneaux_interdits": [f"{s.start}-{s.end}" for s in r.time_slots_forbidden] or None,
           "jours": r.days_rule, "periode": r.period_text,
           "debut": r.start_date.isoformat() if r.start_date else None,
           "fin": r.end_date.isoformat() if r.end_date else None,
           "exceptions": r.exceptions, "zone_texte": r.zone_text}
    d.update({k: v for k, v in opt.items() if v not in (None, [], "")})
    if ps == "unresolved":
        d["periode_a_verifier"] = True
    return d


def build_messages(question, day, parcel, zone, inf, fc, selected, use, use_note):
    fc_in = {"disponible": fc.get("available"), "emise_le": fc.get("issued_on"), "mesures_du": fc.get("data_date"),
             "horizons": [{"jours": h["horizon_days"], "niveau_le_plus_probable": h.get("level"),
                           "p_au_moins_alerte": h.get("p_ge_alerte"), "p_crise": h.get("p_ge_crise")}
                          for h in fc.get("horizons", []) if h.get("available")],
             "incertitude": C.uncertainty_note() if fc.get("available") else fc.get("uncertainty")}
    order = inf["order"] or {}
    ctx = {"question": question, "jour": day.isoformat(),
           "parcelle": {"nom": parcel["name"], "culture": parcel["crop"], "ressource": parcel["water_source"]},
           "zone": {"code": zone["code"], "nom": zone["name"], "type": C.TYPE_LABEL.get(zone["type"], zone["type"])},
           "usage_detecte": use or "non reconnu", "note_usage": use_note,
           "en_vigueur": {"niveau": inf["level"], "arrete": order.get("numero"), "depuis": order.get("date_debut"),
                          "jusqu_au": order.get("date_fin"), "source": "VigiEau 2022"},
           "regles": [_row_for_prompt(r, ps) for r, ps in selected],
           "prevision": fc_in}
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)}]


def parse_model_json(text):
    """{answer, allowed, articles} from the model text (tolerates <think> blocks and code fences). None if not JSON."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        out = json.loads(t[a:b + 1])
    except json.JSONDecodeError:
        return None
    return out if isinstance(out, dict) else None


# ---------- output pieces ----------

def _day_fr(d):
    return d.strftime("%d/%m/%Y")


def _citation(r):
    return {"rule_id": r.rule_id, "title": f"Arrêté {r.source.doc_numero}", "article": r.source.article,
            "doc_numero": r.source.doc_numero, "doc_type": r.source.doc_type, "doc_id": r.source.doc_id,
            "page": r.source.page, "pdf": r.source.pdf, "excerpt": r.source.source_excerpt,
            "measure_text": r.measure_text}


def _order_sentence(inf):
    o = inf["order"]
    if not o:
        return "aucun arrêté de restriction en vigueur selon VigiEau 2022"
    fin = f" au {o['date_fin']}" if o.get("date_fin") else ""
    return (f"niveau {C.LEVEL_LABEL.get(inf['level'], inf['level'])} (arrêté {o['numero']}, du {o['date_debut']}{fin}, "
            f"source VigiEau 2022)")


def _in_force_block(inf, zone, articles):
    order = dict(inf["order"]) if inf["order"] else None
    if order is not None:
        order["article"] = ", ".join(articles) if articles else None
    return {"level": inf["level"], "zone_code": zone["code"], "zone_type": zone["type"], "order": order,
            "data_date": inf["data_date"], "source": inf["source"]}


def _forecast_block(fc):
    keep = ("level", "horizon_days", "probability", "p_ge_alerte", "p_ge_crise", "uncertainty", "data_date",
            "issued_on", "available", "horizons", "zone_code", "source")
    return {k: fc.get(k) for k in keep}


# ---------- main entry ----------

def answer(question, profile_id=None, parcel_id=None, day=None, model="nebius", chat=None, rules=None):
    """Answer one question for one demo parcel on one day. `chat` and `rules` are injectable for tests
    (defaults: src.llm.chat and the rules table at NIVO_RULES_FILE or data/rules/rules_86.json)."""
    t0 = time.perf_counter()
    if model not in MODELS:
        raise ValueError(f"model must be one of {MODELS}")
    question = (question or "").strip()
    if not question:
        raise ValueError("empty question")
    day = day or C.DEMO_TODAY
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if day.year != 2022:
        raise ValueError(f"day={day} is outside 2022: the demo replays 2022 only")
    chat = chat or llm.chat

    profile, parcel = C.get_parcel(profile_id, parcel_id)
    pz = C.parcel_zones(parcel)
    use, kw = detect_use(question)
    notes = [n for n in [pz["note"]] if n]
    use_note = None if use else (f"Usage non reconnu dans la question : toutes les règles de la zone et du niveau sont "
                                 f"prises en compte (au plus {MAX_ROWS}).")
    if use_note:
        notes.append(use_note)

    base = {"sample": False, "question": question, "day": day.isoformat(),
            "profile": {"profile_id": profile["profile_id"], "name": profile["name"], "fictitious": True},
            "parcel": {k: parcel[k] for k in ("parcel_id", "name", "crop", "water_source", "lon", "lat")},
            "water_use": use, "water_use_keyword": kw, "model_requested": model, "notes": notes,
            "model": None, "tokens": {"prompt": 0, "completion": 0, "total": 0}, "cost_usd": None,
            "citation_check": "not_applicable", "citation_problems": [], "rows_used": []}

    if not pz["zones"]:
        return {**base, "status": "no_zone", "allowed": "inconnu", "zone": None,
                "answer": "Je ne trouve pas la zone d'alerte de cette parcelle : je ne peux pas répondre.",
                "in_force_today": {"level": None, "order": None, "data_date": None}, "forecast": None,
                "citations": [], "latency_ms": round((time.perf_counter() - t0) * 1000)}

    # level in force per candidate zone; the strictest one is the headline
    per_zone = []
    for z in pz["zones"]:
        inf = C.level_in_force(z["code"], z["type"], day)
        per_zone.append((z, inf))
    zone, inf = max(per_zone, key=lambda x: C.LEVEL_RANK.get(x[1]["level"], 0))
    fc = C.forecast_for(zone["code"], day)
    fc_text = C.forecast_text(fc)
    zone_out = {"code": zone["code"], "type": zone["type"], "type_label": C.TYPE_LABEL.get(zone["type"]),
                "name": zone["name"], "candidates": pz["candidates"],
                "levels": [{"code": z["code"], "type": z["type"], "level": i["level"]} for z, i in per_zone]}
    out = {**base, "zone": zone_out, "forecast": _forecast_block(fc)}
    where = f"la zone {zone['name']} ({zone['code']}, {C.TYPE_LABEL.get(zone['type'], zone['type'])})"

    def done(d):
        d["latency_ms"] = round((time.perf_counter() - t0) * 1000)
        return d

    # 1. no order in force -> deterministic
    if inf["level"] == "aucune":
        txt = (f"En vigueur le {_day_fr(day)} : oui, aucun arrêté de restriction sécheresse n'est en vigueur ce jour-là "
               f"pour {where} selon VigiEau (données 2022) ; vos autorisations de prélèvement habituelles "
               f"s'appliquent.\n{fc_text}")
        return done({**out, "status": "no_order_in_force", "allowed": "oui", "answer": txt,
                     "in_force_today": _in_force_block(inf, zone, []), "citations": []})

    order_cit = {"rule_id": None, "title": inf["order"]["title"], "article": None, "doc_numero": inf["order"]["numero"],
                 "doc_type": "arrete_restriction", "doc_id": inf["order"]["arrete_id"], "page": None,
                 "pdf": inf["order"]["pdf"], "excerpt": None}

    # 2. rules table not built yet -> deterministic
    rows = rules if rules is not None else load_rules()
    if not rows:  # missing, or still empty while the extraction runs
        txt = (f"La table des règles n'est pas encore construite (data/rules/rules_86.json absent ou vide) : je ne "
               f"peux pas dire ce que l'arrêté permet pour cet usage. En vigueur le {_day_fr(day)} pour {where} : "
               f"{_order_sentence(inf)}.\n{fc_text}")
        return done({**out, "status": "rules_table_missing", "allowed": "inconnu", "answer": txt,
                     "in_force_today": _in_force_block(inf, zone, []), "citations": [order_cit]})

    # 3. matching rows over the candidate zones that share the headline level
    selected, seen = [], set()
    for z, i in per_zone:
        if i["level"] == "aucune":
            continue
        for r, ps in select_rows(rows, z["code"], i["level"], day, use, C.governing_docs(i["order"]),
                                 user_type=profile.get("user_type") or USER_TYPE, resource_type=z.get("type")):
            if r.rule_id not in seen:
                seen.add(r.rule_id)
                selected.append((r, ps))
    selected = selected[:MAX_ROWS]
    if not selected:
        use_txt = USE_LABEL.get(use, use) if use else "l'usage demandé"
        txt = (f"Je n'ai trouvé aucune règle pour cet usage ({use_txt}), cette zone et ce niveau dans les arrêtés que "
               f"nous avons pu lire : je ne peux pas dire si c'est autorisé. En vigueur le {_day_fr(day)} pour {where} : "
               f"{_order_sentence(inf)}. Vérifiez l'arrêté (PDF ci-dessous) ou demandez à la DDT de la Vienne.\n"
               f"{fc_text}")
        return done({**out, "status": "no_matching_rule", "allowed": "inconnu", "answer": txt,
                     "in_force_today": _in_force_block(inf, zone, []), "citations": [order_cit]})

    # 4. model writes the answer from the rows
    used_rows = [r for r, _ in selected]
    articles = sorted({r.source.article for r in used_rows})
    out.update({"in_force_today": _in_force_block(inf, zone, articles), "citations": [_citation(r) for r in used_rows],
                "rows_used": [r.rule_id for r in used_rows]})
    miss = llm.missing(model)
    if miss:
        raise ModelUnavailable(f"model {model!r} is not configured: set {', '.join(miss)} in .env")
    msgs = build_messages(question, day, parcel, zone, inf, fc, selected, use, use_note)
    try:
        kw = {"temperature": 0, "max_tokens": MAX_TOKENS}
        if model == "nebius":  # the Nebius model reasons by default and spent all max_tokens thinking: switch it off
            kw["extra_body"] = {"chat_template_kwargs": {"thinking": False}}
        res = chat(model, msgs, **kw)
    except llm.BudgetExceeded as e:
        raise ModelUnavailable(str(e)) from e
    pt, ct = res.get("prompt_tokens") or 0, res.get("completion_tokens") or 0
    out.update({"model": res.get("model"), "model_latency_ms": round((res.get("latency_s") or 0) * 1000),
                "tokens": {"prompt": pt, "completion": ct, "total": pt + ct}, "cost_usd": res.get("cost_usd")})

    parsed = parse_model_json(res.get("text"))
    if parsed is None:
        raw = re.sub(r"<think>.*?</think>", "", res.get("text") or "", flags=re.S).strip()
        return done({**out, "status": "answered", "allowed": "inconnu", "answer": raw,
                     "citation_check": "failed", "citation_problems": ["réponse du modèle non JSON"]})
    text = str(parsed.get("answer") or "").strip()
    allowed = str(parsed.get("allowed") or "").strip().lower().replace(" ", "_")
    problems = []
    if allowed not in ALLOWED:
        problems.append(f"verdict hors énumération : {parsed.get('allowed')!r} (remplacé par 'inconnu')")
        allowed = "inconnu"
    cited = parsed.get("articles") if isinstance(parsed.get("articles"), list) else []
    status, cprob = check_citations(cited, text, used_rows)
    if status == "failed":
        text += " [Attention : citation non vérifiée — " + "; ".join(cprob) + ".]"
    if "prévision" not in text.lower():  # the forecast part must be there, with its uncertainty
        text += "\n" + fc_text
        problems.append("partie prévision absente de la réponse du modèle : texte déterministe ajouté")
    return done({**out, "status": "answered", "allowed": allowed, "answer": text, "model_articles": cited,
                 "citation_check": status, "citation_problems": cprob + problems})
