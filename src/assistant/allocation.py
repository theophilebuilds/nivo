"""Water allocation view: per alert zone and water use, what is allowed TODAY and at the FORECAST date, kept apart.

Computed by code only (no model call). Reuses the answer pipeline as it is (src.assistant.answer: select_rows,
period_status, zone_matches, is_network_supply; src.assistant.context: level_in_force, governing_docs, forecast_for).
Method and limits: docs/allocation.md.

- Today: level in force per zone and type (VigiEau orders), rows of the orders governing the zone at that level.
- Forecast: most likely level of our model at today + h (data/forecast/zone_forecast_2022.csv, same as /zones), rows
  of the zone's framework order at that level on the forecast date. The season (spring / summer) is resolved on each
  date, so a forecast date after the 3rd Sunday of June picks the summer rows.
- Several rows -> the strictest measure is summarised (interdit > restreint > sensibilisation > autorise); every
  article is kept. No row -> "pas de règle trouvée" (never guessed).
- Volumes: 2022 BNPE annual withdrawals per zone / type / use (data/allocation/bnpe_volumes_86.json, built by
  src.collecte.bnpe_zones). "Affected by the forecast restriction" = that annual volume when the forecast measure
  is interdit or restreint, else 0. It is NOT a volume saved.
"""

import json
import re
import unicodedata
from datetime import date, timedelta
from functools import lru_cache

from src.assistant import answer as A
from src.assistant import context as C
from src.collecte.common import DATA
from src.forecast import thresholds as T

BNPE_FILE = DATA / "allocation" / "bnpe_volumes_86.json"
NETWORK_USE = "reseau_public_aep"
ALL_USER_TYPES = ("exploitation_agricole", "entreprise", "particulier", "collectivite")
MEASURE_RANK = {"aucune_restriction": 0, "autorise": 0, "sensibilisation": 1, "restreint": 2, "interdit": 3}

# Water use -> user type it concerns (select_rows filters on ONE user type). None = every type is tried and the
# rows are merged; the user types that matched are reported.
USE_USER_TYPE = {
    "irrigation_agricole": "exploitation_agricole",
    "micro_irrigation": "exploitation_agricole",
    "abreuvement": "exploitation_agricole",
    "prelevement_agricole_autre": "exploitation_agricole",
    "golfs_terrains_sport": "entreprise",
    "industrie": "entreprise",
    "lavage_vehicules": "entreprise",
    "arrosage_jardins_espaces_verts": "particulier",
    "remplissage_piscines": "particulier",
    "fontaines": "collectivite",
    "nettoyage_voiries_facades": "collectivite",
    "tous_prelevements": None,
    "eau_potable": None,
    "autre": None,
    NETWORK_USE: None,
}
USE_ORDER = ["irrigation_agricole", "micro_irrigation", "abreuvement", "prelevement_agricole_autre", "industrie",
             "golfs_terrains_sport", "lavage_vehicules", NETWORK_USE, "eau_potable", "arrosage_jardins_espaces_verts",
             "remplissage_piscines", "fontaines", "nettoyage_voiries_facades", "tous_prelevements", "autre"]
USE_LABEL = {**A.USE_LABEL,
             NETWORK_USE: "réseau public d'eau potable (AEP)",
             "eau_potable": "prélèvements pour l'eau potable (hors annexe 4)"}
BNPE_USES = {"irrigation_agricole", "industrie", NETWORK_USE}
BNPE_ABSENT_NOTE = {
    "golfs_terrains_sport": "non séparé dans la BNPE (compté dans « industrie et activités économiques »)",
    "lavage_vehicules": "non séparé dans la BNPE (compté dans « industrie et activités économiques »)",
}

