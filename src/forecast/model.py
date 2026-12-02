"""Threshold-crossing drought forecast for the reference stations of the 2022 framework orders, validated on 2022.

Per horizon h (7, 14, 21 days) and per kind (piezo, flow), LightGBM quantile regression (q05, q25, q50, q75, q95),
pooled over all stations of that kind, predicts the change from today's value to
- target_min_h (minimum over (t, t+h]) -> probability of crossing a threshold within h days;
- target_h (value at t+h) -> the central path drawn in the UI.
Changes are normalised per station: piezo in units of the station's 2010-2021 std, flow in log(1 + l/s).
Train: forecast dates whose target date is <= 2021-12-31. Test: forecast dates in 2022. No tuning on 2022.

Run: python -m src.forecast.model 86
Writes data/forecast/*.csv, data/forecast/metrics.json and docs/forecast_validation.md.
"""

import json
import sys
import time
from datetime import date

import lightgbm as lgb
import numpy as np
import pandas as pd

from src.collecte.common import DATA, ROOT
from src.forecast import thresholds as T
from src.forecast.features import build_station

QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)
QN = [f"q{int(q * 100):02d}" for q in QUANTILES]
HORIZONS = (7, 14, 21)
TRAIN_END = pd.Timestamp("2021-12-31")
TEST_START, TEST_END = pd.Timestamp("2022-01-01"), pd.Timestamp("2022-12-31")
OUT = DATA / "forecast"
DOC = ROOT / "docs" / "forecast_validation.md"
P_ALARM = 0.5  # a probability >= 0.5 counts as "the forecast says it will cross" for recall / false alarms
LGB_PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=200, subsample=0.7,
                  subsample_freq=1, colsample_bytree=0.9, n_jobs=8, verbose=-1)
STATION_LOOKUPS = ["hydro_stations_16.json", "hydro_stations_37.json", "hydro_stations_49.json",
                   "piezo_stations_16.json", "piezo_stations_49.json"]


# ---------- data ----------

def station_coords(code):
    """(lon, lat, name) of a station outside the 86 feature table, from the Hub'Eau lookups cached by src.regles."""
    for f in STATION_LOOKUPS:
        p = DATA / "regles" / "hubeau" / f
        if not p.exists():
            continue
        for s in json.loads(p.read_text()):
            if code in (s.get("code_station"), s.get("code_bss")):
                lon = s.get("longitude_station", s.get("x"))
                lat = s.get("latitude_station", s.get("y"))
                return lon, lat, s.get("libelle_station") or s.get("nom_commune")
    return None, None, None


def load_tables(dept, thr):
    """Feature table of the département + reference stations outside it (built with build_station, cached)."""
    table = pd.read_csv(DATA / "features" / f"stations_{dept}.csv", dtype={"station_id": str})
    meta = pd.read_csv(DATA / "features" / f"stations_{dept}_meta.csv", dtype={"station_id": str, "rain_station": str})
    meta["source"] = f"feature table {dept}"
    extra_path = OUT / "extra_stations.csv"
    refs = thr.groupby("station_code")["indicator_kind"].first()
    missing = [c for c in refs.index if c not in set(meta["station_id"])]
    report = []
    if extra_path.exists():
        extra = pd.read_csv(extra_path, dtype={"station_id": str})
        extra_meta = pd.read_csv(OUT / "extra_stations_meta.csv", dtype={"station_id": str, "rain_station": str})
    else:
        frames, rows = [], []
        for code in missing:
            lon, lat, name = station_coords(code)
            if lon is None:
                report.append(f"{code}: no coordinates in the cached Hub'Eau lookups, skipped")
                continue
            try:
                df = build_station(code, refs[code], lon, lat)
            except Exception as e:  # report and skip, never fill
                report.append(f"{code}: build_station failed ({e!r}), skipped")
                continue
            if df["value"].notna().sum() == 0:
                report.append(f"{code}: empty series, skipped")
                continue
            frames.append(df)
            rows.append({"station_id": code, "kind": refs[code], "name": name, "lon": lon, "lat": lat,
                         "rain_station": df.attrs["rain_station"], "rain_distance_km": df.attrs["rain_distance_km"],
                         "coverage": df.attrs["coverage"], "n_rows": len(df)})
        OUT.mkdir(parents=True, exist_ok=True)
        extra = pd.concat(frames, ignore_index=True)
        extra_meta = pd.DataFrame(rows)
        extra.to_csv(extra_path, index=False)
        extra_meta.to_csv(OUT / "extra_stations_meta.csv", index=False)
    extra_meta["source"] = "built with build_station (outside the département)"
    table = pd.concat([table, extra], ignore_index=True)
    meta = pd.concat([meta, extra_meta], ignore_index=True)
    table["date"] = pd.to_datetime(table["date"])
    table = table.sort_values(["station_id", "date"]).reset_index(drop=True)
    return table, meta, report


# ---------- normalisation and features ----------

