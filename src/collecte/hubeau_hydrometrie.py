"""Hub'Eau hydrometry (river flows): stations in service per département, daily mean flow QmnJ 2010-2022.

Run: python -m src.collecte.hubeau_hydrometrie 79 86 17
"""

import pandas as pd

from src.collecte.common import DATA, depts_from_argv, hubeau_all

API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
OUT = DATA / "hubeau" / "hydrometrie"
START, END = "2010-01-01", "2022-12-31"


def stations(dept):
    return hubeau_all(f"{API}/referentiel/stations",
                      {"code_departement": dept, "en_service": "true", "size": 1000, "format": "json"},
                      OUT / f"stations_{dept}.json")


def daily_flow(code_station):
    recs = hubeau_all(f"{API}/obs_elab",
                      {"code_entite": code_station, "grandeur_hydro_elab": "QmnJ",
                       "date_debut_obs_elab": START, "date_fin_obs_elab": END, "size": 20000},
                      OUT / "qmnj" / f"{code_station}.json")
    return pd.DataFrame(recs)


def run(dept):
    st = stations(dept)
    rows = []
    for s in st:
        df = daily_flow(s["code_station"])
        rows.append({"code_station": s["code_station"], "libelle": s.get("libelle_station"),
                     "lon": s.get("longitude_station"), "lat": s.get("latitude_station"), "n_days": len(df),
                     "first": df["date_obs_elab"].min() if len(df) else None,
                     "last": df["date_obs_elab"].max() if len(df) else None,
                     "n_days_2022": int(df["date_obs_elab"].str.startswith("2022").sum()) if len(df) else 0})
    summary = pd.DataFrame(rows)
    summary.to_csv(OUT / f"summary_{dept}.csv", index=False)
    print(f"[{dept}] {len(st)} stations in service, {int((summary.n_days > 0).sum()) if len(summary) else 0} with QmnJ data 2010-2022")
    return summary


if __name__ == "__main__":
    for d in depts_from_argv():
        run(d)