# Season of a row whose period_text answer.period_status cannot resolve: the framework order's own season, as written
# in its threshold table (data/regles/seuils_86.csv, resolved by src.forecast.thresholds.period_bounds).
DDT86_CADRES = {"29769", "29791", "29799", "29800", "30005"}
SEASON_TEXT = {
    "ddt86": {"spring": "printemps : du 1er avril au 3eme dimanche de juin inclus (minuit)",
              "summer": "été : du 3eme dimanche de juin (minuit) au 31 octobre inclus",
              "both": "du 1er avril au 31 octobre"},
    "29822": {"spring": "printemps : du 1er avril au 1er juin à 8H00",
              "summer": "étiage : du 1er juin à 8H00 au 31 octobre à 24H00"},
}


# ---------- season of a row ----------

def _norm(s):
    s = re.sub(r"[’'`]", " ", s or "")  # "d’été" -> "d ete", not "dete"
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def season_period(row):
    """The framework-order period text (as in seuils_86.csv) a row's period_text names, or None if it cannot be told."""
    t = _norm(row.period_text)
    doc = row.source.doc_id
    if doc in DDT86_CADRES:
        s = SEASON_TEXT["ddt86"]
        if "1er avril au 31 octobre" in t:
            return s["both"]
        spring, summer = "printemps" in t, ("ete" in re.findall(r"[a-z]+", t))
        if spring and summer:
            return s["both"]
        if spring:
            return s["spring"]
        if summer:
            return s["summer"]
        return None
    if doc == "29822":
        if "printemps" in t:
            return SEASON_TEXT["29822"]["spring"]
        if "etiage" in t:
            return SEASON_TEXT["29822"]["summer"]
    return None


def row_period(row, day):
    """answer.period_status, then the season of the framework order for a period text it cannot resolve:
    'dates' / 'period_text' / 'season' / 'none' when the row applies on `day`, 'unresolved' (kept, flagged),
    None when its period excludes the day."""
    ps = A.period_status(row, day)
    if ps != "unresolved":
        return ps
    text = season_period(row)
    if text is None:
        return "unresolved"
    a, b = T.period_bounds(text, day.year)
    return "season" if a <= day <= b else None


# ---------- row selection ----------

def rows_for_use(rows, zone_code, zone_type, level, day, use, gov_docs):
    """[(row, period)] for one zone / type / level / day / use. The public network use takes the Annexe 4 rows
    (answer.is_network_supply), every other use takes answer.select_rows (which leaves those rows out)."""
    out, seen = [], set()
    if use == NETWORK_USE:
        for r in rows:
            if not A.is_network_supply(r) or not A.zone_matches(r, zone_code, gov_docs):
                continue
            if level not in [l.value for l in r.levels]:
                continue
            if zone_type and r.resource_types and zone_type not in r.resource_types:
                continue
            ps = row_period(r, day)
            if ps is not None:
                out.append((r, ps))
        return out
    uts = [USE_USER_TYPE[use]] if USE_USER_TYPE.get(use) else list(ALL_USER_TYPES)
    for ut in uts:
        for r, _ in A.select_rows(rows, zone_code, level, day, use, gov_docs, user_type=ut, limit=10_000,
                                  resource_type=zone_type):
            if r.rule_id in seen:
                continue
            ps = row_period(r, day)
            if ps is not None:
                seen.add(r.rule_id)
                out.append((r, ps))
    return out


# ---------- summary ----------

def _slots(slots):
    return ", ".join(f"{s.start[:2].lstrip('0') or '0'}h-{s.end[:2].lstrip('0') or '0'}h" for s in slots)


def severity(r):
    """(rank, sub-rank) of one row: a full ban is stricter than a ban on time slots; a bigger volume cut is stricter."""
    m = r.measure.value
    if m == "interdit":
        return (3, 0 if r.time_slots_forbidden else 1)
    if m == "restreint":
        return (2, r.volume_reduction_pct or 0)
    return (MEASURE_RANK[m], 0)


SEASONAL = ("season", "dates", "period_text")