def add_model_columns(df):
    """Normalised features and change targets (columns prefixed f_ and y_). Stats from dates <= 2021-12-31."""
    df = df.copy()
    piezo = df["kind"] == "piezo"
    df["nv"] = np.where(piezo, df["value"], np.log1p(df["value"].clip(lower=0)))  # piezo m NGF, flow log(1+l/s)
    train = df[df["date"] <= TRAIN_END]
    st = train.groupby("station_id")["nv"].agg(["mean", "std"]).rename(columns={"mean": "nv_mean", "std": "nv_std"})
    df = df.join(st, on="station_id")
    # change targets are scaled by the std for piezo only (flow changes are already relative, in log units)
    df["scale"] = np.where(piezo, df["nv_std"], 1.0)
    g = df.groupby("station_id")["nv"]
    df["f_z"] = (df["nv"] - df["nv_mean"]) / df["nv_std"]
    for k in (7, 14, 30):
        df[f"f_slope_{k}"] = (df["nv"] - g.shift(k)) / k / df["scale"]
    clim = df["value"] - df["anomaly"]
    df["f_anom"] = np.where(piezo, df["anomaly"], df["nv"] - np.log1p(clim.clip(lower=0))) / df["scale"]
    df["f_age"] = df["value_age_days"]
    for c in ("rain_7d", "rain_30d", "rain_60d", "cdi_class", "doy"):
        df[f"f_{c}"] = df[c]
    df["f_log_std"] = np.log(df["nv_std"])
    for h in HORIZONS:
        for kind_t, col in (("end", f"target_{h}"), ("min", f"target_min_{h}")):
            tv = np.where(piezo, df[col], np.log1p(df[col].clip(lower=0)))
            df[f"y_{kind_t}_{h}"] = (tv - df["nv"]) / df["scale"]
    return df


FEATS = ["f_z", "f_slope_7", "f_slope_14", "f_slope_30", "f_anom", "f_age", "f_rain_7d", "f_rain_30d",
         "f_rain_60d", "f_cdi_class", "f_doy", "f_log_std"]


def back_transform(nv, scale, change, piezo):
    """Normalised change -> value in the series unit (m NGF or l/s)."""
    x = nv + change * scale
    return np.where(piezo, x, np.expm1(x).clip(min=0))


def train_and_predict(df):
    """Fit 2 kinds x 3 horizons x 2 targets x 5 quantiles; predict every 2022 row. Quantiles sorted per row."""
    test = df[(df["date"] >= TEST_START) & (df["date"] <= TEST_END) & df["value"].notna()].copy()
    for kind in ("piezo", "flow"):
        k_all = df[df["kind"] == kind]
        k_test = test["kind"] == kind
        for h in HORIZONS:
            tr = k_all[(k_all["date"] <= TRAIN_END - pd.Timedelta(days=h)) & k_all["value"].notna()]
            for t in ("end", "min"):
                y = f"y_{t}_{h}"
                trt = tr[tr[y].notna()]
                preds = []
                for q in QUANTILES:
                    m = lgb.LGBMRegressor(objective="quantile", alpha=q, random_state=0, **LGB_PARAMS)
                    m.fit(trt[FEATS], trt[y])
                    preds.append(m.predict(test.loc[k_test, FEATS]))
                preds = np.sort(np.vstack(preds).T, axis=1)  # monotone quantiles
                sub = test.loc[k_test]
                for i, qn in enumerate(QN):
                    test.loc[k_test, f"{t}{h}_{qn}"] = back_transform(sub["nv"].values, sub["scale"].values,
                                                                      preds[:, i], kind == "piezo")
                print(f"  {kind} h={h} {t}: trained on {len(trt)} rows, predicted {int(k_test.sum())}")
    return test


def baselines(test):
    """Persistence (value stays) and linear trend (value + slope_14d x h; min over (t, t+h] of that line; flows >= 0)."""
    piezo = (test["kind"] == "piezo").values
    for h in HORIZONS:
        v, s = test["value"], test["slope_14d"]
        test[f"pers_end{h}"] = v
        test[f"pers_min{h}"] = v
        end = v + s * h
        first = v + s * 1
        tmin = np.minimum(first, end)
        test[f"trend_end{h}"] = np.where(piezo, end, end.clip(lower=0))
        test[f"trend_min{h}"] = np.where(piezo, tmin, tmin.clip(lower=0))
    return test


# ---------- thresholds per day ----------

def daily_thresholds(thr, offsets, days):
    """Internal threshold per (zone_code, station_id, level) and day; NaN out of period. Highest when several."""
    rows = []
    for r in thr.itertuples():
        off = offsets.get(r.station_code)
        v = T.to_internal(r.threshold_value, r.unit, r.indicator_kind, off)
        if v is None:
            continue
        for y in sorted({d.year for d in days}):
            a, b = T.period_bounds(r.period, y)
            rows.append({"zone_code": r.zone_code if isinstance(r.zone_code, str) else "",
                         "station_id": r.station_code, "level": r.level, "start": pd.Timestamp(a),
                         "end": pd.Timestamp(b), "thr": v})
    spans = pd.DataFrame(rows)
    out = []
    for key, g in spans.groupby(["zone_code", "station_id", "level"]):
        s = pd.Series(np.nan, index=days)
        for r in g.itertuples():
            m = (days >= r.start) & (days <= r.end)
            s[m] = np.fmax(s[m].values, r.thr)
        out.append(pd.DataFrame({"zone_code": key[0], "station_id": key[1], "level": key[2], "date": days,
                                 "thr_day": s.values}))
    d = pd.concat(out, ignore_index=True)
    for h in HORIZONS:  # highest threshold applying on any day of (t, t+h]
        d[f"thr_eff{h}"] = d.groupby(["zone_code", "station_id", "level"])["thr_day"].transform(
            lambda s: s.shift(-1)[::-1].rolling(h, min_periods=1).max()[::-1])
    return d


