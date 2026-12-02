"""Question context computed by code, never by the model: parcel -> alert zone -> level in force on a day -> forecast.

- Parcel -> zone: point-in-polygon on the VigiEau 2022 zones; the zone type follows the parcel's water source
  (riviere -> SUP, nappe -> SOU).
- Level in force: data/vigieau/zone_levels_2022_86.csv; for a zone (and type) and a day, the order with
  date_debut <= day <= date_fin (empty date_fin = open) and the latest date_debut wins; no order = "aucune".
  Same rule as api/main.py in_force_today (src/forecast/model.py zone_levels_daily), kept per zone type here.
- Forecast: data/forecast/zone_forecast_2022.csv (our model, src.forecast.model). Read here, never computed.
"""

import csv
import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd
from shapely.geometry import Point, shape
from shapely.validation import make_valid

from src.forecast import thresholds as T

ROOT = Path(__file__).resolve().parents[2]
from src.collecte.common import DATA, data_file  # noqa: E402  (NIVO_DATA_DIR-aware)
PROFILES = Path(__file__).resolve().parent / "demo_profiles.json"
ZONES_GEOJSON = DATA / "vigieau" / "zones_2022" / "zones_86_2022-08-15.geojson"
ZONE_LEVELS = DATA / "vigieau" / "zone_levels_2022_86.csv"
FC_DIR = DATA / "forecast"
DEMO_TODAY = date(2022, 4, 29)
HORIZONS = (7, 14, 21)
HEADLINE_HORIZON = 21  # same headline horizon as /zones
SOURCE_TYPE = {"riviere": "SUP", "nappe": "SOU"}
TYPE_LABEL = {"SUP": "eaux superficielles", "SOU": "eaux souterraines"}
LEVEL_RANK = T.LEVEL_RANK
LEVEL_LABEL = {"aucune": "aucune restriction", "vigilance": "vigilance", "alerte": "alerte",
               "alerte_renforcee": "alerte renforcée", "crise": "crise"}


# ---------- demo profiles (FAKE) ----------

@lru_cache(maxsize=1)
def load_profiles(path=PROFILES):
    return json.loads(Path(path).read_text())


def get_parcel(profile_id=None, parcel_id=None):
    """(profile, parcel). Defaults: first profile, its first parcel. A parcel id alone is searched in every profile."""
    profiles = load_profiles()["profiles"]
    if profile_id is None and parcel_id is not None:
        for p in profiles:
            for x in p["parcels"]:
                if x["parcel_id"] == parcel_id:
                    return p, x
        raise LookupError(f"unknown parcel {parcel_id!r}")
    prof = profiles[0] if profile_id is None else next((p for p in profiles if p["profile_id"] == profile_id), None)
    if prof is None:
        raise LookupError(f"unknown profile {profile_id!r}; known: {[p['profile_id'] for p in profiles]}")
    if parcel_id is None:
        return prof, prof["parcels"][0]
    par = next((x for x in prof["parcels"] if x["parcel_id"] == parcel_id), None)
    if par is None:
        raise LookupError(f"unknown parcel {parcel_id!r} for {prof['profile_id']}; known: "
                          f"{[x['parcel_id'] for x in prof['parcels']]}")
    return prof, par


# ---------- parcel -> zone ----------

@lru_cache(maxsize=1)
def _zones():
    gj = json.loads(ZONES_GEOJSON.read_text())
    out = []
    for f in gj["features"]:
        p = f["properties"]
        out.append({"code": p["code"], "type": p["type"], "name": p["nom"], "geom": make_valid(shape(f["geometry"]))})
    return out


def zones_at(lon, lat):
    """Every VigiEau 2022 zone (code, type, name) whose polygon contains the point."""
    pt = Point(lon, lat)
    return [{"code": z["code"], "type": z["type"], "name": z["name"]} for z in _zones() if z["geom"].covers(pt)]


