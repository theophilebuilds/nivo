"""BNPE withdrawals (Hub'Eau prélèvements) aggregated per VigiEau 2022 alert zone, zone type and water use.

Run: python -m src.collecte.bnpe_zones 86  ->  data/allocation/bnpe_volumes_86.json (small; read by GET /allocation).

Inputs (cached in data/, never downloaded twice):
- yearly volumes per withdrawal structure (ouvrage): data/hubeau/prelevements/chroniques_86.csv
  (src.collecte.hubeau_prelevements, 2012-2022). Latest cached year = 2022 (the replayed summer).
- the ouvrages referential (water-body type and coordinates): data/hubeau/prelevements/ouvrages_86.json, fetched here
  once from https://hubeau.eaufrance.fr/api/v1/prelevements/referentiel/ouvrages. Field used: code_type_milieu
  (CONT = "Surface continental" -> SUP zones, SOUT = "Souterrain" -> SOU zones), joined on code_ouvrage.
- zone polygons: data/vigieau/zones_2022/zones_86_2022-08-15.geojson (one SUP and one SOU feature per zone).

Each withdrawal point goes to the zones of its own type (SUP for surface water, SOU for groundwater) whose polygon
covers it. A point covered by no zone of its type is counted as unassigned. Coordinates are those of BNPE; part of
them are only the centroid of the commune (libelle_precision_coord), which is reported, not corrected.

BNPE usage -> water use of the rules table:
- IRRIGATION -> irrigation_agricole;
- INDUSTRIE et ACTIVITES ECONOMIQUES (hors irrigation, hors énergie) -> industrie (it also holds other economic
  activities: golf courses or car washes are not separated in BNPE);
- EAU POTABLE -> reseau_public_aep (withdrawals that feed the public drinking-water network);
- ENERGIE and EAU TURBINEE (barrage) -> excluded: hydropower / energy water is not restricted like consumptive uses,
  and the 5.8 billion m3 of turbined water would swamp every other volume.
"""

import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
from shapely.geometry import Point, shape
from shapely.validation import make_valid

from src.collecte.common import DATA, data_file, hubeau_all

OUVRAGES_URL = "https://hubeau.eaufrance.fr/api/v1/prelevements/referentiel/ouvrages"
PRELEV = DATA / "hubeau" / "prelevements"
ZONES_GEOJSON = DATA / "vigieau" / "zones_2022" / "zones_86_2022-08-15.geojson"
OUT_DIR = DATA / "allocation"
YEAR = 2022

USAGE_TO_USE = {
    "IRRIGATION": "irrigation_agricole",
    "INDUSTRIE et ACTIVITES ECONOMIQUES (hors irrigation, hors énergie)": "industrie",
    "EAU POTABLE": "reseau_public_aep",
}
EXCLUDED = {
    "ENERGIE": "eau prélevée pour la production d'énergie : pas restreinte comme un usage consommateur",
    "EAU TURBINEE (barrage)": ("eau turbinée par les barrages, restituée au cours d'eau : pas restreinte comme un usage "
                               "consommateur, et ses milliards de m3 écraseraient tous les autres volumes"),
}
USE_NOTES = {
    "irrigation_agricole": "BNPE « IRRIGATION ».",
    "industrie": ("BNPE « INDUSTRIE et ACTIVITES ECONOMIQUES (hors irrigation, hors énergie) » : contient aussi les "
                  "autres activités économiques (golfs, stations de lavage… ne sont pas séparés dans la BNPE)."),
    "reseau_public_aep": "BNPE « EAU POTABLE » : volumes prélevés dans le milieu pour alimenter le réseau public.",
}
MILIEU_TO_TYPE = {"CONT": "SUP", "SOUT": "SOU"}


def source_label(year=YEAR):
    return f"Hub'Eau prélèvements (BNPE), volume annuel {year}"


def map_usage(libelle):
    """(use, None) for a kept BNPE usage, (None, reason) for an excluded or unknown one."""
    lib = " ".join(str(libelle or "").split())
    if lib in USAGE_TO_USE:
        return USAGE_TO_USE[lib], None
    if lib in EXCLUDED:
        return None, EXCLUDED[lib]
    return None, f"usage BNPE non rattaché à un usage de la table des règles : {lib!r}"


def zone_type_of(code_type_milieu):
    """'SUP' for surface water (CONT), 'SOU' for groundwater (SOUT), None otherwise (e.g. LIT = littoral)."""
    return MILIEU_TO_TYPE.get(code_type_milieu)


def load_zone_polygons(path=ZONES_GEOJSON):
    gj = json.loads(Path(data_file(path)).read_text())
    return [{"code": f["properties"]["code"], "type": f["properties"]["type"], "name": f["properties"]["nom"],
             "geom": make_valid(shape(f["geometry"]))} for f in gj["features"]]


def assign_zone(lon, lat, zone_type, zones):
    """Codes of the zones of `zone_type` whose polygon covers the point (sorted)."""
    if zone_type is None or lon is None or lat is None or pd.isna(lon) or pd.isna(lat):
        return []
    pt = Point(float(lon), float(lat))
    return sorted(z["code"] for z in zones if z["type"] == zone_type and z["geom"].covers(pt))


def fetch_ouvrages(dept):
    """BNPE ouvrages of the département, cached in data/hubeau/prelevements/ouvrages_<dept>.json."""
    return hubeau_all(OUVRAGES_URL, {"code_departement": dept, "size": 20000}, PRELEV / f"ouvrages_{dept}.json")


