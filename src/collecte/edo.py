"""European Drought Observatory (Copernicus EMS): Combined Drought Indicator (CDI), 2012-2022, Europe-wide ~4 km grid.

Files: https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1/
(the old JRC mirror jeodpp.jrc.ec.europa.eu/.../DROUGHTOBS is no longer updated).
The .nc is NetCDF4/HDF5, read with h5py. For each département, the cells inside its outline (union of its communes, from
geo.api.gouv.fr) are counted per CDI class and per dekad (10-day period).

Run: python -m src.collecte.edo 86
Downloads (cached) the yearly files 2012-2022 and writes data/edo/cdi_2022_<d>.csv: one row per dekad of 2022, share
of the département's cells in each class.
cdi_at(lon, lat) returns the CDI class of the grid cell nearest to a point, one row per dekad 2012-2022.
"""

import json
from functools import lru_cache

import h5py
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape
from shapely.ops import unary_union

from src.collecte.common import DATA, depts_from_argv, download

BASE = "https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1"
YEARS = range(2012, 2023)  # the CDI starts in 2012


def nc_name(year):
    return f"cdinx_m_edo_{year}0101_{year}1221_t.nc"


FILES = [nc_name(2022), "README.txt"] + [nc_name(y) for y in YEARS if y != 2022]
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


def nc_path(year):
    """Local path of the CDI file for `year`, downloaded once (cached in data/edo/)."""
    return download(f"{BASE}/{nc_name(year)}", OUT / nc_name(year))


@lru_cache(maxsize=None)
def _open(year):
    # Kept open with a large chunk cache: the cube is gzip-chunked (18 x 600 x 912), so nearby points reuse chunks.
    return h5py.File(nc_path(year), "r", rdcc_nbytes=64 * 1024 ** 2, rdcc_nslots=1009)


def cdi_at(lon, lat, years=YEARS):
    """CDI class at the grid cell nearest to (lon, lat), one row per dekad: columns dekad_start (Timestamp), cdi_class.

    cdi_class is 0-6 as in CLASSES; 7 (no data) and 8 (outside the domain) are returned as NaN, never filled.
    """
    rows = []
    for year in years:
        f = _open(year)
        lats, lons = f["lat"][:], f["lon"][:]
        iy, ix = int(np.abs(lats - lat).argmin()), int(np.abs(lons - lon).argmin())
        vals = f["cdinx"][:, 0, iy, ix].astype(float)
        vals[vals >= 7] = np.nan
        units = f["time"].attrs["units"].decode()
        if not units.startswith(f"days since {year}-01-01"):
            raise ValueError(f"unexpected time units in {nc_name(year)}: {units}")
        start = pd.Timestamp(f"{year}-01-01")
        rows += [{"dekad_start": start + pd.Timedelta(days=int(d)), "cdi_class": v} for d, v in zip(f["time"][:], vals)]
    return pd.DataFrame(rows, columns=["dekad_start", "cdi_class"])


if __name__ == "__main__":
    paths = {f: download(f"{BASE}/{f}", OUT / f) for f in FILES}
    for d in depts_from_argv():
        run(d, paths[FILES[0]])