def period_label(r, ps):
    """Short label of the period a row was kept for: its season, 'article sans période' or 'période à vérifier'."""
    if ps == "season":
        t = _norm(season_period(r))
        return ("printemps" if t.startswith("printemps") else "été" if t.startswith("ete")
                else "étiage" if t.startswith("etiage") else "1er avril - 31 octobre")
    if ps in ("dates", "period_text"):
        return r.period_text or "dates de l'arrêté"
    return "article sans période" if ps == "none" else "période à vérifier"


def _pct_summary(pairs):
    """Volume cuts of the strictest 'restreint' rows. Rows of the season that matches the day come first; a different
    cut from an article with no period (or a period to check) is named apart, never merged into the seasonal one."""
    cut = [(r, ps) for r, ps in pairs if r.volume_reduction_pct]
    if not cut:
        return None
    weekly = any("hebdo" in _norm(r.measure_text) for r, _ in cut)
    what = "du volume hebdomadaire" if weekly else "du volume"
    seasonal = [(r, ps) for r, ps in cut if ps in SEASONAL]
    if not seasonal:
        pcts = sorted({r.volume_reduction_pct for r, _ in cut})
        if len(pcts) == 1:
            return f"-{pcts[0]} % {what}"
        return f"-{pcts[0]} % à -{pcts[-1]} % {what} selon l'article"
    parts, done = [], set()
    by_label = {}
    for r, ps in seasonal:
        by_label.setdefault(period_label(r, ps), set()).add(r.volume_reduction_pct)
    for lab, ps_ in by_label.items():
        pc = sorted(ps_)
        txt = f"-{pc[0]} %" if len(pc) == 1 else f"-{pc[0]} % à -{pc[-1]} %"
        parts.append(f"{txt} {what} ({lab})")
        done |= ps_
    others = {}
    for r, ps in cut:
        if ps not in SEASONAL and r.volume_reduction_pct not in done:
            others.setdefault(period_label(r, ps), set()).add(r.volume_reduction_pct)
    for lab, ps_ in others.items():
        parts.append(" ou ".join(f"-{p} %" for p in sorted(ps_)) + f" ({lab})")
    return " ; ".join(parts)


def _summary(pairs):
    """Short French summary of the strictest rows (all with the same measure), from their structured fields.
    `pairs` = [(row, period status)]."""
    strict = [r for r, _ in pairs]
    m = strict[0].measure.value
    if m == "interdit":
        full = [r for r in strict if not r.time_slots_forbidden]
        if full:
            return "interdit"
        return "interdit " + _slots(sorted({(s.start, s.end): s for r in strict for s in r.time_slots_forbidden}.values(),
                                           key=lambda s: s.start))
    if m == "restreint":
        pct = _pct_summary(pairs)
        if pct:
            return pct
        forb = [s for r in strict for s in r.time_slots_forbidden]
        if forb:
            return "restreint : interdit " + _slots(forb[:2])
        allowed = [s for r in strict for s in r.time_slots_allowed]
        if allowed:
            return "restreint : autorisé " + _slots(allowed[:2]) + " seulement"
        days = next((r.days_rule for r in strict if r.days_rule), None)
        if days:
            return f"restreint ({days})"
        txt = " ".join(strict[0].measure_text.split())
        return "restreint : " + (txt if len(txt) <= 90 else txt[:87].rstrip() + "…")
    if m == "sensibilisation":
        return "sensibilisation (pas de restriction)"
    return "autorisé"


def _article(r):
    return {"doc_numero": r.source.doc_numero, "doc_id": r.source.doc_id, "article": r.source.article,
            "page": r.source.page}


def _by_measure(selected):
    """Public network: which uses of tap water fall under which measure (strictest per use)."""
    per_use = {}
    for r, _ in selected:
        u = r.water_use.value
        if u not in per_use or severity(r) > severity(per_use[u]):
            per_use[u] = r
    groups = {}
    for u, r in per_use.items():
        groups.setdefault(r.measure.value, []).append(A.USE_LABEL.get(u, u))
    order = ["interdit", "restreint", "sensibilisation", "autorise"]
    return [{"measure": m, "uses": sorted(groups[m])} for m in order if m in groups]