def station_probs(test, dthr):
    """P(target_min_h < effective threshold) per zone x station x level x date x h, for the model and baselines."""
    cols = ["station_id", "date", "kind", "value"] + [f"target_min_{h}" for h in HORIZONS] + \
           [f"min{h}_{q}" for h in HORIZONS for q in QN] + [f"pers_min{h}" for h in HORIZONS] + \
           [f"trend_min{h}" for h in HORIZONS]
    m = dthr.merge(test[cols], on=["station_id", "date"], how="inner")
    parts = []
    for h in HORIZONS:
        thr = m[f"thr_eff{h}"].values
        p = T.prob_below_vec(thr, QUANTILES, m[[f"min{h}_{q}" for q in QN]].values)
        part = m[["zone_code", "station_id", "kind", "level", "date", "value", "thr_day"]].copy()
        part["h"] = h
        part["thr"] = thr
        part["p_model"] = p
        part["p_pers"] = np.where(np.isnan(thr), np.nan, (m[f"pers_min{h}"].values < thr).astype(float))
        tr = m[f"trend_min{h}"].values
        part["p_trend"] = np.where(np.isnan(thr) | np.isnan(tr), np.nan, (tr < thr).astype(float))
        tgt = m[f"target_min_{h}"].values
        part["event"] = np.where(np.isnan(thr) | np.isnan(tgt), np.nan, (tgt < thr).astype(float))
        parts.append(part)
    return pd.concat(parts, ignore_index=True)


def zone_probs(sp):
    """P(zone >= level within h) = max over its reference stations and levels >= level (see thresholds.zone_level_probs)."""
    z = sp[sp["zone_code"] != ""]
    rank = {l: i for i, l in enumerate(T.LEVELS)}
    out = None
    for src in ("p_model", "p_trend", "p_pers"):
        w = z.pivot_table(index=["zone_code", "date", "h"], columns="level", values=src, aggfunc="max")
        w = w.reindex(columns=list(T.LEVELS))
        ge = pd.DataFrame(index=w.index)
        for l in T.LEVELS:
            ge[f"{src}_ge_{l}"] = w[[x for x in T.LEVELS if rank[x] >= rank[l]]].max(axis=1, skipna=True)
        out = ge if out is None else out.join(ge)
    return out.reset_index()


# ---------- real orders ----------

def zone_levels_daily(dept, days):
    """Real level in force per zone and day (max of the surface SUP and groundwater SOU levels). When orders overlap,
    the latest date_debut wins (per zone type)."""
    z = pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv", dtype=str)
    z["date_debut"] = pd.to_datetime(z["date_debut"])
    z["date_fin"] = pd.to_datetime(z["date_fin"])
    rows = []
    for (code, typ), g in z.groupby(["zone_code", "zone_type"]):
        g = g.sort_values("date_debut")
        for d in days:
            cur = g[(g["date_debut"] <= d) & (g["date_fin"] >= d)]
            if cur.empty:
                continue
            r = cur.iloc[-1]
            rows.append({"zone_code": code, "zone_type": typ, "date": d, "niveau": r["niveau"],
                         "arrete_id": r["arrete_id"], "numero": r["numero"], "date_debut": r["date_debut"].date(),
                         "date_fin": r["date_fin"].date(), "pdf": r["pdf"], "zone_nom": r["zone_nom"]})
    return pd.DataFrame(rows)


def overall_level(zl, codes, days):
    """Daily overall level rank per zone (0 = no order in force)."""
    zl = zl.assign(rank=zl["niveau"].map(T.LEVEL_RANK))
    w = zl.pivot_table(index="date", columns="zone_code", values="rank", aggfunc="max")
    return w.reindex(index=days, columns=codes).fillna(0).astype(int)


# ---------- metrics ----------

def mae(a, b):
    return float(np.nanmean(np.abs(a - b)))


def value_metrics(test):
    rows = []
    for kind in ("piezo", "flow"):
        k = test[test["kind"] == kind]
        piezo = kind == "piezo"
        for h in HORIZONS:
            for t, tcol in (("end", f"target_{h}"), ("min", f"target_min_{h}")):
                sub = k[k[tcol].notna() & k[f"trend_{t}{h}"].notna()]
                def norm(x):
                    return x / sub["nv_std"].values if piezo else np.log1p(np.clip(x, 0, None))
                truth = sub[tcol].values
                preds = {"model": sub[f"{t}{h}_q50"].values, "persistence": sub[f"pers_{t}{h}"].values,
                         "trend": sub[f"trend_{t}{h}"].values}
                unit = 1.0 if piezo else 1000.0  # native MAE in m (piezo) or m3/s (flow)
                r = {"kind": kind, "h": h, "target": "value at t+h" if t == "end" else "min over (t, t+h]",
                     "n": len(sub)}
                for name, p in preds.items():
                    r[f"mae_norm_{name}"] = round(mae(norm(p), norm(truth)), 4)
                    r[f"mae_native_{name}"] = round(mae(p / unit, truth / unit), 4)
                lo, hi = sub[f"{t}{h}_q05"].values, sub[f"{t}{h}_q95"].values
                r["coverage90"] = round(float(np.mean((truth >= lo) & (truth <= hi))), 3)
                rows.append(r)
    return pd.DataFrame(rows)


