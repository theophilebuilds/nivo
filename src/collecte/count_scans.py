"""Count scanned (image-only) pages in a département's 2022 order PDFs, to size the OCR work. No download, no OCR.

A page counts as scanned when its text layer has fewer than 50 characters. A document is "text" if no page is scanned,
"scan" if every page is, "mixed" otherwise.

Run: python -m src.collecte.count_scans 86
Writes data/vigieau/scan_count_<d>.csv (one row per PDF).
"""

import pandas as pd
import pymupdf

from src.collecte.common import DATA, depts_from_argv

MIN_CHARS = 50
SEASON = ("2022-05-01", "2022-10-31")


def classify(path):
    doc = pymupdf.open(path)
    scanned = sum(len(p.get_text().strip()) < MIN_CHARS for p in doc)
    kind = "text" if scanned == 0 else "scan" if scanned == len(doc) else "mixed"
    return {"pages": len(doc), "scanned_pages": scanned, "kind": kind}


def run(dept):
    arr = pd.read_csv(DATA / "vigieau" / f"arretes_2022_{dept}.csv", dtype=str).drop_duplicates("id")
    rows = []
    for _, r in arr.iterrows():
        in_season = (r["date_debut"] or "") <= SEASON[1] and ((r["date_fin"] if isinstance(r["date_fin"], str) else "9999") >= SEASON[0])
        p = DATA / "vigieau" / "pdf" / dept / f"arrete_{r['id']}.pdf"
        rows.append({"type": "arrete", "id": r["id"], "numero": r["numero"], "date_debut": r["date_debut"],
                     "date_fin": r["date_fin"], "in_force_may_oct": in_season, "file": p.name,
                     **(classify(p) if p.exists() else {"pages": None, "scanned_pages": None, "kind": "missing"})})
    for cid, g in arr.groupby("arrete_cadre.id"):
        p = DATA / "vigieau" / "pdf" / dept / f"cadre_{cid}.pdf"
        rows.append({"type": "cadre", "id": cid, "numero": g["arrete_cadre.numero"].iloc[0],
                     "date_debut": g["arrete_cadre.date_debut"].iloc[0], "date_fin": g["arrete_cadre.date_fin"].iloc[0],
                     "in_force_may_oct": None, "file": p.name,
                     **(classify(p) if p.exists() else {"pages": None, "scanned_pages": None, "kind": "missing"})})
    df = pd.DataFrame(rows)
    df.to_csv(DATA / "vigieau" / f"scan_count_{dept}.csv", index=False)

    print(f"[{dept}] documents by type and kind:")
    print(df.groupby(["type", "kind"]).size().to_string())
    a = df[df.type == "arrete"]
    s = a[a.in_force_may_oct == True]  # noqa: E712
    print(f"[{dept}] restriction orders: {len(a)}, in force at some point May-Oct 2022: {len(s)}")
    print(f"[{dept}]   of which scanned (scan or mixed): {int(s.kind.isin(['scan', 'mixed']).sum())}, "
          f"scanned pages to OCR: {int(s.scanned_pages.sum())} of {int(s.pages.sum())} pages")
    print(f"[{dept}] all orders: scanned pages {int(a.scanned_pages.sum())} of {int(a.pages.sum())}; "
          f"pages per order: median {a.pages.median():.0f}, max {a.pages.max():.0f}")
    c = df[df.type == "cadre"]
    print(f"[{dept}] framework orders: {len(c)}, scanned pages {int(c.scanned_pages.sum())} of {int(c.pages.sum())}")
    print(c[["id", "numero", "date_debut", "pages", "scanned_pages", "kind"]].to_string(index=False))
    return df


if __name__ == "__main__":
    for d in depts_from_argv():
        run(d)