def summarise(selected, use):
    """Block for one side (today or forecast) from the selected rows."""
    if not selected:
        return {"measure": None, "summary": "pas de règle trouvée", "articles": [], "rule_ids": []}
    rows = [r for r, _ in selected]
    top = max(severity(r) for r in rows)
    # strictest measure; within it, rows of the matching season first, then the strictest
    pairs = [(r, ps) for r, ps in selected if severity(r)[0] == top[0]]
    pairs.sort(key=lambda x: (x[1] in SEASONAL, severity(x[0])), reverse=True)
    strict = [r for r, _ in pairs]
    arts, seen = [], set()
    for r in rows:
        k = (r.source.doc_numero, r.source.article, r.source.page)
        if k not in seen:
            seen.add(k)
            arts.append(_article(r))
    related = A.RELATED_USES.get(use, {use})
    out = {"measure": strict[0].measure.value, "summary": _summary(pairs), "articles": arts,
           "rule_ids": [r.rule_id for r in rows],
           "strictest_rule_ids": [r.rule_id for r in strict],
           # the row that gives the summary (strictest first): a rule of the use itself, or only a general one
           "strictest_from": ("règle propre à l'usage" if strict[0].water_use.value in related or use == NETWORK_USE
                              else "règle générale (tous prélèvements)"),
           "measure_text": " ".join(strict[0].measure_text.split()),
           "period_to_check": sorted({r.period_text for r, ps in selected if ps == "unresolved"})}
    if use == NETWORK_USE:
        # Mixed group: each use of tap water has its own measure. No single measure for the row (a strictest
        # "interdit" would read as "tap water banned" while the drinking-water supply itself is allowed).
        groups = _by_measure(selected)
        out["by_measure"] = groups
        out["strictest_measure"] = out["measure"]
        out["measure"] = "selon_usage"
        potable = A.USE_LABEL["eau_potable"]
        out["supply_measure"] = next((g["measure"] for g in groups if potable in g["uses"]), None)
        out["summary"] = " ; ".join(f"{g['measure'].replace('autorise', 'autorisé')} : {', '.join(g['uses'])}"
                                    for g in groups)
    return out


def no_restriction_block():
    return {"measure": "aucune_restriction", "summary": "aucune restriction", "articles": [], "rule_ids": []}


def change(today, fc, has_forecast):
    if not has_forecast:
        return "pas de prévision"
    if today["measure"] is None or fc["measure"] is None:
        return "pas de règle"

    def sev(b):
        if b["measure"] == "aucune_restriction":
            return (0, 0)
        if b.get("_severities"):
            return max(b["_severities"])
        return (MEASURE_RANK[b.get("strictest_measure") or b["measure"]], 0)
    a, b = sev(today), sev(fc)
    return "plus strict" if b > a else "moins strict" if b < a else "identique"


# ---------- BNPE volumes ----------

@lru_cache(maxsize=4)
def _bnpe(path_str, mtime):
    d = json.loads(open(path_str).read())
    cells = {(c["zone_code"], c["zone_type"], c["use"]): c for c in d["zones"]}
    return d, cells


def load_bnpe(path=None):
    p = path or BNPE_FILE
    if not p.exists():
        return None, {}
    return _bnpe(str(p), p.stat().st_mtime)


def volume_for(bnpe, cells, zone_code, zone_type, use):
    """(volume_2022_m3, source) for a zone / type / use; None volume when BNPE does not cover the use."""
    if bnpe is None:
        return None, "volumes BNPE non disponibles (data/allocation/bnpe_volumes_86.json absent)"
    if use not in BNPE_USES:
        return None, BNPE_ABSENT_NOTE.get(use, "usage non distingué dans la BNPE")
    c = cells.get((zone_code, zone_type, use))
    note = bnpe.get("use_notes", {}).get(use, "")
    return (c["volume_m3"] if c else 0), f"{bnpe['source']} — {note}".strip(" —")