def crossing_metrics(sp):
    """Brier, recall and false-alarm ratio for threshold crossings within h, model vs baselines. Station level (each
    station's thresholds counted once), all rows and only 'new' crossings (value at t still above the threshold)."""
    s = sp.drop_duplicates(["station_id", "level", "date", "h", "thr"])
    s = s[s["event"].notna() & s["p_model"].notna() & s["p_trend"].notna()]
    rows = []
    for subset, mask in (("all", np.ones(len(s), bool)), ("new (above threshold at t)", (s["value"] >= s["thr"]).values)):
        for kind in ("piezo", "flow"):
            for h in HORIZONS:
                x = s[mask & (s["kind"] == kind).values & (s["h"] == h).values]
                if x.empty:
                    continue
                e = x["event"].values
                r = {"subset": subset, "kind": kind, "h": h, "n": len(x), "events": int(e.sum())}
                for name in ("model", "pers", "trend"):
                    p = x[f"p_{name}"].values
                    alarm = p >= P_ALARM
                    tp, fp = int((alarm & (e == 1)).sum()), int((alarm & (e == 0)).sum())
                    r[f"brier_{name}"] = round(float(np.mean((p - e) ** 2)), 4)
                    r[f"recall_{name}"] = round(tp / e.sum(), 3) if e.sum() else None
                    r[f"far_{name}"] = round(fp / (tp + fp), 3) if tp + fp else None
                rows.append(r)
    return pd.DataFrame(rows)


def lead_times(zp, lvl, sp, days):
    """For each 2022 escalation of a covered zone to alerte or worse (order start d, new level L):
    - lead_<src>_days: consecutive days, ending the day before d, on which P(zone >= L within 21 days) >= 0.5
      (0 = no warning the day before; 21 = warned for at least the whole 21 days); a warning that flickers on and off
      only counts from its last switch-on;
    - data_crossing / order_lag_days: start of the current run of days on which a station of the zone is below the
      threshold of L (or worse) in the data, and its lag to d (negative: the order came first; empty: no crossing
      within 14 days after d)."""
    inv = {v: k for k, v in T.LEVEL_RANK.items() if k is not None}
    zp21 = zp[zp["h"] == 21].set_index(["zone_code", "date"])
    daily = sp[(sp["h"] == 7) & (sp["zone_code"] != "")][["zone_code", "station_id", "level", "date", "value",
                                                             "thr_day"]]
    rank = {l: i + 1 for i, l in enumerate(T.LEVELS)}
    rows = []
    for code in sorted(zp["zone_code"].unique()):
        s = lvl[code]
        prev = s.shift(1).fillna(0)
        for d in s.index[(s >= 2) & (s > prev)]:
            L = inv[int(s[d])]
            win = pd.date_range(d - pd.Timedelta(days=21), d - pd.Timedelta(days=1))
            r = {"zone_code": code, "date_debut": d.date(), "from_level": inv[int(prev[d])], "level": L}
            notes = []
            for src, name in (("p_model", "model"), ("p_trend", "trend"), ("p_pers", "persistence")):
                vals = zp21[f"{src}_ge_{L}"].reindex([(code, x) for x in win]).values
                if np.isnan(vals).all():
                    r[f"lead_{name}_days"] = None
                    if name == "model":
                        notes.append(f"aucun seuil {L} applicable dans les 21 j avant (printemps : pas de crise)"
                                     if L == "crise" else f"aucun seuil {L} applicable")
                    continue
                run = 0
                for v in vals[::-1]:
                    if np.isnan(v) or v < P_ALARM:
                        break
                    run += 1
                r[f"lead_{name}_days"] = run
                if name == "model":
                    r["p_model_d-7"] = None if np.isnan(vals[14]) else round(float(vals[14]), 2)
                    r["p_model_d-1"] = None if np.isnan(vals[-1]) else round(float(vals[-1]), 2)
            dz = daily[(daily["zone_code"] == code) & daily["level"].map(lambda l: rank[l] >= rank[L])]
            below = dz.assign(b=dz["value"] < dz["thr_day"]).groupby("date")["b"].any().reindex(days)
            below = below.fillna(False).astype(bool)
            c = None
            if below.get(d, False):
                c = d
                while below.get(c - pd.Timedelta(days=1), False):
                    c -= pd.Timedelta(days=1)
            else:
                after = below[(below.index > d) & (below.index <= d + pd.Timedelta(days=14))]
                c = after.index[after.values][0] if after.any() else None
            r["data_crossing"] = c.date() if c is not None else None
            r["order_lag_days"] = int((d - c).days) if c is not None else None
            r["note"] = "; ".join(notes) if notes else ("début de saison (1er avril)" if d.strftime("%m-%d") == "04-01"
                                                         else "")
            rows.append(r)
    out = pd.DataFrame(rows)
    for c in ("lead_model_days", "lead_trend_days", "lead_persistence_days", "order_lag_days"):
        out[c] = out[c].astype("Int64")
    return out


