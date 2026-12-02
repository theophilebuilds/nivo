"""Framework-order (arrêté-cadre) thresholds of Vienne (86), resolved to dates and to the units of our series.

Pure helpers (no I/O except `load_reference_thresholds` and `piezo_offset`), tested in tests/test_forecast.py.

Units. Our series are in l/s (Hub'Eau flows) and m NGF (Hub'Eau niveau_nappe_eau). Thresholds are written in m3/s,
m3/h or l/s for flows; for piezometers either as DEPTHS in m written as negative numbers ("-17,60 m", to compare with
-profondeur_nappe) or directly in m NGF (Doué-la-Fontaine). A depth threshold T becomes a level in m NGF with the
station's offset (cote of the measuring point): niveau_nappe_eau = offset - profondeur_nappe, so level = offset + T.

Periods. Each threshold row carries its period as written in the order. `period_bounds(text, year)` turns it into
inclusive start/end dates. Outside every period, no threshold applies (None).
"""

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from src.collecte.common import DATA

LEVELS = ("vigilance", "alerte", "alerte_renforcee", "crise")
LEVEL_RANK = {None: 0, "aucune": 0, "vigilance": 1, "alerte": 2, "alerte_renforcee": 3, "crise": 4}
SEUILS = DATA / "regles" / "seuils_86.csv"
DUPLICATE_CADRES = {"30005": "29791"}  # cadre_30005.pdf is byte-identical to cadre_29791.pdf (docs/seuils_86.md)


# ---------- units ----------

def normalize_unit(unit):
    """'m³ /s', 'm3 /s', 'm3/' -> 'm3/s'; 'm3 /h' -> 'm3/h'; 'l/s', 'L/s' -> 'l/s'; 'm', 'm NGF' kept."""
    u = str(unit).strip().lower().replace("³", "3").replace(" ", "")
    if u in ("m3/s", "m3/"):
        return "m3/s"
    if u == "m3/h":
        return "m3/h"
    if u == "l/s":
        return "l/s"
    if u == "mngf":
        return "m NGF"
    if u == "m":
        return "m"
    raise ValueError(f"unknown unit {unit!r}")


_TO_LS = {"m3/s": 1000.0, "m3/h": 1000.0 / 3600.0, "l/s": 1.0}


def flow_to_ls(value, unit):
    """A flow written in m3/s, m3/h or l/s, in l/s (the unit of Hub'Eau QmnJ)."""
    return float(value) * _TO_LS[normalize_unit(unit)]


def ls_to(value, unit):
    """A flow in l/s, in m3/s, m3/h or l/s."""
    return float(value) / _TO_LS[normalize_unit(unit)]


def depth_to_ngf(threshold_depth, offset):
    """A depth threshold written as a negative number of metres (= -profondeur_nappe) -> m NGF."""
    return float(offset) + float(threshold_depth)


def ngf_to_depth(level_ngf, offset):
    """A level in m NGF -> -profondeur_nappe (negative metres, as the orders write it)."""
    return float(level_ngf) - float(offset)


def to_internal(value, unit, kind, offset=None):
    """Threshold value in the unit of our series: l/s for flow, m NGF for piezo (needs offset for depths)."""
    u = normalize_unit(unit)
    if kind == "flow":
        return flow_to_ls(value, u)
    if u == "m NGF":
        return float(value)
    if u == "m":
        if offset is None or pd.isna(offset):
            return None
        return depth_to_ngf(value, offset)
    raise ValueError(f"unit {unit!r} not valid for {kind}")


def from_internal(value, unit, kind, offset=None):
    """Inverse of to_internal: a series value (l/s or m NGF) in the threshold's unit."""
    if value is None or pd.isna(value):
        return None
    u = normalize_unit(unit)
    if kind == "flow":
        return ls_to(value, u)
    if u == "m NGF":
        return float(value)
    return ngf_to_depth(value, offset)


def piezo_offset(code_bss):
    """Median of niveau_nappe_eau + profondeur_nappe over the cached Hub'Eau series (the cote of the measuring point),
    with its spread (max - min). None if the cached series is missing or has no pair of values."""
    path = DATA / "hubeau" / "piezometrie" / "chroniques" / f"{code_bss.replace('/', '_')}.json"
    if not path.exists():
        return None, None
    df = pd.DataFrame(json.loads(path.read_text()))
    if df.empty or "profondeur_nappe" not in df:
        return None, None
    s = (pd.to_numeric(df["niveau_nappe_eau"], errors="coerce") + pd.to_numeric(df["profondeur_nappe"], errors="coerce"))
    s = s.dropna()
    if s.empty:
        return None, None
    return round(float(s.median()), 3), round(float(s.max() - s.min()), 3)


# ---------- periods ----------

def third_sunday_of_june(year):
    d = date(year, 6, 1)
    first_sunday = d + timedelta(days=(6 - d.weekday()) % 7)
    return first_sunday + timedelta(days=14)


