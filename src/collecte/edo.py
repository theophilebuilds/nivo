"""European Drought Observatory (Copernicus EMS): Combined Drought Indicator (CDI), 2022, Europe-wide ~4 km grid.

Files: https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1/
(the old JRC mirror jeodpp.jrc.ec.europa.eu/.../DROUGHTOBS is no longer updated).
The .nc is NetCDF4/HDF5, read with h5py. For each département, the cells inside its outline (union of its communes, from
geo.api.gouv.fr) are counted per CDI class and per dekad (10-day period).

Run: python -m src.collecte.edo 86
Writes data/edo/cdi_2022_<d>.csv: one row per dekad, share of the département's cells in each class.
"""

import json

import h5py
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape
from shapely.ops import unary_union

from src.collecte.common import DATA, depts_from_argv, download

BASE = "https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1"
FILES = ["cdinx_m_edo_20220101_20221221_t.nc", "README.txt"]
COMMUNES = "https://geo.api.gouv.fr/departements/{d}/communes?format=geojson&geometry=contour&fields=code,nom"
OUT = DATA / "edo"
CLASSES = {0: "no_drought", 1: "watch", 2: "warning", 3: "alert", 4: "recovery", 5: "temp_soil_recovery",
           6: "temp_vegetation_recovery", 7: "no_data"}  # 8 = outside the model domain (fill value)


def outline(dept):
    path = download(COMMUNES.format(d=dept), DATA / "geo" / f"communes_{dept}.geojson")
    return unary_union([shape(f["geometry"]) for f in json.loads(path.read_text())["features"]])


def run(dept, nc):
    with h5py.File(nc, "r") as f:
        lat, lon, days = f["lat"][:], f["lon"][:], f["time"][:]
        poly = outline(dept)
        x0, y0, x1, y1 = poly.bounds
        iy = np.where((lat >= y0) & (lat <= y1))[0]
        ix = np.where((lon >= x0) & (lon <= x1))[0]
        lo, la = np.meshgrid(lon[ix], lat[iy])
        inside = shapely.contains_xy(poly, lo, la)
        cube = f["cdinx"][:, 0, iy.min():iy.max() + 1, ix.min():ix.max() + 1]
    rows = []
    for t, day in enumerate(days):
        vals = cube[t][inside]
        vals = vals[vals != 8]
        row = {"dekad_start": str(pd.Timestamp("2022-01-01") + pd.Timedelta(days=int(day))), "cells": len(vals)}
        row.update({name: round(float((vals == k).mean()), 3) if len(vals) else None for k, name in CLASSES.items()})
        rows.append(row)
    df = pd.DataFrame(rows)
    df["dekad_start"] = df["dekad_start"].str[:10]
    df.to_csv(OUT / f"cdi_2022_{dept}.csv", index=False)
    print(f"[{dept}] {int(inside.sum())} grid cells inside the département; CDI 2022 per dekad (share of cells):")
    print(df[["dekad_start", "cells", "no_drought", "watch", "warning", "alert", "recovery"]].to_string(index=False))
    return df


if __name__ == "__main__":
    paths = {f: download(f"{BASE}/{f}", OUT / f) for f in FILES}
    for d in depts_from_argv():
        run(d, paths[FILES[0]])
