"""Hub'Eau piezometry (groundwater levels): stations per département, daily series 2010-2022, coverage summary.

Run: python -m src.collecte.hubeau_piezometrie 79 86 17
"""

import pandas as pd

from src.collecte.common import DATA, depts_from_argv, hubeau_all

API = "https://hubeau.eaufrance.fr/api/v1/niveaux_nappes"
OUT = DATA / "hubeau" / "piezometrie"
START, END = "2010-01-01", "2022-12-31"


def stations(dept):
    return hubeau_all(f"{API}/stations", {"code_departement": dept, "size": 5000, "format": "json"},
                      OUT / f"stations_{dept}.json")


def series(code_bss):
    safe = code_bss.replace("/", "_")
    recs = hubeau_all(f"{API}/chroniques",
                      {"code_bss": code_bss, "date_debut_mesure": START, "date_fin_mesure": END, "size": 20000},
                      OUT / "chroniques" / f"{safe}.json")
    return pd.DataFrame(recs)


def coverage(df):
    """Share of days 2010-2022 with a measurement, and longest gap in days."""
    if df.empty:
        return 0.0, None, None, None
    d = pd.to_datetime(df["date_mesure"]).drop_duplicates().sort_values()
    full_days = (pd.Timestamp(END) - pd.Timestamp(START)).days + 1
    bounds = pd.concat([pd.Series([pd.Timestamp(START) - pd.Timedelta(days=1)]), d, pd.Series([pd.Timestamp(END) + pd.Timedelta(days=1)])])
    max_gap = int(bounds.diff().dt.days.max()) - 1
    return round(len(d) / full_days, 3), str(d.iloc[0].date()), str(d.iloc[-1].date()), max_gap


def run(dept):
    st = stations(dept)
    cands = [s for s in st
             if s.get("date_debut_mesure") and s.get("date_fin_mesure")
             and s["date_debut_mesure"] <= START and s["date_fin_mesure"] >= "2022-12-01"]
    print(f"[{dept}] {len(st)} piezometers listed, {len(cands)} with metadata spanning 2010-2022")
    rows = []
    for s in cands:
        df = series(s["code_bss"])
        cov, first, last, gap = coverage(df)
        rows.append({"code_bss": s["code_bss"], "commune": s.get("nom_commune"), "x": s.get("x"), "y": s.get("y"),
                     "codes_bdlisa": ";".join(s.get("codes_bdlisa") or []), "n_days": len(df),
                     "coverage": cov, "first": first, "last": last, "max_gap_days": gap})
    summary = pd.DataFrame(rows)
    summary.to_csv(OUT / f"summary_{dept}.csv", index=False)
    if not summary.empty:
        cont = summary[(summary.coverage >= 0.9) & (summary.max_gap_days <= 60)]
        print(f"[{dept}] continuous (coverage>=90%, max gap<=60 d): {len(cont)}")
    return summary


if __name__ == "__main__":
    for d in depts_from_argv():
        run(d)