def volume_affected(volume, forecast_block, has_forecast):
    """Annual volume of withdrawals subject to the forecast measure: the volume when the forecast measure is interdit
    or restreint, 0 when it is not restrictive, None when it cannot be told (no forecast, no rule, no volume)."""
    if volume is None or not has_forecast or forecast_block["measure"] is None:
        return None
    return volume if forecast_block["measure"] in ("interdit", "restreint") else 0


NETWORK_VOLUME_NOTE = ("Le volume BNPE « eau potable » est prélevé pour alimenter le réseau public. Les mesures de "
                       "l'annexe 4 limitent certains usages de l'eau du robinet (arrosage, piscines, lavage…) mais "
                       "pas l'alimentation en eau potable des populations ; la part du volume qui sert à ces usages "
                       "n'est pas connue : volume concerné non chiffré.")


def network_volume_affected(volume, forecast_block, has_forecast):
    """Public network: the BNPE volume is the drinking-water supply itself. It is subject to the forecast measure only
    when the network row for drinking water ("alimentation en eau potable des populations") is interdit / restreint;
    0 when no network row restricts anything; None (not quantified) when only other tap-water uses are restricted."""
    if volume is None or not has_forecast or forecast_block["measure"] is None:
        return None, None
    if (forecast_block.get("strictest_measure") or forecast_block["measure"]) not in ("interdit", "restreint"):
        return 0, None
    potable = A.USE_LABEL["eau_potable"]
    if any(potable in g["uses"] for g in forecast_block.get("by_measure", [])
           if g["measure"] in ("interdit", "restreint")):
        return volume, None
    return None, NETWORK_VOLUME_NOTE


# ---------- governing orders at the forecast date ----------

def framework_docs(zone_code, zone_type):
    """Framework-order ids governing a zone (from the 2022 VigiEau orders of that zone and type; the framework order
    is fixed in advance, so this does not use any future level)."""
    ids = set()
    for r in C._zone_levels():
        if r["zone_code"] == zone_code and r["zone_type"] == zone_type and r.get("arrete_cadre_id"):
            ids |= C.governing_docs({"arrete_id": r["arrete_cadre_id"], "arrete_cadre_id": r["arrete_cadre_id"]})
    return ids


def forecast_gov_docs(zone_code, zone_type, today_order, fdate):
    ids = set(framework_docs(zone_code, zone_type))
    if today_order:
        ids |= {i for i in C.governing_docs(today_order) if i != today_order["arrete_id"]}
        end = today_order.get("date_fin")
        if not end or fdate.isoformat() <= end:  # the order in force today still runs on the forecast date
            ids.add(today_order["arrete_id"])
    return ids


# ---------- forecast for one zone ----------

def zone_forecast(zone_code, today, h):
    fc = C.forecast_for(zone_code, today)
    hz = next((x for x in fc.get("horizons", []) if x["horizon_days"] == h), None)
    fdate = today + timedelta(days=h)
    base = {"horizon_days": h, "date": fdate.isoformat(), "source": fc["source"], "data_date": fc.get("data_date")}
    if not hz or not hz.get("available"):
        note = (hz or {}).get("note") or fc.get("uncertainty") or "pas de prévision"
        return {**base, "has_forecast": False, "level": None, "probability": None, "note": note}
    return {**base, "has_forecast": True, "level": hz["level"], "probability": hz["probability"],
            "p_ge": hz.get("p_ge"), "note": None}


# ---------- main entry ----------

def zone_entries():
    """[(code, type, name)] for every zone feature (SUP and SOU), sorted."""
    return sorted((z["code"], z["type"], z["name"]) for z in C._zones())


def uses_in_table(rows):
    present = {r.water_use.value for r in rows}
    return [u for u in USE_ORDER if u == NETWORK_USE or u in present]


