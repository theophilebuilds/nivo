"""Daily feature-and-target table per groundwater (piezo) or river-flow (flow) station, 2010-01-01 -> 2022-12-31.

One row per station x day. Features at date t only use data <= t (except the anomaly climatology, which is fixed on
2010-2021 and never sees 2022, the validation year). Targets look ahead: the real value at t+7/14/21 and the minimum
real value over (t, t+h]. Gaps stay NaN: values are forward-filled at most 7 days (piezo) or 3 days (flow), nothing
else is filled.

Sources: Hub'Eau piezometry (niveau_nappe_eau, m NGF) and hydrometry (QmnJ, l/s), Météo-France daily rain (RR, mm),
EDO Combined Drought Indicator (class per dekad, from 2012).

Run: python -m src.forecast.features 86
Writes data/features/stations_<d>.csv and data/features/stations_<d>_meta.csv.
"""

import sys
import time
from functools import lru_cache

import numpy as np
import pandas as pd

from src.collecte import edo, hubeau_hydrometrie, hubeau_piezometrie
from src.collecte.common import DATA

START, END = pd.Timestamp("2010-01-01"), pd.Timestamp("2022-12-31")
CLIM_END = pd.Timestamp("2021-12-31")  # climatology years: 2010-2021 only (2022 is the validation year)
FFILL_LIMIT = {"piezo": 7, "flow": 3}  # days a measurement is carried forward before the value becomes NaN
SLOPES = (7, 14, 30)
RAIN_WINDOWS = (7, 30, 60)
HORIZONS = (7, 14, 21)
CLIM_HALF_WINDOW = 7  # same day of year +/- 7 days
RAIN_MIN_COVERAGE = 0.9  # share of days with RR, required in each year
CDI_DELAY_DAYS = 10  # EDO publication delay: a dekad's CDI is used only from 10 days after the dekad ends
OUT = DATA / "features"
COLUMNS = (["station_id", "kind", "date", "value", "value_age_days"] + [f"slope_{k}d" for k in SLOPES]
           + ["anomaly"] + [f"rain_{k}d" for k in RAIN_WINDOWS] + ["cdi_class", "doy"]
           + [f"target_{h}" for h in HORIZONS] + [f"target_min_{h}" for h in HORIZONS])


def days():
    return pd.date_range(START, END, freq="D")


# ---------- loading ----------

def load_series(station_id, kind):
    """Real measurements of one station as a daily Series on START..END (NaN where there is no measurement)."""
    if kind == "piezo":
        df, dcol, vcol = hubeau_piezometrie.series(station_id), "date_mesure", "niveau_nappe_eau"
    elif kind == "flow":
        df, dcol, vcol = hubeau_hydrometrie.daily_flow(station_id), "date_obs_elab", "resultat_obs_elab"
    else:
        raise ValueError(f"kind must be piezo or flow, not {kind!r}")
    if df.empty:
        return pd.Series(np.nan, index=days(), name="raw")
    s = pd.Series(pd.to_numeric(df[vcol], errors="coerce").values, index=pd.to_datetime(df[dcol].str[:10]))
    s = s.dropna().groupby(level=0).mean()  # one value per day (mean if a day is reported twice)
    return s.reindex(days()).rename("raw")


@lru_cache(maxsize=None)
def _rain_86():
    return load_rain(DATA / "meteofrance" / "quot" / "quot_86_2010_2022.csv")


def load_rain(path):
    """Météo-France daily file -> NUM_POSTE, NOM_USUEL, LAT, LON, date, RR."""
    df = pd.read_csv(path, usecols=["NUM_POSTE", "NOM_USUEL", "LAT", "LON", "AAAAMMJJ", "RR"],
                     dtype={"AAAAMMJJ": str, "NUM_POSTE": str})
    df["date"] = pd.to_datetime(df["AAAAMMJJ"], format="%Y%m%d")
    return df.drop(columns="AAAAMMJJ")