def order_metrics(zp, lvl):
    """Zone forecasts scored against the REAL orders: event = the zone's order level reaches >= L at some day of
    (t, t+h]; alarm = P(zone >= L within h) >= 0.5. Only dates where the forecast exists (a threshold of L or worse
    applies in the window) and t + h <= 2022-12-31. 'new' = zone below L at t."""
    rows = []
    rank = {l: i + 1 for i, l in enumerate(T.LEVELS)}
    for h in HORIZONS:
        fut = lvl.shift(-1)[::-1].rolling(h, min_periods=h).max()[::-1]
        z = zp[zp["h"] == h]
        ev = fut.stack().rename("fut").reset_index().rename(columns={"level_0": "date"})
        cur = lvl.stack().rename("cur").reset_index().rename(columns={"level_0": "date"})
        m = z.merge(ev, on=["date", "zone_code"]).merge(cur, on=["date", "zone_code"])
        for L in ("alerte", "alerte_renforcee", "crise"):
            base = m[m[f"p_model_ge_{L}"].notna() & m["fut"].notna()]
            for subset, mk in (("all", np.ones(len(base), bool)), ("new (zone below the level at t)",
                                                                    (base["cur"] < rank[L]).values)):
                x = base[mk]
                if x.empty:
                    continue
                e = (x["fut"] >= rank[L]).astype(float).values
                r = {"subset": subset, "h": h, "level": L, "n_zone_days": len(x), "events": int(e.sum())}
                for src, name in (("p_model", "model"), ("p_pers", "pers"), ("p_trend", "trend")):
                    p = x[f"{src}_ge_{L}"].fillna(0).values
                    alarm = p >= P_ALARM
                    tp, fp = int((alarm & (e == 1)).sum()), int((alarm & (e == 0)).sum())
                    r[f"brier_{name}"] = round(float(np.mean((p - e) ** 2)), 4)
                    r[f"recall_{name}"] = round(tp / e.sum(), 3) if e.sum() else None
                    r[f"far_{name}"] = round(fp / (tp + fp), 3) if tp + fp else None
                rows.append(r)
    return pd.DataFrame(rows)


# ---------- doc ----------

def md_table(df):
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in df.itertuples(index=False):
        lines.append("| " + " | ".join("—" if (v is None or v is pd.NA or (isinstance(v, float) and np.isnan(v)))
                                       else str(v) for v in r) + " |")
    return "\n".join(lines)