def period_bounds(text, year):
    """Inclusive (start, end) dates of a period written in an order, for one year. Daily resolution:
    - DDT 86 spring "du 1er avril au 3eme dimanche de juin inclus (minuit)": 1 April .. 3rd Sunday of June;
    - DDT 86 summer "du 3eme dimanche de juin (minuit) au 31 octobre inclus": the day after .. 31 October;
    - Cogest'Eau "au 1er juin à 8H00" ends on 31 May and "du 1er juin à 8H00" starts on 1 June (the daily mean of
      1 June is mostly after 8:00); Vindelle "du 16/05 au 01/06" therefore ends on 31 May too.
    Raises ValueError for a period text it does not know (never guessed)."""
    t = " ".join(str(text).split())
    sun = third_sunday_of_june(year)
    known = {
        "printemps : du 1er avril au 3eme dimanche de juin inclus (minuit)": (date(year, 4, 1), sun),
        "été : du 3eme dimanche de juin (minuit) au 31 octobre inclus": (sun + timedelta(days=1), date(year, 10, 31)),
        "du 1er avril au 31 octobre": (date(year, 4, 1), date(year, 10, 31)),
        "printemps : du 1er avril au 1er juin à 8H00": (date(year, 4, 1), date(year, 5, 31)),
        "étiage : du 1er juin à 8H00 au 31 octobre à 24H00": (date(year, 6, 1), date(year, 10, 31)),
        "du 01/04 au 15/05": (date(year, 4, 1), date(year, 5, 15)),
        "du 16/05 au 01/06": (date(year, 5, 16), date(year, 5, 31)),
    }
    if t not in known:
        raise ValueError(f"unknown period text {text!r}")
    return known[t]


def in_period(text, d):
    start, end = period_bounds(text, d.year)
    return start <= d <= end


# ---------- table ----------

def load_reference_thresholds(path=SEUILS):
    """Reference-point thresholds with a Hub'Eau station code, cadre 30005 dropped (duplicate of 29791)."""
    s = pd.read_csv(path, dtype=str)
    s = s[(s["role"] == "reference") & s["station_code"].notna() & ~s["cadre_id"].isin(list(DUPLICATE_CADRES))]
    s = s[s["level"].isin(LEVELS)].copy()
    s["threshold_value"] = s["threshold_value"].astype(float)
    s["unit"] = s["unit"].map(normalize_unit)
    for p in s["period"].unique():  # fail loudly on a period we cannot resolve
        period_bounds(p, 2022)
    return s.reset_index(drop=True)


def applicable(rows, d):
    """Rows (one station, maybe one zone) whose period contains date d. Empty when out of every period."""
    if rows.empty:
        return rows
    mask = [in_period(p, d) for p in rows["period"]]
    return rows[np.array(mask, dtype=bool)]


def level_thresholds(rows, d, offset=None):
    """{level: internal threshold} applicable on date d. When a level has several thresholds on the same day (DCR1 and
    DCR2, DCR Riv and DCR Np), the highest one is kept: it is crossed first, so the level is reached from it."""
    out = {}
    for r in applicable(rows, d).itertuples():
        v = to_internal(r.threshold_value, r.unit, r.indicator_kind, offset)
        if v is None:
            continue
        out[r.level] = max(out.get(r.level, -np.inf), v)
    return out


# ---------- probabilities ----------

P_CLIP = (0.02, 0.98)


def prob_below(threshold, quantile_levels, quantile_values, clip=P_CLIP):
    """P(X < threshold) from predicted quantiles: linear interpolation of the CDF between quantiles; below the lowest
    quantile it is the lowest level, above the highest it is the highest level; then clipped to [0.02, 0.98] (the
    model never says 'impossible' or 'certain')."""
    p = np.asarray(quantile_levels, dtype=float)
    q = np.sort(np.asarray(quantile_values, dtype=float))
    if np.isnan(q).any() or threshold is None or np.isnan(threshold):
        return None
    q = q + np.arange(len(q)) * 1e-9  # strictly increasing for interp when quantiles tie
    v = float(np.interp(threshold, q, p, left=p[0], right=p[-1]))
    if threshold < q[0]:
        v = 0.0
    elif threshold > q[-1]:
        v = 1.0
    return float(np.clip(v, *clip))


def prob_below_vec(thresholds, quantile_levels, quantile_matrix, clip=P_CLIP):
    """Row-wise prob_below: thresholds (n,), quantile_matrix (n, k) sorted per row. NaN where threshold or a
    quantile is NaN."""
    thr = np.asarray(thresholds, dtype=float)
    q = np.sort(np.asarray(quantile_matrix, dtype=float), axis=1)
    q = q + np.arange(q.shape[1]) * 1e-9
    p = np.asarray(quantile_levels, dtype=float)
    out = np.full(len(thr), np.nan)
    ok = ~np.isnan(thr) & ~np.isnan(q).any(axis=1)
    for i in np.flatnonzero(ok):
        t = thr[i]
        if t < q[i, 0]:
            v = 0.0
        elif t > q[i, -1]:
            v = 1.0
        else:
            v = np.interp(t, q[i], p)
        out[i] = v
    return np.where(ok, np.clip(out, *clip), np.nan)


def zone_level_probs(station_probs):
    """P(zone reaches >= level) from its reference stations.

    station_probs: list of {level: P(crossing that level's threshold)} (missing level = no threshold for it).
    Rule: P(>= L) = max over stations and over levels L' >= L of P(cross L'). A level that no station has any
    threshold for, and no level above it either, is None (not applicable)."""
    out = {}
    for i, lev in enumerate(LEVELS):
        vals = [sp[l] for sp in station_probs for l in LEVELS[i:] if sp.get(l) is not None]
        out[lev] = max(vals) if vals else None
    return out


def most_likely_level(p_ge):
    """Most likely level from P(>= level): argmax of P(exactly L) = P(>=L) - P(>=L+1) ('aucune' = below vigilance).
    A None (not applicable) counts as 0."""
    vals = [p_ge.get(l) or 0.0 for l in LEVELS]
    vals = [max(vals[i:]) for i in range(len(vals))]  # keep monotone
    exact = [1.0 - vals[0]] + [vals[i] - (vals[i + 1] if i + 1 < len(vals) else 0.0) for i in range(len(vals))]
    names = ("aucune",) + LEVELS
    return names[int(np.argmax(exact))], {n: round(e, 3) for n, e in zip(names, exact)}
