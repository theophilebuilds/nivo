"""VigiEau (ex-Propluvia): drought orders (arrêtés) 2022, framework orders, restrictions, and 2022 alert-zone maps.

Sources (data.gouv.fr dataset "donnee-secheresse-vigieau"):
- "Arrêtés 2022", "Arrêtés Cadre", "Restrictions" CSVs (national, filtered per département here);
- the PDF of each 2022 order and framework order for the chosen départements (source of truth for rules);
- "Cartes des zones et arrêtés en vigueur - GEOJSON - 2022": a 6.3 GB zip with one GeoJSON per day. We read only the
  days we need with HTTP range requests, never the whole zip.

Run: python -m src.collecte.vigieau 79 86 17
"""

import io
import json
import sys
import zipfile

import pandas as pd

from src.collecte.common import DATA, depts_from_argv, download, get, session

DATASET = "https://www.data.gouv.fr/api/1/datasets/donnee-secheresse-vigieau/"
ZONES_2022_ZIP = "https://regleau.s3.gra.perf.cloud.ovh.net/geojson/zones_geojson_2022.zip"
SNAPSHOT_DAYS = ["2022-08-15"]  # peak of the 2022 drought; add days if the replay needs them
OUT = DATA / "vigieau"


def resource_url(title):
    meta_path = OUT / "dataset_meta.json"
    if not meta_path.exists():
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(get(DATASET).text)
    for r in json.loads(meta_path.read_text())["resources"]:
        if r["title"].strip() == title:
            return r["url"]
    raise KeyError(f"resource '{title}' not found in {DATASET}")


def national_csvs():
    files = {}
    for title, name in [("Arrêtés 2022", "arretes_2022.csv"), ("Arrêtés Cadre", "arretes_cadre.csv"),
                        ("Restrictions", "restrictions.csv")]:
        files[name] = download(resource_url(title), OUT / name)
    return files