def haversine_km(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def nearest_rain(lon, lat, rain_df):
    """Nearest rain station with RR on >= 90 % of days in EACH year START..END (so the 2022 validation year is covered).

    Returns (num_poste, distance_km, daily RR Series); (None, None, all-NaN) if no station passes.
    """
    r = rain_df[(rain_df["date"] >= START) & (rain_df["date"] <= END) & rain_df["RR"].notna()]
    per_year = r.groupby(["NUM_POSTE", r["date"].dt.year])["date"].nunique().unstack()
    years = range(START.year, END.year + 1)
    n_days = pd.Series({y: 366 if pd.Timestamp(f"{y}-12-31").day_of_year == 366 else 365 for y in years})
    cov = per_year.reindex(columns=list(years)).fillna(0).div(n_days, axis=1)  # a year with no row counts as 0 %
    ok = cov.index[(cov >= RAIN_MIN_COVERAGE).all(axis=1)]
    if len(ok) == 0:
        return None, None, pd.Series(np.nan, index=days())
    pos = rain_df[rain_df["NUM_POSTE"].isin(ok)].groupby("NUM_POSTE")[["LON", "LAT"]].first()
    dist = haversine_km(lon, lat, pos["LON"].values, pos["LAT"].values)
    best = pos.index[int(np.argmin(dist))]
    rr = r[r["NUM_POSTE"] == best].groupby("date")["RR"].mean().reindex(days())
    return best, round(float(np.min(dist)), 2), rr


def dekad_start(d):
    """First day of the dekad (1st, 11th or 21st of the month) containing each date of a DatetimeIndex."""
    day = np.select([d.day <= 10, d.day <= 20], [1, 11], 21)
    return pd.DatetimeIndex(pd.to_datetime({"year": d.year, "month": d.month, "day": day}))


def previous_dekad(s):
    """Start of the dekad before each dekad start in s (21st of the previous month for a 1st)."""
    prev_month = s - pd.offsets.MonthBegin(1)
    return pd.DatetimeIndex(np.where(s.day == 1, prev_month + pd.Timedelta(days=20),
                                     s - pd.Timedelta(days=10)))


def cdi_source_dekad(d):
    """Start of the dekad whose CDI is usable at each date t: the latest complete dekad that ended at least
    CDI_DELAY_DAYS before t (dekad end + publication delay <= t), never the dekad containing t."""
    u = d - pd.Timedelta(days=CDI_DELAY_DAYS)  # the dekad must end on or before u
    return previous_dekad(dekad_start(u + pd.Timedelta(days=1)))


def dekad_end(s):
    """Last day of each dekad starting at s."""
    return pd.DatetimeIndex(np.where(s.day == 21, s + pd.offsets.MonthEnd(0), s + pd.Timedelta(days=9)))


def cdi_daily(lon, lat):
    """EDO CDI class usable at each day (see cdi_source_dekad); NaN before 2012 data is available and where EDO has
    no data."""
    cdi = edo.cdi_at(lon, lat).set_index("dekad_start")["cdi_class"]
    d = days()
    return pd.Series(cdi.reindex(cdi_source_dekad(d)).values, index=d)


# ---------- features (pure: no I/O, testable) ----------

def climatology(raw):
    """Median real value per day of year (1-366), over a +/-7-day window, 2010-2021 only."""
    train = raw[(raw.index <= CLIM_END)].dropna()
    if train.empty:
        return pd.Series(np.nan, index=range(1, 367))
    doy = train.index.day_of_year.values
    parts = [pd.Series(train.values, index=(doy - 1 + k) % 366 + 1)
             for k in range(-CLIM_HALF_WINDOW, CLIM_HALF_WINDOW + 1)]
    return pd.concat(parts).groupby(level=0).median().reindex(range(1, 367))


def make_features(raw, kind, rain=None, cdi=None):
    """Features and targets from a daily Series of real measurements (NaN = no measurement).

    raw, rain (daily RR mm) and cdi (daily class) share the same daily DatetimeIndex. Returns a DataFrame indexed by
    date with every column of COLUMNS except station_id and kind.
    """
    idx = raw.index
    out = pd.DataFrame(index=idx)
    limit = FFILL_LIMIT[kind]
    value = raw.ffill(limit=limit)
    out["value"] = value
    last_real = pd.Series(idx.where(raw.notna()), index=idx).ffill()
    out["value_age_days"] = (pd.Series(idx, index=idx) - last_real).dt.days
    for k in SLOPES:
        out[f"slope_{k}d"] = (value - value.shift(k)) / k  # per day, from values at t and t-k only
    clim = climatology(raw)
    out["anomaly"] = value - clim.reindex(idx.day_of_year).values
    rain = pd.Series(np.nan, index=idx) if rain is None else rain.reindex(idx)
    for k in RAIN_WINDOWS:
        out[f"rain_{k}d"] = rain.rolling(k, min_periods=k).sum()  # NaN if any day of the window is missing
    out["cdi_class"] = np.nan if cdi is None else cdi.reindex(idx).values
    out["doy"] = idx.day_of_year
    for h in HORIZONS:
        out[f"target_{h}"] = raw.shift(-h)
        # min over (t, t+h]: real values only, NaN if none; NaN when t+h runs past the end of the data
        fut = raw.shift(-1)[::-1].rolling(h, min_periods=1).min()[::-1]
        fut[idx > idx[-1] - pd.Timedelta(days=h)] = np.nan
        out[f"target_min_{h}"] = fut
    return out


# ---------- one station ----------

def build_station(station_id, kind, lon, lat, rain_df=None):
    """All rows of one station (any station in France: pass rain_df for stations outside the 86 rain file).

    The rain station used is in result.attrs: rain_station, rain_distance_km.
    """
    raw = load_series(station_id, kind)
    rain_df = _rain_86() if rain_df is None else rain_df
    rain_station, rain_km, rr = nearest_rain(lon, lat, rain_df)
    feats = make_features(raw, kind, rain=rr, cdi=cdi_daily(lon, lat))
    feats.insert(0, "date", feats.index.strftime("%Y-%m-%d"))
    feats.insert(0, "kind", kind)
    feats.insert(0, "station_id", station_id)
    df = feats[COLUMNS].reset_index(drop=True)
    df.attrs.update(rain_station=rain_station, rain_distance_km=rain_km,
                    coverage=round(float(raw.notna().mean()), 3))
    return df


def stations(dept):
    """Piezometers and flow stations of the département with data; also the list of those dropped and why."""
    piezo = pd.read_csv(DATA / "hubeau" / "piezometrie" / f"summary_{dept}.csv")
    flow = pd.read_csv(DATA / "hubeau" / "hydrometrie" / f"summary_{dept}.csv", dtype={"code_station": str})
    keep, dropped = [], []
    for r in piezo.itertuples():
        (keep if r.n_days > 0 else dropped).append(
            {"station_id": r.code_bss, "kind": "piezo", "name": r.commune, "lon": r.x, "lat": r.y,
             "why": "no measurement 2010-2022"})
    for r in flow.itertuples():
        (keep if r.n_days > 0 else dropped).append(
            {"station_id": r.code_station, "kind": "flow", "name": r.libelle, "lon": r.lon, "lat": r.lat,
             "why": "no QmnJ data 2010-2022 (n_days = 0)"})
    return keep, dropped


def run(dept):
    t0 = time.time()
    keep, dropped = stations(dept)
    frames, meta = [], []
    for s in keep:
        df = build_station(s["station_id"], s["kind"], s["lon"], s["lat"])
        if df["value"].notna().sum() == 0:
            dropped.append({**s, "why": "series empty after loading"})
            continue
        frames.append(df)
        meta.append({"station_id": s["station_id"], "kind": s["kind"], "name": s["name"], "lon": s["lon"],
                     "lat": s["lat"], "rain_station": df.attrs["rain_station"],
                     "rain_distance_km": df.attrs["rain_distance_km"], "coverage": df.attrs["coverage"],
                     "n_rows": len(df)})
    table = pd.concat(frames, ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    table.to_csv(OUT / f"stations_{dept}.csv", index=False)
    pd.DataFrame(meta).to_csv(OUT / f"stations_{dept}_meta.csv", index=False)
    kinds = pd.DataFrame(meta)["kind"].value_counts().to_dict()
    print(f"[{dept}] {len(meta)} stations ({kinds}), {len(table)} rows -> {OUT / f'stations_{dept}.csv'}")
    for d in dropped:
        print(f"  dropped {d['kind']} {d['station_id']} ({d['name']}): {d['why']}")
    print("NaN share per column:")
    print(table.isna().mean().round(3).to_string())
    print(f"run time {time.time() - t0:.1f} s")
    return table


if __name__ == "__main__":
    for d in sys.argv[1:] or ["86"]:
        run(d)
