"""Hub'Eau water withdrawals (BNPE): yearly volumes per withdrawal point, per département, 2012-2022.

Run: python -m src.collecte.hubeau_prelevements 79 86 17
"""

import pandas as pd

from src.collecte.common import DATA, depts_from_argv, hubeau_all

API = "https://hubeau.eaufrance.fr/api/v1/prelevements"
OUT = DATA / "hubeau" / "prelevements"
YEARS = range(2012, 2023)


def run(dept):
    frames = []
    for y in YEARS:
        recs = hubeau_all(f"{API}/chroniques", {"code_departement": dept, "annee": y, "size": 20000},
                          OUT / f"chroniques_{dept}_{y}.json")
        frames.append(pd.DataFrame(recs))
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    df.to_csv(OUT / f"chroniques_{dept}.csv", index=False)
    if not df.empty:
        by = df.groupby(["annee", "libelle_usage"])["volume"].sum().unstack(fill_value=0) / 1e6
        by.round(2).to_csv(OUT / f"volumes_hm3_{dept}.csv")
        print(f"[{dept}] {len(df)} yearly records; 2022 volumes (hm3):", by.loc[2022].round(2).to_dict() if 2022 in by.index else "none")
    return df


if __name__ == "__main__":
    for d in depts_from_argv():
        run(d)