def write_doc(ctx):
    vm, cm, lt, st, zones_cov = ctx["vm"], ctx["cm"], ctx["lt"], ctx["stations"], ctx["zones_cov"]
    vm_show = vm[["kind", "h", "target", "n", "mae_norm_model", "mae_norm_persistence", "mae_norm_trend",
                  "mae_native_model", "mae_native_persistence", "mae_native_trend", "coverage90"]]
    cm_show = cm[["subset", "kind", "h", "n", "events", "brier_model", "brier_pers", "brier_trend", "recall_model",
                  "recall_pers", "recall_trend", "far_model", "far_pers", "far_trend"]]
    lt_show = lt.copy()
    om_show = ctx["om"]
    st_show = st[["station_id", "kind", "name", "display_unit", "offset_m", "zones", "has_data_2022",
                  "rain_distance_km", "source"]]
    beat = ctx["verdict"]
    text = f"""# Prévision de franchissement des seuils — validation 2022 (Vienne, 86)

Généré par `python -m src.forecast.model 86` le {date.today()} (ne pas éditer à la main). Sorties : `data/forecast/`.
Le calcul est fait par notre code (LightGBM), jamais par le LLM ; le LLM ne fait que lire et expliquer ces chiffres.

## Verdict

{beat}

## Méthode

- **Stations** : les {len(st)} stations de référence des arrêtés-cadres 2022 (rôle `reference`, code Hub'Eau connu ; cadre 30005 retiré, copie de 29791). Séries Hub'Eau : piézométrie `niveau_nappe_eau` (m NGF), hydrométrie QmnJ (l/s).
- **Modèle** : par horizon h ∈ {{7, 14, 21}} jours et par type (piézo, débit), régression quantile LightGBM (q05, q25, q50, q75, q95), entraînée sur toutes les stations du type (66 stations de la table + {ctx['n_extra']} hors 86). Cibles : variation jusqu'au **minimum sur (t, t+h]** (franchissement) et jusqu'à la **valeur en t+h** (trajectoire centrale). Normalisation par station : piézo en écarts-types 2010-2021 ; débit en log(1 + l/s). Variables : valeur normalisée, pentes 7/14/30 j, anomalie / climatologie 2010-2021, pluie 7/30/60 j, classe CDI (EDO), jour de l'année, ancienneté de la mesure, échelle de la station. Paramètres fixés a priori ({LGB_PARAMS['n_estimators']} arbres, taux 0,05, 31 feuilles), **aucun réglage sur 2022**. Quantiles triés par ligne (monotones).
- **Apprentissage / test** : apprentissage sur les dates dont la cible tombe au plus tard le 31/12/2021 ; test sur toutes les dates de prévision de 2022.
- **Probabilité de franchissement** dans h jours = P(minimum sur (t, t+h] < seuil), lue sur la fonction de répartition interpolée linéairement entre les quantiles prédits ; sous q05 → 0, au-dessus de q95 → 1, puis **bornée à [0,02 ; 0,98]** (le modèle ne dit jamais « impossible » ni « certain »).
- **Seuil retenu pour une fenêtre (t, t+h]** : le plus haut seuil du niveau applicable un jour quelconque de la fenêtre (conservateur au passage printemps → été) ; aucun seuil si aucune période ne couvre la fenêtre. Quand un niveau a deux seuils le même jour (DCR1/DCR2, DCR Riv/DCR Np), le plus haut (franchi en premier) est retenu.
- **Périodes** : printemps DDT 86 = 1er avril → 3e dimanche de juin inclus (19/06/2022) ; été = lendemain (20/06/2022) → 31 octobre ; « 1er avril au 31 octobre » tel quel ; Cogest'Eau : printemps 1er avril → 31 mai, étiage 1er juin → 31 octobre (résolution journalière : le 1er juin, majoritairement après 8 h, est compté en étiage) ; Vindelle alerte printemps 7 m3/s du 01/04 au 15/05 puis 4,5 m3/s du 16/05 au 31/05. Hors période : aucun seuil ne s'applique (pas de probabilité).
- **Unités** : débits convertis en l/s (m3/s × 1000, m3/h ÷ 3,6). Seuils piézométriques en profondeur (m, négatifs = −profondeur_nappe) convertis **en m NGF** : seuil NGF = offset + seuil, avec offset = médiane de (niveau_nappe_eau + profondeur_nappe) de la série Hub'Eau de la station (cote du repère). Doué-la-Fontaine est déjà en m NGF. L'API renvoie tout dans l'unité du seuil (m3/s ; m de profondeur négatifs ; m NGF).
- **Zone** : P(zone ≥ niveau dans h jours) = **max** sur ses stations de référence et sur les niveaux ≥ ce niveau de la probabilité de franchissement. Niveau le plus probable = argmax de P(exactement ce niveau). La règle de persistance des arrêtés (« pendant deux jours consécutifs », art. 5.1 ; Cogest'Eau : début de période hebdomadaire en étiage) est **ignorée** dans la probabilité : on prévoit le franchissement, pas la décision.
- **Bases de comparaison** : persistance (la valeur ne bouge pas) et tendance linéaire (valeur + pente 14 j × h ; minimum de la droite sur (t, t+h] ; débits ≥ 0). Elles donnent des probabilités 0/1.
- **Hypothèse de démo** : la mesure du jour t est supposée disponible le jour t (le délai de publication réel Hub'Eau de 1 à 2 jours est ignoré).

## Erreurs sur les valeurs (2022, toutes stations du type)

MAE normalisée : piézo en écarts-types de la station, débit en log(1 + l/s). MAE native : piézo en m, débit en m3/s (dominée par les grandes rivières). `coverage90` = part des valeurs réelles dans l'intervalle q05-q95 du modèle (90 % attendu). Lignes où les trois prévisions existent (la tendance demande une valeur 14 jours avant).

{md_table(vm_show)}

## Franchissement des seuils dans h jours (2022, stations de référence)

Chaque ligne = station × niveau × date × horizon avec un seuil applicable. `events` = franchissements réels. Alerte = P ≥ 0,5. Rappel = part des franchissements annoncés ; FAR (false-alarm ratio) = part des alertes qui ne se réalisent pas. `new` = seulement les cas où la valeur en t est encore au-dessus du seuil (le cas difficile : la persistance n'y annonce jamais rien).

{md_table(cm_show)}

## Avance sur les arrêtés réels (montées de zone à alerte ou plus, 2022)

Niveau réel d'une zone = max des niveaux eaux superficielles (SUP) et souterraines (SOU) en vigueur ; en cas de chevauchement, l'arrêté au `date_debut` le plus récent l'emporte. `lead_*_days` = nombre de jours consécutifs, jusqu'à la veille de l'arrêté, où P(zone ≥ niveau dans 21 j) ≥ 0,5 (0 = pas d'alerte la veille ; 21 = alerte tenue au moins 21 jours ; une alerte qui clignote ne compte que depuis son dernier allumage ; vide = aucun seuil de ce niveau applicable). `p_model_d-7` / `p_model_d-1` = probabilité du modèle 7 jours et 1 jour avant. `data_crossing` = début du franchissement en cours dans les données (une station de la zone sous le seuil du niveau ou pire) ; `order_lag_days` = jours entre ce franchissement et l'arrêté (négatif : l'arrêté précède le franchissement dans nos données ; vide : pas de franchissement à la date de l'arrêté ni dans les 14 jours après — l'arrêté repose alors sur autre chose : point nodal, autre indicateur, comité).

{md_table(lt_show)}

Résumé : {ctx['lead_summary']}

## Contre les arrêtés réels, jour par jour (zones couvertes, 2022)

Pour chaque zone couverte et chaque date t : événement = le niveau réel de la zone atteint ≥ niveau un jour de (t, t+h] ; alerte = P(zone ≥ niveau dans h) ≥ 0,5. Persistance et tendance : la même règle de zone (max sur les stations) appliquée à leurs probabilités 0/1. `new` = la zone est sous ce niveau en t. Attention : les arrêtés suivent aussi les points nodaux, d'autres indicateurs et les comités, que le modèle ne voit pas.

{md_table(om_show)}

## Couverture

- Stations de référence : {ctx['n_ref']} codes Hub'Eau dans les arrêtés-cadres ; {ctx['n_ref_ok']} avec données 2022 et seuils exploitables ; {ctx['n_ref_zone']} rattachées à au moins une zone VigiEau.
- Zones : {zones_cov}
- Stations hors 86 construites avec `build_station` (pluie de la station Météo-France 86 la plus proche) : {ctx['extra_report']}
- Non couvert : les 7 secteurs de la Dive du Nord (non nommés dans l'arrêté-cadre, voir `docs/seuils_86.md`) ; les points nodaux SDAGE (DSA/DCR, `role = nodal`) ne sont pas utilisés ; Sarzec, source de La Douce, lavoir des Roches-Prémaries, Bréjeuille (pas de station Hub'Eau) ; Pouançay, Cuhon 1 et 2, Doué et les piézomètres de l'infra-Toarcien sont prévus mais sans zone VigiEau 2022.
- Repère piézométrique : l'offset Hub'Eau est supposé être le repère de l'arrêté (non garanti, voir `docs/seuils_86.md`).

{md_table(st_show)}
"""
    DOC.write_text(text)