def _side(rows, code, ztype, level, day, use, gov):
    if level == "aucune":
        return no_restriction_block()
    sel = rows_for_use(rows, code, ztype, level, day, use, gov)
    b = summarise(sel, use)
    if sel:
        b["_severities"] = [severity(r) for r, _ in sel]
    if USE_USER_TYPE.get(use) is None:
        b["user_types"] = sorted({u.value for r, _ in sel for u in r.user_types}) or ["tous (règle sans type)"]
    else:
        b["user_types"] = [USE_USER_TYPE[use]]
    return b


def allocation(today, h=21, rows=None, bnpe_path=None, zones=None):
    """The allocation view for every zone (or `zones` = [(code, type, name)]) of Vienne. today: date in 2022."""
    if isinstance(today, str):
        today = date.fromisoformat(today)
    if today.year != 2022:
        raise ValueError(f"today={today} is outside 2022: the demo replays 2022 only")
    if h not in C.HORIZONS:
        raise ValueError(f"h must be one of {C.HORIZONS}")
    rows = rows if rows is not None else (A.load_rules() or [])
    bnpe, cells = load_bnpe(bnpe_path)
    fdate = today + timedelta(days=h)
    uses = uses_in_table(rows)
    out_zones, totals = [], {}
    gaps = {}

    def gap(kind, use, level, code, ztype):
        g = gaps.setdefault((kind, use, level), {"kind": kind, "use": use, "label": USE_LABEL.get(use, use),
                                                 "level": level, "zones": []})
        g["zones"].append(f"{code} {ztype}")

    fc_cache = {}
    for code, ztype, name in (zones or zone_entries()):
        inf = C.level_in_force(code, ztype, today)
        order = inf["order"]
        gov_today = C.governing_docs(order)
        if code not in fc_cache:
            fc_cache[code] = zone_forecast(code, today, h)
        fz = fc_cache[code]
        flevel = fz["level"] if fz["has_forecast"] else None
        gov_fc = forecast_gov_docs(code, ztype, order, fdate)
        zrows_today = [r for r in rows if A.zone_matches(r, code, gov_today)]
        zrows_fc = [r for r in rows if A.zone_matches(r, code, gov_fc)]
        use_out = []
        for use in uses:
            t = _side(zrows_today, code, ztype, inf["level"], today, use, gov_today)
            if fz["has_forecast"]:
                f = _side(zrows_fc, code, ztype, flevel, fdate, use, gov_fc)
            else:
                f = {"measure": None, "summary": "pas de prévision pour cette zone", "articles": [], "rule_ids": []}
            ch = change(t, f, fz["has_forecast"])
            t.pop("_severities", None)
            f.pop("_severities", None)
            if t["measure"] is None:
                gap("pas_de_regle_aujourdhui", use, inf["level"], code, ztype)
            if fz["has_forecast"] and f["measure"] is None:
                gap("pas_de_regle_prevision", use, flevel, code, ztype)
            vol, vsrc = volume_for(bnpe, cells, code, ztype, use)
            if use == NETWORK_USE:
                aff, vnote = network_volume_affected(vol, f, fz["has_forecast"])
            else:
                aff, vnote = volume_affected(vol, f, fz["has_forecast"]), None
            use_out.append({"use": use, "label": USE_LABEL.get(use, use), "today": t, "forecast": f, "change": ch,
                            "volume_2022_m3": vol, "volume_affected_by_forecast_m3": aff, "volume_source": vsrc,
                            "volume_note": vnote})
            if vol is not None:
                tt = totals.setdefault(use, {"volume_2022_m3": 0, "volume_affected_by_forecast_m3": None,
                                             "volume_assessed_m3": 0, "volume_not_assessed_m3": 0})
                tt["volume_2022_m3"] += vol
                if aff is not None:  # null total when nothing was assessed: never a 0 that means "not quantified"
                    tt["volume_affected_by_forecast_m3"] = (tt["volume_affected_by_forecast_m3"] or 0) + aff
                    tt["volume_assessed_m3"] += vol
                else:  # no forecast for the zone, no rule at the forecast level, or (network) share not known
                    tt["volume_not_assessed_m3"] += vol
        out_zones.append({
            "zone_code": code, "name": name, "zone_type": ztype,
            "zone_type_label": C.TYPE_LABEL.get(ztype, ztype),
            "in_force_today": {"level": inf["level"], "date": today.isoformat(),
                               "order": ({"numero": order["numero"], "arrete_id": order["arrete_id"],
                                          "date_debut": order["date_debut"], "date_fin": order["date_fin"],
                                          "pdf": order["pdf"]} if order else None),
                               "source": inf["source"]},
            "forecast": {"level": flevel, "probability": fz["probability"], "has_forecast": fz["has_forecast"],
                         "date": fz["date"], "horizon_days": h, "data_date": fz.get("data_date"),
                         "note": fz["note"], "source": fz["source"],
                         "governing_orders": sorted(gov_fc),
                         "scope": "prévision par zone (même niveau prévu pour SUP et SOU)"},
            "uses": use_out,
        })
    gap_list = []
    for g in gaps.values():
        g["n_zones"] = len(g["zones"])
        gap_list.append(g)
    gap_list.sort(key=lambda g: (g["kind"], USE_ORDER.index(g["use"]) if g["use"] in USE_ORDER else 99,
                                 str(g["level"])))
    no_fc = sorted({z["zone_code"] for z in out_zones if not z["forecast"]["has_forecast"]})
    if no_fc:
        gap_list.append({"kind": "pas_de_prevision", "zones": no_fc, "n_zones": len(no_fc),
                         "note": next(z["forecast"]["note"] for z in out_zones if not z["forecast"]["has_forecast"])})
    absent = sorted(u for u in uses if u not in BNPE_USES)
    gap_list.append({"kind": "usages_absents_bnpe", "uses": absent,
                     "note": "La BNPE ne distingue que irrigation, industrie et activités économiques, eau potable "
                             "(et énergie / eau turbinée, exclues)."})
    missing = [u for u in USE_ORDER if u not in uses]
    if missing:
        gap_list.append({"kind": "usages_absents_table_regles", "uses": missing,
                         "note": "Aucune ligne de la table des règles pour ces usages : non affichés."})
    if bnpe:
        gap_list.append({"kind": "bnpe_hors_zone", "unassigned": bnpe.get("unassigned"),
                         "note": "Volumes 2022 de points BNPE situés hors de toute zone d'alerte de leur type."})
    return {
        "sample": False, "today": today.isoformat(), "h": h, "forecast_date": fdate.isoformat(),
        "uncertainty": C.uncertainty_note() + (" Le niveau prévu est le plus probable selon notre modèle ; ce n'est "
                                               "pas une décision du préfet."),
        "volume_definition": ("volume_2022_m3 : volume annuel 2022 prélevé (BNPE) dans la zone et le type d'eau pour "
                              "cet usage. volume_affected_by_forecast_m3 : ce volume annuel quand la mesure prévue est "
                              "« interdit » ou « restreint », sinon 0 — volume des prélèvements soumis à la mesure, "
                              "PAS un volume économisé."),
        "volume_source": (bnpe or {}).get("source"),
        "totals_note": ("Somme sur les zones SUP et SOU (chaque point BNPE est dans une seule zone de son type). "
                        "volume_affected_by_forecast_m3 ne couvre que la part évaluée (volume_assessed_m3) ; null si "
                        "aucune part n'a pu être évaluée. volume_not_assessed_m3 : zones sans prévision, sans règle "
                        "au niveau prévu, ou part non connue (réseau public)."),
        "use_user_types": {u: (USE_USER_TYPE.get(u) or "tous") for u in uses},
        "zones": out_zones, "totals": totals, "gaps": gap_list, "doc": "docs/allocation.md",
    }
