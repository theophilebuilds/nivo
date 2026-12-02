"""Compare candidate départements from the cached collector outputs (no download here).

Reads data/hubeau/*/summary_<d>.csv, data/vigieau/zone_levels_2022_<d>.csv, data/meteofrance/quot/quot_<d>_2010_2022.csv,
data/hubeau/prelevements/volumes_hm3_<d>.csv. Prints a markdown table for docs/departement.md.

Run: python -m src.collecte.compare_departements 79 86 17
"""

import pandas as pd

from src.collecte.common import DATA, depts_from_argv

LEVELS = ["vigilance", "alerte", "alerte_renforcee", "crise"]
SEASON = pd.date_range("2022-05-01", "2022-10-31")


def restriction_days(dept):
    """Per zone and day of May-Oct 2022: level from the order in force (latest start date wins)."""
    zl = pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv", dtype=str)
    zl["start"] = pd.to_datetime(zl.date_debut, errors="coerce")
    zl["end"] = pd.to_datetime(zl.date_fin, errors="coerce").fillna(pd.Timestamp("2099-01-01"))
    rows = []
    for zone, g in zl.groupby("zone_code"):
        g = g.sort_values("start")
        for day in SEASON:
            act = g[(g.start <= day) & (g.end >= day)]
            if len(act):
                rows.append({"zone": zone, "day": day, "level": act.iloc[-1].niveau})
    days = pd.DataFrame(rows)
    out = {"zones_with_orders": zl.zone_code.nunique(), "orders_2022": zl.arrete_id.nunique()}
    if days.empty:
        return out
    rank = days.level.map({l: i for i, l in enumerate(LEVELS)})
    out["zone_days_alerte_or_worse"] = int((rank >= 1).sum())
    out["zone_days_crise"] = int((rank == 3).sum())
    out["zones_reaching_crise"] = days[rank == 3].zone.nunique()
    first_crise = days[rank == 3].day.min()
    out["first_crise_day"] = str(first_crise.date()) if pd.notna(first_crise) else None
    changes = days.sort_values(["zone", "day"]).groupby("zone")["level"].apply(lambda s: int((s != s.shift()).sum() - 1))
    out["level_changes_may_oct"] = int(changes.sum())
    return out


def run(depts):
    rows = []
    for d in depts:
        piezo = pd.read_csv(DATA / "hubeau" / "piezometrie" / f"summary_{d}.csv")
        cont = piezo[(piezo.coverage >= 0.9) & (piezo.max_gap_days <= 60)]
        hydro = pd.read_csv(DATA / "hubeau" / "hydrometrie" / f"summary_{d}.csv")
        mf = pd.read_csv(DATA / "meteofrance" / "quot" / f"quot_{d}_2010_2022.csv", dtype={"NUM_POSTE": str}, usecols=["NUM_POSTE", "RR"])
        rr = mf[mf.RR.notna()].groupby("NUM_POSTE").size()
        vol = pd.read_csv(DATA / "hubeau" / "prelevements" / f"volumes_hm3_{d}.csv", index_col=0)
        irr = vol.loc[2022, "IRRIGATION"] if "IRRIGATION" in vol.columns and 2022 in vol.index else None
        row = {"dept": d,
               "piezometers_listed": len(pd.read_json(DATA / "hubeau" / "piezometrie" / f"stations_{d}.json")),
               "piezometers_metadata_2010_2022": len(piezo),
               "piezometers_continuous_2010_2022": len(cont),
               "flow_stations_with_2022_data": int((hydro.n_days_2022 > 300).sum()),
               "rain_stations_90pct_2010_2022": int((rr >= 0.9 * 4748).sum()),
               "irrigation_withdrawals_2022_hm3": irr}
        row.update(restriction_days(d))
        rows.append(row)
    df = pd.DataFrame(rows).set_index("dept").T
    df.to_csv(DATA / "compare_departements.csv")
    print(df.to_string())
    return df


if __name__ == "__main__":
    run(depts_from_argv())