# ---------- main ----------

def run(dept="86"):
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    thr = T.load_reference_thresholds(DATA / "regles" / f"seuils_{dept}.csv")
    table, meta, extra_report = load_tables(dept, thr)
    print(f"table: {table['station_id'].nunique()} stations, {len(table)} rows ({time.time() - t0:.0f} s)")

    # stations: offsets, display units, zones
    ref_codes = sorted(thr["station_code"].unique())
    offsets, st_rows = {}, []
    for code in ref_codes:
        rows = thr[thr["station_code"] == code]
        kind = rows["indicator_kind"].iloc[0]
        off, spread = T.piezo_offset(code) if kind == "piezo" else (None, None)
        if off is not None:
            offsets[code] = off
        unit = rows["unit"].mode().iloc[0]
        m = meta[meta["station_id"] == code]
        v22 = table[(table["station_id"] == code) & (table["date"] >= TEST_START)]["value"]
        st_rows.append({"station_id": code, "kind": kind, "name": rows["station_name_in_text"].iloc[0],
                        "hubeau_name": m["name"].iloc[0] if len(m) else None, "display_unit": unit,
                        "offset_m": off, "offset_spread_m": spread,
                        "zones": ";".join(sorted(rows["zone_code"].dropna().unique())),
                        "has_data_2022": bool(v22.notna().sum() > 0),
                        "rain_distance_km": m["rain_distance_km"].iloc[0] if len(m) else None,
                        "source": m["source"].iloc[0] if len(m) else "not built"})
    stations = pd.DataFrame(st_rows)
    stations.to_csv(OUT / "stations.csv", index=False)

    df = add_model_columns(table)
    test = train_and_predict(df)
    test = baselines(test)
    print(f"trained 60 models ({time.time() - t0:.0f} s)")

    days = pd.date_range(TEST_START, TEST_END + pd.Timedelta(days=max(HORIZONS)))
    dthr = daily_thresholds(thr, offsets, days)
    sp = station_probs(test, dthr)
    zp = zone_probs(sp)
    codes = sorted(pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv", dtype=str)["zone_code"].unique())
    year_days = pd.date_range(TEST_START, TEST_END)
    zl = zone_levels_daily(dept, year_days)
    lvl = overall_level(zl, codes, year_days)
    vm, cm = value_metrics(test), crossing_metrics(sp)
    lt = lead_times(zp, lvl, sp, year_days)

    # outputs for the API
    keep = ["station_id", "kind", "date", "value", "value_age_days", "slope_7d", "slope_14d", "nv_std"] + \
           [f"{t}{h}_{q}" for h in HORIZONS for t in ("end", "min") for q in QN] + \
           [f"target_{h}" for h in HORIZONS] + [f"target_min_{h}" for h in HORIZONS]
    test[test["station_id"].isin(ref_codes)][keep].to_csv(OUT / "station_predictions_2022.csv", index=False)
    hist = table[table["station_id"].isin(ref_codes) & (table["date"] >= pd.Timestamp("2021-08-01"))]
    hist[["station_id", "kind", "date", "value", "value_age_days"]].to_csv(OUT / "station_values.csv", index=False)
    sp.to_csv(OUT / "station_probs_2022.csv", index=False)
    zp.to_csv(OUT / "zone_forecast_2022.csv", index=False)
    zl.to_csv(OUT / "zone_levels_2022_daily.csv", index=False)
    dthr[["zone_code", "station_id", "level", "date", "thr_day"]].dropna().to_csv(OUT / "thresholds_daily_2022.csv",
                                                                                  index=False)
    lt.to_csv(OUT / "lead_times.csv", index=False)

    om = order_metrics(zp, lvl)

    # verdict, computed from the tables (not written by hand)
    def wins(sub, a, b):
        return int((sub[a] < sub[b]).sum())
    mn = vm[vm["target"] == "min over (t, t+h]"]
    en = vm[vm["target"] == "value at t+h"]
    new = cm[cm["subset"].str.startswith("new")]
    allc = cm[cm["subset"] == "all"]
    om_new = om[om["subset"].str.startswith("new")]
    verdict = (
        f"- Minimum sur h jours (ce qui décide d'un franchissement), MAE normalisée : le modèle bat la persistance dans "
        f"{wins(mn, 'mae_norm_model', 'mae_norm_persistence')}/{len(mn)} cas (type × horizon) et la tendance dans "
        f"{wins(mn, 'mae_norm_model', 'mae_norm_trend')}/{len(mn)}.\n"
        f"- Valeur en t+h (trajectoire centrale affichée), MAE normalisée : le modèle bat la persistance dans "
        f"{wins(en, 'mae_norm_model', 'mae_norm_persistence')}/{len(en)} cas seulement et la tendance dans "
        f"{wins(en, 'mae_norm_model', 'mae_norm_trend')}/{len(en)} ; là où il perd contre la persistance, la "
        f"trajectoire centrale n'apporte rien de plus que « la valeur reste ».\n"
        f"- Franchissements par station (Brier, toutes lignes) : le modèle bat la persistance dans "
        f"{wins(allc, 'brier_model', 'brier_pers')}/{len(allc)} cas et la tendance dans "
        f"{wins(allc, 'brier_model', 'brier_trend')}/{len(allc)} ; nouveaux franchissements : "
        f"{wins(new, 'brier_model', 'brier_pers')}/{len(new)} et {wins(new, 'brier_model', 'brier_trend')}/{len(new)}. "
        f"Rappel sur les nouveaux franchissements : {new['recall_model'].min():.2f} à {new['recall_model'].max():.2f} "
        f"(la moitié environ des franchissements nouveaux sont manqués à P ≥ 0,5).\n"
        f"- Contre les arrêtés réels (zone, nouveaux passages) : le modèle bat la persistance en Brier dans "
        f"{wins(om_new, 'brier_model', 'brier_pers')}/{len(om_new)} cas (horizon × niveau) et la tendance dans "
        f"{wins(om_new, 'brier_model', 'brier_trend')}/{len(om_new)}.\n"
        f"- Intervalle 90 % trop étroit en 2022 : couverture {vm['coverage90'].min():.2f} à "
        f"{vm['coverage90'].max():.2f} (90 % attendu) ; 2022 est une année extrême, hors de ce que 2010-2021 a montré. "
        f"Les probabilités sont donc trop sûres d'elles.")
    ok_lt = lt[lt["lead_model_days"].notna()]
    lead_summary = (
        f"{len(lt)} montées à alerte ou plus dans les 20 zones couvertes, dont {len(lt) - len(ok_lt)} sans seuil "
        f"applicable pour ce niveau (crise au printemps). Sur les {len(ok_lt)} autres, la veille de l'arrêté le modèle "
        f"donnait P ≥ 0,5 pour {int((ok_lt['lead_model_days'] > 0).sum())} (avance tenue médiane "
        f"{ok_lt['lead_model_days'].median():.0f} j, ≥ 7 j pour {int((ok_lt['lead_model_days'] >= 7).sum())}), "
        f"la tendance pour {int((ok_lt['lead_trend_days'] > 0).sum())} (médiane {ok_lt['lead_trend_days'].median():.0f} j), "
        f"la persistance pour {int((ok_lt['lead_persistence_days'] > 0).sum())} "
        f"(médiane {ok_lt['lead_persistence_days'].median():.0f} j). Délai entre le franchissement visible dans les "
        f"données et l'arrêté (`order_lag_days`, quand il existe) : médiane {lt['order_lag_days'].median():.0f} j ; "
        f"une avance du modèle plus longue que ce délai est de l'anticipation, le reste est la lecture des seuils "
        f"avant le comité.")
    covered = sorted(thr["zone_code"].dropna().unique())
    ctx = {"vm": vm, "cm": cm, "om": om, "lt": lt, "stations": stations, "verdict": verdict, "lead_summary": lead_summary,
           "n_extra": len(meta[meta["source"].str.startswith("built")]),
           "n_ref": len(ref_codes),
           "n_ref_ok": int((stations["has_data_2022"] & (stations["kind"].eq("flow") | stations["offset_m"].notna()
                                                         | stations["display_unit"].eq("m NGF"))).sum()),
           "n_ref_zone": int((stations["zones"] != "").sum()),
           "zones_cov": f"{len(covered)}/{len(codes)} zones avec seuils et stations ({', '.join(covered)}).",
           "extra_report": "; ".join(
               f"{r.station_id} ({r.name}, pluie à {r.rain_distance_km} km)" for r in
               meta[meta["source"].str.startswith("built")].itertuples()) + (
               ("; échecs : " + "; ".join(extra_report)) if extra_report else "")}
    om.to_csv(OUT / "order_metrics.csv", index=False)
    metrics = {"value_metrics": vm.to_dict("records"), "crossing_metrics": cm.to_dict("records"),
               "order_metrics": om.to_dict("records"),
               "verdict": verdict, "lead_summary": lead_summary, "generated": str(date.today()),
               "quantiles": QUANTILES, "p_clip": T.P_CLIP, "lgb_params": LGB_PARAMS}
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=1, default=str, ensure_ascii=False))
    write_doc(ctx)
    print(verdict)
    print(lead_summary)
    print(f"done in {time.time() - t0:.0f} s -> {OUT}, {DOC}")


if __name__ == "__main__":
    for d in sys.argv[1:] or ["86"]:
        if d != "86":
            raise SystemExit("only 86 has framework-order thresholds (data/regles/seuils_86.csv)")
        run(d)