def parcel_zones(parcel):
    """Zones for a parcel: candidates containing its point, kept by the type of its water source.
    Returns {"zones": [...], "candidates": [...], "note": str|None}. If several or none match the type, says so and
    uses all candidates."""
    cands = zones_at(parcel["lon"], parcel["lat"])
    want = SOURCE_TYPE.get(parcel.get("water_source"))
    match = [z for z in cands if z["type"] == want]
    if len(match) == 1:
        return {"zones": match, "candidates": cands, "note": None}
    if not cands:
        return {"zones": [], "candidates": [], "note": "La parcelle n'est dans aucune zone d'alerte VigiEau 2022 de la "
                                                         "Vienne."}
    if match:
        note = (f"Plusieurs zones {want} contiennent la parcelle ({', '.join(z['code'] for z in match)}) : "
                "toutes sont prises en compte.")
        return {"zones": match, "candidates": cands, "note": note}
    note = (f"Aucune zone de type {want} ({TYPE_LABEL.get(want, want)}) ne contient la parcelle ; zones trouvées : "
            f"{', '.join(z['code'] + ' ' + z['type'] for z in cands)} — toutes sont prises en compte.")
    return {"zones": cands, "candidates": cands, "note": note}


# ---------- level in force ----------

@lru_cache(maxsize=1)
def _zone_levels():
    with open(ZONE_LEVELS, newline="") as f:
        return list(csv.DictReader(f))


def level_in_force(zone_code, zone_type, day, rows=None):
    """Level in force on `day` for one zone and type. Latest date_debut wins when orders overlap; empty date_fin = open.
    Returns {level, zone_code, zone_type, order|None, data_date|None, source}."""
    rows = _zone_levels() if rows is None else rows
    d = day.isoformat()
    cur = [r for r in rows if r["zone_code"] == zone_code and r["zone_type"] == zone_type
           and r["date_debut"] <= d and (not r["date_fin"] or d <= r["date_fin"])]
    base = {"zone_code": zone_code, "zone_type": zone_type,
            "source": "VigiEau, arrêtés de restriction 2022 (data/vigieau/zone_levels_2022_86.csv)"}
    if not cur:
        return {**base, "level": "aucune", "order": None, "data_date": None}
    r = max(cur, key=lambda x: (x["date_debut"], int(x["arrete_id"]) if x["arrete_id"].isdigit() else 0))
    order = {"title": f"Arrêté de restriction {r['numero']}", "numero": r["numero"], "reference": r["numero"],
             "arrete_id": r["arrete_id"], "arrete_cadre_id": r.get("arrete_cadre_id") or None,
             "date_debut": r["date_debut"], "date_fin": r["date_fin"] or None, "pdf": r["pdf"], "url": r["pdf"],
             "article": None}
    return {**base, "level": r["niveau"], "order": order, "data_date": r["date_debut"]}


def governing_docs(order):
    """VigiEau ids of the orders that govern a zone through `order`: the restriction order and its framework order
    (with the byte-identical duplicate cadre, see src.forecast.thresholds.DUPLICATE_CADRES)."""
    if not order:
        return set()
    ids = {order["arrete_id"]}
    cadre = order.get("arrete_cadre_id")
    if cadre:
        ids.add(cadre)
        for a, b in T.DUPLICATE_CADRES.items():
            if cadre in (a, b):
                ids |= {a, b}
    return ids


# ---------- forecast (read, never computed) ----------

@lru_cache(maxsize=1)
def _forecast_table():
    zf = pd.read_csv(data_file(FC_DIR / "zone_forecast_2022.csv"), dtype={"zone_code": str})
    return {(r["zone_code"], r["date"], int(r["h"])): r for r in zf.to_dict("records")}


@lru_cache(maxsize=1)
def _coverage():
    m = json.loads((FC_DIR / "metrics.json").read_text())
    cov = [r["coverage90"] for r in m["value_metrics"]]
    return min(cov), max(cov)


@lru_cache(maxsize=1)
def _station_data():
    thr = T.load_reference_thresholds()
    thr = thr[thr["zone_code"].notna()]
    by_zone = {z: sorted(g["station_code"].unique()) for z, g in thr.groupby("zone_code")}
    vals = pd.read_csv(data_file(FC_DIR / "station_values.csv"), dtype={"station_id": str}, parse_dates=["date"])
    vals = vals[vals["value_age_days"] == 0]
    last = {sid: sorted(g["date"]) for sid, g in vals.groupby("station_id")}
    return by_zone, last


def forecast_data_date(zone_code, day):
    """Oldest of the latest real measurements (on or before `day`) of the zone's reference stations, as in /forecast."""
    by_zone, last = _station_data()
    ts, dates = pd.Timestamp(day), []
    for sid in by_zone.get(zone_code, []):
        ds = [x for x in last.get(sid, []) if x <= ts]
        if ds:
            dates.append(ds[-1])
    return str(min(dates).date()) if dates else None