def aggregate(chron, ouvrages, zones, year=YEAR):
    """Aggregate one year of BNPE volumes. `chron`: DataFrame with code_ouvrage, annee, volume, libelle_usage,
    longitude, latitude. `ouvrages`: list of dicts with code_ouvrage, code_type_milieu, libelle_precision_coord.
    A point covered by several zones of its type (shared border) is given to the first code and counted in
    `multi_zone_points`."""
    ouv = {o["code_ouvrage"]: o for o in ouvrages}
    df = chron[chron["annee"] == year]
    cells, unassigned, excluded, unknown_type = {}, {}, {}, {}
    precision, multi = {}, 0
    for r in df.itertuples(index=False):
        vol = float(r.volume) if pd.notna(r.volume) else 0.0
        use, why = map_usage(r.libelle_usage)
        if use is None:
            e = excluded.setdefault(" ".join(str(r.libelle_usage).split()), {"volume_m3": 0.0, "n_points": 0,
                                                                             "reason": why})
            e["volume_m3"] += vol
            e["n_points"] += 1
            continue
        o = ouv.get(r.code_ouvrage, {})
        ztype = zone_type_of(o.get("code_type_milieu"))
        p = o.get("libelle_precision_coord") or "inconnue"
        precision.setdefault(p, {"volume_m3": 0.0, "n_points": 0})
        precision[p]["volume_m3"] += vol
        precision[p]["n_points"] += 1
        if ztype is None:
            u = unknown_type.setdefault(use, {"volume_m3": 0.0, "n_points": 0})
            u["volume_m3"] += vol
            u["n_points"] += 1
            continue
        codes = assign_zone(r.longitude, r.latitude, ztype, zones)
        if not codes:
            u = unassigned.setdefault(use, {"volume_m3": 0.0, "n_points": 0})
            u["volume_m3"] += vol
            u["n_points"] += 1
            continue
        multi += len(codes) > 1
        c = cells.setdefault((codes[0], ztype, use), {"volume_m3": 0.0, "n_points": 0})
        c["volume_m3"] += vol
        c["n_points"] += 1
    src = source_label(year)
    rows = [{"zone_code": z, "zone_type": t, "use": u, "volume_m3": round(v["volume_m3"]), "n_points": v["n_points"],
             "year": year, "source": src} for (z, t, u), v in sorted(cells.items())]
    totals = {}
    for use in USAGE_TO_USE.values():
        a = sum(v["volume_m3"] for (_, _, u), v in cells.items() if u == use)
        na = unassigned.get(use, {}).get("volume_m3", 0.0) + unknown_type.get(use, {}).get("volume_m3", 0.0)
        totals[use] = {"volume_m3": round(a + na), "assigned_m3": round(a), "unassigned_m3": round(na),
                       "n_points": sum(v["n_points"] for (_, _, u), v in cells.items() if u == use)
                       + unassigned.get(use, {}).get("n_points", 0) + unknown_type.get(use, {}).get("n_points", 0)}
    rnd = lambda d: {k: {**v, "volume_m3": round(v["volume_m3"])} for k, v in d.items()}  # noqa: E731
    return {"year": year, "source": src, "zones": rows, "totals": totals,
            "unassigned": rnd(unassigned), "unknown_water_body_type": rnd(unknown_type), "excluded": rnd(excluded),
            "coordinate_precision": rnd(precision), "multi_zone_points": multi}


def run(dept="86", year=YEAR):
    ouvrages = fetch_ouvrages(dept)
    chron = pd.read_csv(PRELEV / f"chroniques_{dept}.csv",
                        usecols=["code_ouvrage", "annee", "volume", "libelle_usage", "longitude", "latitude"])
    if year not in set(chron["annee"]):
        sys.exit(f"no BNPE volumes for {year} in {PRELEV / f'chroniques_{dept}.csv'}")
    out = aggregate(chron, ouvrages, load_zone_polygons(), year)
    out.update({
        "departement": dept, "generated_on": date.today().isoformat(),
        "inputs": {"volumes": f"data/hubeau/prelevements/chroniques_{dept}.csv (Hub'Eau /prelevements/chroniques)",
                   "ouvrages": f"data/hubeau/prelevements/ouvrages_{dept}.json ({OUVRAGES_URL})",
                   "zones": "data/vigieau/zones_2022/zones_86_2022-08-15.geojson"},
        "usage_mapping": {k: v for k, v in USAGE_TO_USE.items()},
        "use_notes": USE_NOTES,
        "method": ("Point-in-polygon of each BNPE withdrawal structure (code_ouvrage) in the VigiEau 2022 zones of its "
                   "own type: code_type_milieu CONT -> SUP zones, SOUT -> SOU zones. Volumes are annual withdrawals "
                   "declared for the year, not restricted or saved volumes."),
    })
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"bnpe_volumes_{dept}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"[{dept}] {len(ouvrages)} ouvrages; {len(out['zones'])} zone x type x use cells -> {path}")
    for use, t in out["totals"].items():
        print(f"  {use:22s} total {t['volume_m3']:>12,} m3  assigned {t['assigned_m3']:>12,}  "
              f"unassigned {t['unassigned_m3']:>10,}  ({t['n_points']} points)")
    for k, v in out["excluded"].items():
        print(f"  excluded {k}: {v['volume_m3']:,} m3 ({v['n_points']} points)")
    print(f"  points covered by several zones of their type: {out['multi_zone_points']}")
    print(f"  coordinate precision: { {k: v['n_points'] for k, v in out['coordinate_precision'].items()} }")
    return out


if __name__ == "__main__":
    run(*(sys.argv[1:2] or ["86"]))