class HttpRangeFile(io.RawIOBase):
    """Read-only, seekable file over HTTP range requests (lets zipfile read one member of a huge remote zip)."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        self.size = int(session.head(url, timeout=60).headers["Content-Length"])

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos)
        if n <= 0:
            return b""
        r = session.get(self.url, headers={"Range": f"bytes={self.pos}-{self.pos + n - 1}"}, timeout=300)
        r.raise_for_status()
        self.pos += len(r.content)
        return r.content


def range_bytes(url, start, length, chunk=8 << 20):
    """Read [start, start+length) in chunks, each retried (the S3 host drops long transfers)."""
    out = bytearray()
    while len(out) < length:
        a = start + len(out)
        b = min(start + length, a + chunk) - 1
        out += _range_once(url, a, b)
    return bytes(out)


def _range_once(url, a, b, tries=6):
    last = None
    for _ in range(tries):
        try:
            r = session.get(url, headers={"Range": f"bytes={a}-{b}"}, timeout=300)
            if r.status_code == 206 and len(r.content) == b - a + 1:
                return r.content
            last = RuntimeError(f"HTTP {r.status_code}, {len(r.content)} bytes for range {a}-{b}")
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def zone_snapshot(day):
    """Extract one day's GeoJSON from the 6.3 GB yearly zip without downloading it.

    Members use Deflate64 (method 9), which Python's zipfile cannot decode, so we copy the member's raw bytes into a
    one-file zip and extract it with the system `unzip` (Info-ZIP, built with Deflate64 support on macOS)."""
    import struct
    import subprocess

    name = f"zones_arretes_en_vigueur_{day}.geojson"
    path = OUT / "zones_2022" / name
    if path.exists():
        return json.loads(path.read_text())
    path.parent.mkdir(parents=True, exist_ok=True)
    info = zipfile.ZipFile(HttpRangeFile(ZONES_2022_ZIP)).getinfo(name)
    head = _range_once(ZONES_2022_ZIP, info.header_offset, info.header_offset + 29)
    n, e = struct.unpack("<HH", head[26:30])
    local = head + range_bytes(ZONES_2022_ZIP, info.header_offset + 30, n + e + info.compress_size)
    fname = name.encode()
    central = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 45, 45, 0, info.compress_type,
                          *struct.unpack("<HH", head[10:14]), info.CRC, info.compress_size, info.file_size,
                          len(fname), 0, 0, 0, 0, 0, 0) + fname
    eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, len(central), len(local), 0)
    mini = path.with_suffix(".zip")
    mini.write_bytes(local + central + eocd)
    subprocess.run(["unzip", "-o", "-q", str(mini), "-d", str(path.parent)], check=True)
    mini.unlink()
    return json.loads(path.read_text())


def as_list(v):
    """The CSV stores several zones as a JSON list, one zone as a bare value, and no zone as empty."""
    if not isinstance(v, str) or not v:
        return []
    return json.loads(v) if v.startswith("[") else [v]


def run(depts):
    files = national_csvs()
    arr = pd.read_csv(files["arretes_2022.csv"], dtype=str)
    cadre = pd.read_csv(files["arretes_cadre.csv"], dtype=str)
    snapshots = {day: zone_snapshot(day) for day in SNAPSHOT_DAYS}
    for d in depts:
        a = arr[arr["departement"] == d]
        a.to_csv(OUT / f"arretes_2022_{d}.csv", index=False)
        # Orders in force at some point in 2022, with each zone's level
        rows = []
        for _, r in a.iterrows():
            for code, nom, typ, lvl in zip(as_list(r["zones_alerte.code"]), as_list(r["zones_alerte.nom"]),
                                           as_list(r["zones_alerte.type"]), as_list(r["zones_alerte.niveau_gravite"])):
                rows.append({"arrete_id": r["id"], "numero": r["numero"], "date_debut": r["date_debut"],
                             "date_fin": r["date_fin"], "zone_code": code, "zone_nom": nom, "zone_type": typ,
                             "niveau": lvl, "pdf": r["chemin_fichier"], "arrete_cadre_id": r["arrete_cadre.id"]})
        zl = pd.DataFrame(rows)
        zl.to_csv(OUT / f"zone_levels_2022_{d}.csv", index=False)
        # PDFs: every 2022 order and its framework order
        pdf_ok = pdf_fail = 0
        for _, r in a.drop_duplicates("id").iterrows():
            for url, path in [(r["chemin_fichier"], OUT / "pdf" / d / f"arrete_{r['id']}.pdf"),
                              (r["arrete_cadre.chemin_fichier"], OUT / "pdf" / d / f"cadre_{r['arrete_cadre.id']}.pdf")]:
                if not isinstance(url, str) or not url.startswith("http"):
                    continue
                try:
                    download(url, path)
                    pdf_ok += 1
                except Exception as e:  # noqa: BLE001 - record and keep going
                    pdf_fail += 1
                    print(f"  [{d}] PDF failed {url}: {e}", file=sys.stderr)
        # Zone geometry snapshots, filtered on the département
        for day, gj in snapshots.items():
            feats = [f for f in gj["features"] if str(f["properties"].get("departement", "")) == d
                     or str(f["properties"].get("code", "")).split("_")[1:2] == [d]]
            (OUT / "zones_2022" / f"zones_{d}_{day}.geojson").write_text(
                json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False))
            print(f"[{d}] {day}: {len(feats)} zone features")
        lv = zl.drop_duplicates(["arrete_id", "zone_code"]) if len(zl) else zl
        print(f"[{d}] {a['id'].nunique()} orders touching 2022, {zl['zone_code'].nunique() if len(zl) else 0} zones, "
              f"levels: {lv['niveau'].value_counts().to_dict() if len(lv) else {}}, PDFs ok={pdf_ok} failed={pdf_fail}, "
              f"framework orders listed: {cadre[cadre.get('departement', pd.Series(dtype=str)) == d].shape[0] if 'departement' in cadre else 'n/a'}")


if __name__ == "__main__":
    run(depts_from_argv())