def _pct(p):
    return "n.d." if p is None else f"{round(p * 100)} %"


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x else round(x, 3)  # NaN -> None


def uncertainty_note():
    lo, hi = _coverage()
    return (f"Ces probabilités sont trop sûres d'elles : en 2022, l'intervalle à 90 % de notre modèle n'a contenu la "
            f"valeur réelle que {round(lo * 100)} à {round(hi * 100)} % du temps (2022 est une année extrême ; "
            "docs/forecast_validation.md).")


def forecast_for(zone_code, day):
    """Our threshold-crossing forecast for one zone, issued on `day`: P(zone >= level within h days), h = 7/14/21.
    The headline is h = 21 (as on the map). Never computed here: read from data/forecast/zone_forecast_2022.csv."""
    tab = _forecast_table()
    base = {"zone_code": zone_code, "issued_on": day.isoformat(), "horizon_days": HEADLINE_HORIZON,
            "source": "Prévision Nivo (modèle LightGBM sur Hub'Eau, Météo-France, EDO), calculée par notre code, "
                      "jamais par le modèle de langage (data/forecast/zone_forecast_2022.csv)."}
    if not any((zone_code, day.isoformat(), h) in tab for h in HORIZONS):
        known = any(k[0] == zone_code for k in tab)
        reason = ("aucune prévision pour cette date" if known else
                  "aucune prévision pour cette zone (aucun seuil de l'arrêté-cadre n'y est rattaché à une station)")
        return {**base, "available": False, "level": None, "probability": None, "p_ge_alerte": None,
                "p_ge_crise": None, "horizons": [], "uncertainty": f"Pas de prévision : {reason}.",
                "data_date": None}
    horizons = []
    for h in HORIZONS:
        r = tab.get((zone_code, day.isoformat(), h))
        if r is None:
            horizons.append({"horizon_days": h, "available": False})
            continue
        p_ge = {l: _num(r.get(f"p_model_ge_{l}")) for l in T.LEVELS}
        if all(v is None for v in p_ge.values()):
            horizons.append({"horizon_days": h, "available": False, "p_ge": p_ge,
                             "note": "aucun seuil applicable dans cette fenêtre"})
            continue
        lvl, exact = T.most_likely_level(p_ge)
        horizons.append({"horizon_days": h, "available": True, "date": (day + timedelta(days=h)).isoformat(),
                         "level": lvl, "probability": _num(exact[lvl]), "p_ge": p_ge,
                         "p_ge_alerte": p_ge["alerte"], "p_ge_crise": p_ge["crise"]})
    head = next((x for x in horizons if x["horizon_days"] == HEADLINE_HORIZON and x["available"]), None)
    parts = [f"P(au moins alerte d'ici {x['horizon_days']} j) = {_pct(x['p_ge_alerte'])}"
             for x in horizons if x["available"]]
    unc = "; ".join(parts) + ". " + uncertainty_note() if parts else "Pas de prévision exploitable. " + uncertainty_note()
    return {**base, "available": head is not None,
            "level": head["level"] if head else None, "probability": head["probability"] if head else None,
            "p_ge_alerte": head["p_ge_alerte"] if head else None, "p_ge_crise": head["p_ge_crise"] if head else None,
            "horizons": horizons, "uncertainty": unc, "data_date": forecast_data_date(zone_code, day)}


def forecast_text(fc):
    """Deterministic French sentence for the forecast part (used when no model is called)."""
    if not fc or not fc.get("available"):
        return "Prévision : " + ((fc or {}).get("uncertainty") or "pas de prévision pour cette zone.")
    hs = [x for x in fc["horizons"] if x.get("available")]
    al = ", ".join(f"{_pct(x['p_ge_alerte'])} d'ici {x['horizon_days']} jours" for x in hs)
    s = (f"Prévision Nivo (émise le {fc['issued_on']}, mesures du {fc.get('data_date') or 'date inconnue'}) : "
         f"probabilité que la zone soit au moins en alerte : {al}")
    if fc.get("p_ge_crise") is not None:
        s += f" ; en crise d'ici {fc['horizon_days']} jours : {_pct(fc['p_ge_crise'])}"
    else:
        s += " (aucun seuil de crise applicable dans cette période)"
    s += f". Niveau le plus probable à {fc['horizon_days']} jours : {LEVEL_LABEL.get(fc['level'], fc['level'])}. "
    return s + uncertainty_note()
