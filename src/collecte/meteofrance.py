"""Météo-France open data (meteo.data.gouv.fr, on data.gouv.fr):
- daily station data per département (rain RR, temperatures), 1950-2024 file, kept for 2010-2022;
- SIM2 daily 8 km grid for 2022 (soil wetness index SWI, rain, ETP), national file filtered to the département's box.

Run: python -m src.collecte.meteofrance 79 86 17
"""

import json

import pandas as pd
from pyproj import Transformer

from src.collecte.common import DATA, depts_from_argv, download, get

QUOT = "https://www.data.gouv.fr/api/1/datasets/donnees-climatologiques-de-base-quotidiennes/"
SIM = "https://www.data.gouv.fr/api/1/datasets/donnees-changement-climatique-sim-quotidienne/"
OUT = DATA / "meteofrance"
SIM_YEARS = [2022]  # 136 MB per year; add years for model training


def resources(dataset, cache_name):
    p = OUT / cache_name
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(get(dataset).text)
    return {r["title"].strip(): r["url"] for r in json.loads(p.read_text())["resources"]}


def stations_daily(dept):
    res = resources(QUOT, "quot_meta.json")
    title = next(t for t in res if t.startswith(f"QUOT_departement_{dept}_periode_1950-") and t.endswith("RR-T-Vent"))
    raw = download(res[title], OUT / "quot" / res[title].rsplit("/", 1)[1])
    out = OUT / "quot" / f"quot_{dept}_2010_2022.csv"
    if not out.exists():
        df = pd.read_csv(raw, sep=";", dtype={"NUM_POSTE": str, "AAAAMMJJ": str}, low_memory=False)
        df = df[(df.AAAAMMJJ >= "20100101") & (df.AAAAMMJJ <= "20221231")]
        df.to_csv(out, index=False)
    df = pd.read_csv(out, dtype={"NUM_POSTE": str, "AAAAMMJJ": str}, low_memory=False)
    rr = df[df.RR.notna()].groupby("NUM_POSTE").AAAAMMJJ.count()
    full = rr[rr >= 0.9 * 4748]
    print(f"[{dept}] Météo-France: {df.NUM_POSTE.nunique()} stations 2010-2022, {len(full)} with rain on >=90% of days")
    return df


def sim2(dept, stations_df):
    res = resources(SIM, "sim_meta.json")
    to_l2e = Transformer.from_crs("EPSG:4326", "EPSG:27572", always_xy=True)
    lon_min, lon_max = stations_df.LON.min(), stations_df.LON.max()
    lat_min, lat_max = stations_df.LAT.min(), stations_df.LAT.max()
    x0, y0 = to_l2e.transform(lon_min, lat_min)
    x1, y1 = to_l2e.transform(lon_max, lat_max)
    for y in SIM_YEARS:
        out = OUT / "sim2" / f"sim2_{dept}_{y}.csv"
        if out.exists():
            continue
        url = res[f"QUOT_SIM2_{y}"]
        raw = download(url, OUT / "sim2" / url.rsplit("/", 1)[1])
        df = pd.read_csv(raw, sep=";")
        # LAMBX / LAMBY are in hectometres (Lambert II étendu)
        sel = df[(df.LAMBX * 100).between(min(x0, x1), max(x0, x1)) & (df.LAMBY * 100).between(min(y0, y1), max(y0, y1))]
        sel.to_csv(out, index=False)
        print(f"[{dept}] SIM2 {y}: {sel[['LAMBX', 'LAMBY']].drop_duplicates().shape[0]} grid cells in the box, "
              f"{len(sel)} rows, soil wetness column SWI present: {'SWI' in sel.columns}")


def run(dept):
    st = stations_daily(dept)
    sim2(dept, st)


if __name__ == "__main__":
    for d in depts_from_argv():
        run(d)
