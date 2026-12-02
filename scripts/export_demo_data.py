"""Export the small files the deployed API needs into demo_data/ (committed), so the API starts without downloading
anything and without the raw data. Same relative layout as data/, read by setting NIVO_DATA_DIR=demo_data.

Run locally after `python -m src.forecast.model 86` (and the rules extraction): `python scripts/export_demo_data.py`
Large CSVs are gzipped (pandas reads .gz directly through src.collecte.common.data_file); values are copied unchanged.
Zone polygons are simplified (0.0005°, ~50 m; the API already simplified them this much) and keep only code, nom, type.
"""

import gzip
import json
import shutil
import sys
from pathlib import Path

from shapely.geometry import mapping, shape

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data"
OUT = ROOT / "demo_data"

PLAIN = [
    "forecast/stations.csv",
    "forecast/metrics.json",
    "vigieau/zone_levels_2022_86.csv",
    "regles/seuils_86.csv",
    "rules/rules_86.json",
    "allocation/bnpe_volumes_86.json",  # BNPE 2022 volumes per zone / type / use (python -m src.collecte.bnpe_zones 86)
]
GZIP = [
    "forecast/station_values.csv",
    "forecast/station_predictions_2022.csv",
    "forecast/station_probs_2022.csv",
    "forecast/zone_forecast_2022.csv",
    "forecast/zone_levels_2022_daily.csv",
]
ZONES = "vigieau/zones_2022/zones_86_2022-08-15.geojson"


def main():
    missing = [p for p in PLAIN + GZIP + [ZONES] if not (SRC / p).exists()]
    if missing:
        sys.exit(f"missing in data/: {missing}")
    for p in PLAIN:
        (OUT / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SRC / p, OUT / p)
    for p in GZIP:
        (OUT / p).parent.mkdir(parents=True, exist_ok=True)
        with open(SRC / p, "rb") as f, gzip.GzipFile(OUT / (p + ".gz"), "wb", mtime=0) as g:  # mtime=0: stable bytes
            shutil.copyfileobj(f, g)
    gj = json.loads((SRC / ZONES).read_text())
    feats = [{"type": "Feature",
              "properties": {k: f["properties"][k] for k in ("code", "nom", "type")},
              "geometry": mapping(shape(f["geometry"]).simplify(0.0005, preserve_topology=True))}
             for f in gj["features"]]
    (OUT / ZONES).parent.mkdir(parents=True, exist_ok=True)
    (OUT / ZONES).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False))
    total = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            print(f"{f.relative_to(ROOT)}  {f.stat().st_size / 1024:.0f} KB")
    print(f"total {total / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    main()
