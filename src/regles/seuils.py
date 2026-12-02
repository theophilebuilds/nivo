"""Thresholds of the 2022 framework orders (arrêtés-cadres) of Vienne (86), taken verbatim from the PDFs.

For each alert zone, the framework order names reference stations (river-flow gauges or piezometers) and, for each
restriction level, a threshold value. This module reads those values from the PDF text, cites order / article / page,
matches stations to Hub'Eau codes and zones to the 2022 VigiEau zone codes, and writes data/regles/seuils_86.csv.

Why a glyph decoder: four of the five 2022 PDFs (Ghostscript output) have no usable text layer. Their embedded
TrueType subsets have no ToUnicode map, so pymupdf returns codes 1..N instead of letters. We recover the text
exactly, without OCR: each embedded glyph outline (contour points, hinting ignored) is compared with the outlines of
the same font installed on this Mac (Arial family); an identical outline gives the character. Glyphs with no exact
match become U+FFFD, never a guess. Fonts with a real text layer (cadre_29822) are read as is.

Run: python -m src.regles.seuils 86
"""

import collections
import json
import re
import struct
import sys
from pathlib import Path

import pandas as pd
import pymupdf

from src.collecte.common import DATA, hubeau_all

OUT = DATA / "regles"
PDF_DIR = DATA / "vigieau" / "pdf"
FONT_DIRS = [Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
REFERENCE_FONTS = {  # PDF base font name -> installed font file with the same outlines
    "ArialMT": "Arial.ttf",
    "Arial-BoldMT": "Arial Bold.ttf",
    "Arial-ItalicMT": "Arial Italic.ttf",
    "Arial-BoldItalicMT": "Arial Bold Italic.ttf",
}
UNKNOWN = "�"


# ---------------------------------------------------------------------------------------------------------------
# Minimal TrueType reader (no new dependency): tables, cmap, glyf outlines, advance widths.
# ---------------------------------------------------------------------------------------------------------------

def _tables(buf):
    n = struct.unpack(">H", buf[4:6])[0]
    out = {}
    for i in range(n):
        tag, _, off, ln = struct.unpack(">4sIII", buf[12 + 16 * i:28 + 16 * i])
        out[tag.decode("latin1")] = (off, ln)
    return out


def _cmaps(buf, t):
    off, _ = t["cmap"]
    n = struct.unpack(">H", buf[off + 2:off + 4])[0]
    res = {}
    for i in range(n):
        pid, eid, so = struct.unpack(">HHI", buf[off + 4 + 8 * i:off + 12 + 8 * i])
        s = off + so
        fmt = struct.unpack(">H", buf[s:s + 2])[0]
        m = {}
        if fmt == 4:
            segx2 = struct.unpack(">H", buf[s + 6:s + 8])[0]
            seg = segx2 // 2
            ends = struct.unpack(f">{seg}H", buf[s + 14:s + 14 + segx2])
            st = s + 16 + segx2
            starts = struct.unpack(f">{seg}H", buf[st:st + segx2])
            deltas = struct.unpack(f">{seg}h", buf[st + segx2:st + 2 * segx2])
            ro = st + 2 * segx2
            ranges = struct.unpack(f">{seg}H", buf[ro:ro + segx2])
            for k in range(seg):
                for c in range(starts[k], ends[k] + 1):
                    if c == 0xFFFF:
                        continue
                    if ranges[k] == 0:
                        g = (c + deltas[k]) & 0xFFFF
                    else:
                        a = ro + 2 * k + ranges[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", buf[a:a + 2])[0]
                        if g:
                            g = (g + deltas[k]) & 0xFFFF
                    if g:
                        m[c] = g
        elif fmt == 0:
            m = {c: buf[s + 6 + c] for c in range(256) if buf[s + 6 + c]}
        elif fmt == 6:
            first, cnt = struct.unpack(">HH", buf[s + 6:s + 10])
            gs = struct.unpack(f">{cnt}H", buf[s + 10:s + 10 + 2 * cnt])
            m = {first + i: gs[i] for i in range(cnt) if gs[i]}
        res[(pid, eid)] = m
    return res


def _glyphs(buf, t):
    ho, _ = t["head"]
    long_loca = struct.unpack(">h", buf[ho + 50:ho + 52])[0]
    mo, _ = t["maxp"]
    ng = struct.unpack(">H", buf[mo + 4:mo + 6])[0]
    lo, _ = t["loca"]
    go, _ = t["glyf"]
    if long_loca:
        loca = list(struct.unpack(f">{ng + 1}I", buf[lo:lo + 4 * (ng + 1)]))
    else:
        loca = [2 * x for x in struct.unpack(f">{ng + 1}H", buf[lo:lo + 2 * (ng + 1)])]
    return [buf[go + loca[i]:go + loca[i + 1]] for i in range(ng)]


def _advances(buf, t):
    ho, _ = t["head"]
    upem = struct.unpack(">H", buf[ho + 18:ho + 20])[0]
    hh, _ = t["hhea"]
    nh = struct.unpack(">H", buf[hh + 34:hh + 36])[0]
    o, _ = t["hmtx"]
    return [struct.unpack(">H", buf[o + 4 * i:o + 4 * i + 2])[0] / upem for i in range(nh)]


def _simple_outline(gb):
    """Contour ends, x, y and on-curve flags of a simple glyph (hinting instructions skipped). None if composite."""
    if not gb:
        return ("empty",)
    nc = struct.unpack(">h", gb[:2])[0]
    if nc < 0:
        return None
    ends = struct.unpack(f">{nc}H", gb[10:10 + 2 * nc])
    p = 10 + 2 * nc
    p += 2 + struct.unpack(">H", gb[p:p + 2])[0]
    n = ends[-1] + 1 if nc else 0
    flags = []
    while len(flags) < n:
        f = gb[p]
        p += 1
        flags.append(f)
        if f & 8:
            flags.extend([f] * gb[p])
            p += 1
    flags = flags[:n]

    def coords(short, same):
        nonlocal p
        out, v = [], 0
        for f in flags:
            if f & short:
                d = gb[p]
                p += 1
                v += d if f & same else -d
            elif not f & same:
                v += struct.unpack(">h", gb[p:p + 2])[0]
                p += 2
            out.append(v)
        return tuple(out)

    xs = coords(2, 16)
    ys = coords(4, 32)
    return (tuple(ends), xs, ys, tuple(f & 1 for f in flags))


def _components(gb):
    p, out = 10, []
    while True:
        fl, gi = struct.unpack(">HH", gb[p:p + 4])
        p += 4
        if fl & 1:
            a1, a2 = struct.unpack(">hh", gb[p:p + 4])
            p += 4
        else:
            a1, a2 = struct.unpack(">bb", gb[p:p + 2])
            p += 2
        n = 2 if fl & 8 else 4 if fl & 0x40 else 8 if fl & 0x80 else 0
        out.append((gi, a1, a2, bytes(gb[p:p + n])))
        p += n
        if not fl & 0x20:
            return out


def _signature(glyphs, gid, depth=0):
    """Outline signature independent of glyph numbering: simple glyphs by points, composites by their parts."""
    if depth > 8:
        raise ValueError("composite too deep")
    pts = _simple_outline(glyphs[gid])
    if pts is not None:
        return pts
    return ("composite",) + tuple((_signature(glyphs, gi, depth + 1), a1, a2, sc)
                                  for gi, a1, a2, sc in _components(glyphs[gid]))


_REFERENCE_CACHE = {}


def _reference_signatures(base):
    """signature -> character for an installed reference font, or None if the font file is not installed."""
    if base in _REFERENCE_CACHE:
        return _REFERENCE_CACHE[base]
    path = next((d / REFERENCE_FONTS[base] for d in FONT_DIRS if (d / REFERENCE_FONTS[base]).exists()), None)
    sigs = None
    if path:
        buf = path.read_bytes()
        t = _tables(buf)
        glyphs = _glyphs(buf, t)
        gid_to_uni = {}
        for u, g in sorted(_cmaps(buf, t)[(3, 1)].items()):
            gid_to_uni.setdefault(g, u)
        sigs = {}
        for g, u in gid_to_uni.items():
            try:
                sigs.setdefault(_signature(glyphs, g), chr(u))
            except (ValueError, struct.error, IndexError):
                pass
    _REFERENCE_CACHE[base] = sigs
    return sigs


# ---------------------------------------------------------------------------------------------------------------
# Page text
# ---------------------------------------------------------------------------------------------------------------

class PdfText:
    """Text of a PDF page, decoding glyphs of fonts without a usable text layer. Pages are numbered from 1."""

    def __init__(self, path):
        self.path = Path(path)
        self.doc = pymupdf.open(self.path)
        self._fonts = {}
        self._pages = {}

    def __len__(self):
        return len(self.doc)

    def _font(self, xref):
        if xref not in self._fonts:
            name, ext, _, buf = self.doc.extract_font(xref)
            base = name.split("+", 1)[-1]
            obj = self.doc.xref_object(xref, compressed=True)
            # The text layer is trusted only when the font says how to map its codes to Unicode.
            native = "/ToUnicode" in obj or bool(re.search(r"/Encoding\s*/(WinAnsi|MacRoman|Standard)Encoding", obj))
            info = {"base": base, "decode": None, "adv": None, "native": native}
            if ext == "ttf" and buf:
                try:
                    t = _tables(buf)
                    info["adv"] = _advances(buf, t)
                    refs = _reference_signatures(base) if base in REFERENCE_FONTS else None
                    if refs is not None:
                        glyphs = _glyphs(buf, t)
                        dec = {}
                        for g in range(len(glyphs)):
                            try:
                                s = _signature(glyphs, g)
                            except (ValueError, struct.error, IndexError):
                                continue
                            if s == ("empty",):
                                dec[g] = " "
                            elif s in refs:
                                dec[g] = refs[s]
                        info["decode"] = dec
                except (KeyError, struct.error, IndexError):
                    pass
            self._fonts[xref] = info
        return self._fonts[xref]

    def chars(self, pno):
        """Visible glyphs of page `pno` (1-based) as (char, origin, bbox, size)."""
        page = self.doc[pno - 1]
        by_base = collections.defaultdict(list)
        for f in page.get_fonts():
            by_base[f[3].split("+", 1)[-1]].append(f[0])
        out = []
        for span in page.get_texttrace():
            if span["type"] == 3 or span["opacity"] == 0:  # invisible text
                continue
            # Several subsets of one font can sit on a page: pick the one whose advance widths fit the drawn glyphs.
            best = None
            for xref in by_base.get(span["font"], []):
                fi = self._font(xref)
                if not fi["adv"]:
                    best = best or (1e9, fi)
                    continue
                err = 0.0
                for _, g, _, bb in span["chars"]:
                    if g >= len(fi["adv"]) and fi["decode"] is not None and g not in fi["decode"]:
                        err += 100
                        continue
                    err += abs(fi["adv"][min(g, len(fi["adv"]) - 1)] * span["size"] - (bb[2] - bb[0]))
                if best is None or err < best[0]:
                    best = (err, fi)
            for u, g, origin, bb in span["chars"]:
                fi = best[1] if best else None
                if fi and fi["decode"] is not None:
                    c = fi["decode"].get(g, UNKNOWN)
                elif fi and fi["native"] and u not in (0xFFFD, 0):
                    c = chr(u)  # real text layer
                else:
                    c = UNKNOWN
                out.append((c, origin, bb, span["size"]))
        return out

    def rows(self, pno):
        """Rows of page `pno` (1-based), top to bottom: glyphs sharing a baseline, superscripts joined to their row.
        Each row is {"y": baseline, "cells": [(x0, x1, text)], "text": cells joined by two spaces}. A cell ends
        where the gap between two glyphs is wider than the font size (a table column)."""
        if pno in self._pages:
            return self._pages[pno]
        rows = []
        for c in sorted(self.chars(pno), key=lambda c: (c[1][1], c[1][0])):
            # Same baseline and similar size: a superscript sharing a baseline with a neighbouring table cell
            # must not be mixed into that cell's text.
            for r in reversed(rows[-6:]):
                if abs(r["y"] - c[1][1]) < 1.5 and 0.85 < c[3] / r["size"] < 1.18:
                    r["cs"].append(c)
                    break
            else:
                rows.append({"y": c[1][1], "size": c[3], "cs": [c]})

        def hdist(c, row):
            return min(max(c[2][0] - k[2][2], k[2][0] - c[2][2], 0) for k in row["cs"])

        # Superscripts (m³, 1er, 3ème) sit on a raised baseline in a smaller size: attach each of their glyphs to
        # the horizontally touching row whose baseline is just below.
        for r in rows:
            if len(r["cs"]) > 8:
                continue
            below = [o for o in rows if o is not r and not o.get("merged") and len(o["cs"]) > 3
                     and 0 < o["y"] - r["y"] < 0.6 * o["size"] and r["size"] < o["size"] * 0.95]
            if not below:
                continue
            keep = []
            for c in r["cs"]:
                o = min(below, key=lambda o: hdist(c, o))
                if hdist(c, o) < 1.5:
                    o["cs"].append(c)
                else:
                    keep.append(c)
            r["cs"] = keep
            r["merged"] = not keep
        out = []
        for r in rows:
            if r.get("merged") or not r["cs"]:
                continue
            cells, cur, prev = [], "", None
            x0 = None
            for c in sorted(r["cs"], key=lambda c: c[2][0]):
                if prev is not None:
                    gap = c[2][0] - prev[2][2]
                    if gap > max(c[3], prev[3]) * 1.2:
                        cells.append((x0, prev[2][2], cur))
                        cur, x0 = "", None
                    elif gap > min(c[3], prev[3]) * 0.12 and not cur.endswith(" ") and c[0] != " ":
                        cur += " "
                if x0 is None:
                    x0 = c[2][0]
                cur += c[0]
                prev = c
            cells.append((x0, prev[2][2], cur))
            cells = [(a, b, re.sub(r" {2,}", " ", t.strip())) for a, b, t in cells if t.strip()]
            if cells:
                out.append({"y": r["y"], "cells": cells, "text": "  ".join(t for _, _, t in cells)})
        self._pages[pno] = out
        return out

    def lines(self, pno):
        return [r["text"] for r in self.rows(pno)]

    def text(self, pno):
        return "\n".join(self.lines(pno))


# ---------------------------------------------------------------------------------------------------------------
# Threshold extraction
# ---------------------------------------------------------------------------------------------------------------

LEVELS = ["vigilance", "alerte", "alerte_renforcee", "crise"]
CODE_LEVEL = {"DSV": "vigilance", "DSA": "alerte", "DSAR": "alerte_renforcee", "DCR": "crise",
              "PSV": "vigilance", "PSA": "alerte", "PSAR": "alerte_renforcee", "PCR": "crise"}
CODE_RE = re.compile(r"^(DSVP|DSARP|DSAP|DSV|DSAR|DSA|DCR1|DCR2|DCR|PSVP|PSARP|PSAP|PSV|PSAR|PSA|PCR|Débit de crise DCR"
                     r"|Débit de crise|Vigilance|Alerte|Crise)\b\s*(.*)$")
NUM = r"-?\s?\d+(?:,\d+)?"
UNIT = r"(?:m\s?[3³]\s?/\s?s|m\s?[3³]\s?/(?!\w)|l/s|m\s?3\s?/\s?h|m(?:\s?NGF)?)"
VALUE_RE = re.compile(rf"(?<![\w,])({NUM})\s?({UNIT})(?![\w/])")
BSS_RE = re.compile(r"\b(\d{5}X\d{4}/[A-Z0-9]+)\b")
STOPWORDS = {"bassin", "bassins", "sous", "secteur", "de", "la", "le", "les", "l", "du", "des", "et", "d", "sur", "en",
             "a", "au", "aux"}
PERIOD_SPRING = "printemps"
PERIOD_SUMMER = "ete"
PERIOD_ALL = "all"

COLUMNS = ["zone_code", "zone_nom_in_text", "zone_match_note", "cadre_id", "cadre_numero", "role", "indicator_kind",
           "station_name_in_text", "station_code", "match_method", "station_match_note", "level", "level_label_in_text",
           "threshold_value", "threshold_text", "unit", "period", "persistence", "article", "page", "source_excerpt"]


def norm(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def tokens(s):
    out = set()
    for t in norm(s).split():
        if t in STOPWORDS:
            continue
        out.add(t[:-1] if len(t) > 4 and t.endswith("s") else t)
    return out


def parse_value(text):
    """Number of a threshold string such as '- 6,72 m' or '0,45 m³/s'."""
    return float(re.sub(r"\s", "", VALUE_RE.search(text).group(1)).replace(",", "."))


def unit_of(unit_text, next_rows_text=""):
    u = re.sub(r"\s", "", unit_text).replace("³", "3")
    if u.startswith("m3/s") or u == "m3/":
        return "m3/s"
    if u == "m3/h":
        return "m3/h"
    if u == "l/s":
        return "l/s"
    if "NGF" in u or "NGF" in next_rows_text:
        return "m NGF"
    return "m"


# --- reading the order -------------------------------------------------------------------------------------------

def flat_rows(doc, first, last):
    """Rows of pages first..last as dicts with their page number."""
    out = []
    for p in range(first, last + 1):
        for r in doc.rows(p):
            out.append(dict(r, page=p))
    return out


def find_page(doc, pattern, start=1):
    rx = re.compile(pattern)
    for p in range(start, len(doc) + 1):
        if any(rx.search(t) for t in doc.lines(p)):
            return p
    return None


def persistence_text(doc, pattern):
    rx = re.compile(pattern)
    for p in range(1, len(doc) + 1):
        m = rx.search(" ".join(doc.lines(p)))
        if m:
            return m.group(0), p
    return None, None


def excerpt(rows, i0, i1):
    a, b = min(i0, i1), max(i0, i1)
    if rows[a]["page"] != rows[b]["page"]:
        a = b
    return "\n".join(r["text"] for r in rows[a:b + 1])[:200]


PREFIX_RE = re.compile(r"^(?:du \d\d/\d\d au \d\d/\d\d\s*:\s*)?<?\s*")


def cell_value(text, alone=False):
    """(value_text, unit_text) when the cell starts with a threshold value (after an optional 'du jj/mm au jj/mm :'
    and '<'); with alone=True the value must be the whole cell."""
    t = PREFIX_RE.sub("", text, count=1)
    m = VALUE_RE.match(t)
    if not m or (alone and t[m.end():].strip()):
        return None
    return m.group(0), m.group(2)


def assign_values(block_rows, code_cells):
    """Attach values to each code cell: in the same cell, else the next cell of the same row, else (tables whose
    values sit on their own lines, e.g. a depth above and a level in m NGF below) the free value cells right of the
    code and closest in height. Returns [(code_cell, [(row_index, value_text, unit_text, x0)])]."""
    used = set()
    out = []
    for cc in code_cells:
        ri, ci, code, rest = cc
        row = block_rows[ri]
        vals = []
        v = cell_value(rest) if rest else None
        if v:
            vals.append((ri, v[0], v[1], row["cells"][ci][0]))
            used.add((ri, ci))
        elif not rest or code in ("Vigilance", "Alerte", "Crise"):
            for cj in range(ci + 1, len(row["cells"])):
                v = cell_value(row["cells"][cj][2])
                if v:
                    vals.append((ri, v[0], v[1], row["cells"][cj][0]))
                    used.add((ri, cj))
                break
        out.append([cc, vals])
    pending = [o for o in out if not o[1]]
    if pending:
        for ri, row in enumerate(block_rows):
            for cj, (x0, x1, t) in enumerate(row["cells"]):
                v = cell_value(t, alone=True)
                if (ri, cj) in used or not v:
                    continue
                best = None
                for o in pending:
                    cri, cci = o[0][0], o[0][1]
                    crow = block_rows[cri]
                    if crow["page"] != row["page"] or x0 < crow["cells"][cci][1] - 5:
                        continue
                    dy = abs(crow["y"] - row["y"])
                    if dy < 20 and (best is None or dy < best[0]):
                        best = (dy, o)
                if best:
                    best[1][1].append((ri, v[0], v[1], x0))
                    used.add((ri, cj))
    return out


def label_below(block_rows, ri, cell, accepted):
    """A label continued on a following line of the same table cell ('PSAR' / 'P', 'DCR' / 'Riv')."""
    row = block_rows[ri]
    for nxt in block_rows[ri + 1:ri + 5]:
        if nxt["page"] != row["page"] or nxt["y"] - row["y"] > 20:
            break
        for c in nxt["cells"]:
            if c[0] < cell[1] + 3 and c[1] > cell[0] - 3:
                first = c[2].split()[0] if c[2].split() else ""
                if first in accepted:
                    return first
    return None


def station_kind(station_text, code):
    t = norm(station_text)
    if t.startswith("piezometre") or code.startswith("P"):
        return "piezo"
    return "flow"


def parse_ddt86(doc, cadre_id):
    """Framework orders written by DDT 86 (Clain, Dive du Nord, Vienne aval, Creuse-Gartempe): Annexe 2 holds one
    table per reference point, rows 'CODE value unit'. Returns raw threshold records."""
    first = find_page(doc, r"^Annexe 2 à l’arrêté cadre")
    last = find_page(doc, r"^Annexe 3 +à l’arrêté cadre", first) - 1
    rows = flat_rows(doc, first, last)
    persist, persist_page = persistence_text(doc, r"pendant deux jours consécutifs")
    records = []
    section = None
    block = None
    blocks = []
    for i, r in enumerate(rows):
        t = r["text"]
        m = re.match(r"^(?:\d\s*\S\s*)?(Sous.bassins?\b.*|Axe Vienne.*|Bassin de la [A-ZÉ].*|nappes captives de .*)$", t)
        if m and not t.startswith("Bassin de la VIENNE") and not t.startswith("Bassin du CLAIN"):
            name = m.group(1)
            if re.fullmatch(r"Sous.bassins?", name.strip()) and i + 1 < len(rows):
                name = name + " " + rows[i + 1]["text"]
            section = name.strip()
            block = None
            continue
        if re.match(r"(?i)^mesures (particulières au point de référence|générales au point nodal)", t):
            role = "nodal" if "nodal" in t.lower() else "reference"
            block = {"role": role, "section": section, "start": i, "rows": [], "station": None, "scope": None}
            rest = t.split(":", 1)[1].strip() if ":" in t else ""
            if rest:
                block["station"] = rest
            blocks.append(block)
            continue
        if block is None:
            continue
        if block["station"] is None:
            block["station"] = t
            continue
        if block["role"] == "nodal" and re.match(r"^à [A-ZÉ]", t) and not block["rows"]:
            block["station"] += " " + t
            continue
        if block["role"] == "nodal" and t.startswith("Site hydrométrique") and not block["rows"]:
            block["station"] = t  # nodal point given with its full plan (Clain at Poitiers)
            continue
        if block["scope"] is None and re.match(r"^Prélèvements .*(rattach|ensemble|bassin)", t):
            block["scope"] = t
        block["rows"].append(dict(r, idx=i))

    for b in blocks:
        brows = b["rows"]
        if not brows or not b["station"]:
            continue
        code_cells = []
        for ri, r in enumerate(brows):
            for ci, (x0, x1, t) in enumerate(r["cells"]):
                m = CODE_RE.match(t)
                if not m:
                    continue
                code = m.group(1)
                if code in ("Vigilance", "Alerte", "Crise") and ci != 0:
                    continue
                code_cells.append((ri, ci, code, m.group(2)))
        has_spring = any(re.search(r"(?i)printemps|dimanche de juin", r["text"]) for r in brows)
        state = PERIOD_SPRING if has_spring else PERIOD_ALL
        for (ri, ci, code, rest), vals in assign_values(brows, code_cells):
            label = code
            suffix = label_below(brows, ri, brows[ri]["cells"][ci], ("P", "Riv", "Np", "Renforcée"))
            if suffix and (suffix != "Renforcée" or code == "Alerte") and (suffix != "P" or code.startswith("PSAR")):
                label = code + " " + suffix
            base = label.replace(" ", "")
            if base in ("Vigilance",):
                level = "vigilance"
            elif base.startswith("AlerteRenforcée"):
                level = "alerte_renforcee"
            elif base == "Alerte":
                level = "alerte"
            elif base in ("Crise",) or base.startswith("Débitdecrise") or base.startswith("DCR"):
                level = "crise"
            else:
                key = base[:-1] if base.endswith("P") and base[:-1] in CODE_LEVEL else base
                level = CODE_LEVEL.get(key)
            if level is None:
                continue
            if b["role"] == "nodal" and code in ("DSA", "DCR", "Débit de crise", "Débit de crise DCR") and not has_spring:
                period = ""
            elif state == PERIOD_ALL:
                period = PERIOD_ALL
            else:
                period = state
            if state == PERIOD_SPRING and level == "alerte_renforcee":
                state = PERIOD_SUMMER
            for vri, vtext, vunit, vx in vals:
                unit = unit_of(vunit)
                # "65,45 m" with "NGF" on the line below, in the same column
                if unit == "m" and any(c[2] == "NGF" and abs(c[0] - vx) < 15
                                       for x in brows[vri + 1:vri + 4]
                                       if x["page"] == brows[vri]["page"] and x["y"] - brows[vri]["y"] < 16
                                       for c in x["cells"]):
                    unit = "m NGF"
                if unit == "m" and any(re.search(r"en m NGF", x["text"]) for x in brows[:ri + 1]):
                    unit = "m NGF"
                records.append({
                    "cadre_id": cadre_id, "section": b["section"], "scope": b["scope"], "role": b["role"],
                    "station": b["station"], "code": code, "label": label, "level": level, "period": period,
                    "value_text": vtext, "unit": unit, "page": brows[vri]["page"],
                    "excerpt": excerpt(rows, brows[ri]["idx"], brows[vri]["idx"]),
                    "article": "Annexe 2 (plans d'alerte, art. 3.1)",
                    "persistence": f"{persist} (art. 5.1, p. {persist_page})" if persist else "",
                    "kind": station_kind(b["station"], code),
                })
    return records


def parse_cogesteau(doc, cadre_id):
    """Cogest'Eau framework order (Charente, readable text layer): Annexe 3 has one table per alert zone with rows
    'level  < value unit'. Only zones listing communes of the Vienne are kept."""
    first = find_page(doc, r"^ANNEXE 3 à l’arrêté cadre")
    rows = flat_rows(doc, first, len(doc))
    spring_p, spring_page = persistence_text(doc, r"pendant au moins deux \(2\) jours consécutifs")
    weekly, weekly_page = persistence_text(doc, r"appliquées au commencement d'une nouvelle période hebdomadaire")
    records, sections, cur = [], [], None
    for i, r in enumerate(rows):
        t = r["text"]
        if re.match(r"^\d+\. [A-Z]", t) and i + 1 < len(rows) and not re.match(r"^\d+\. [A-Z]", rows[i + 1]["text"]):
            if cur and cur["title"] == t:
                continue
            cur = {"title": t, "rows": [], "station": None, "vienne": False}
            sections.append(cur)
            continue
        if cur is None:
            continue
        if t.startswith("DÉPARTEMENT DE LA VIENNE"):
            cur["vienne"] = True
        m = re.match(r"^Indicateurs de référence :\s*(.*)$", t)
        if m:
            cur["station"] = m.group(1) or (rows[i + 1]["text"] if i + 1 < len(rows) else "")
            continue
        cur["rows"].append(dict(r, idx=i))
    labels = ["Alerte Renforcée Printemps", "Alerte Printemps", "Alerte Renforcée", "Alerte", "Crise"]
    for sec in sections:
        if not sec["vienne"] or not sec["station"]:
            continue
        brows = sec["rows"]
        code_cells = []
        for ri, r in enumerate(brows):
            for k, (x0, x1, t) in enumerate(r["cells"]):
                lab = next((lb for lb in labels if t == lb or t.startswith(lb + " ")), None)
                if lab and (k == 0 or r["cells"][k - 1][2] in ("Période", "Période d'étiage")):
                    # "Alerte Renforcée" on one line and "Printemps" on the next one
                    if lab == "Alerte Renforcée" and label_below(brows, ri, r["cells"][k], ("Printemps",)):
                        lab = "Alerte Renforcée Printemps"
                    code_cells.append((ri, k, lab, t[len(lab):].strip() if t != lab else ""))
                    break
        for (ri, ci, lab, rest), vals in assign_values(brows, code_cells):
            spring = lab.endswith("Printemps")
            level = {"Alerte Printemps": "alerte", "Alerte Renforcée Printemps": "alerte_renforcee",
                     "Alerte": "alerte", "Alerte Renforcée": "alerte_renforcee", "Crise": "crise"}[lab]
            for vri, vtext, vunit, vx in vals:
                row_text = brows[vri]["text"]
                sub = re.search(r"du (\d\d/\d\d) au (\d\d/\d\d)", row_text)
                period = f"du {sub.group(1)} au {sub.group(2)}" if sub else (PERIOD_SPRING if spring else PERIOD_SUMMER)
                if spring or level == "crise":
                    pers = f"{spring_p} (Annexe 2 § 3, p. {spring_page})"
                else:
                    pers = f"{weekly} (Annexe 2 § 3.3, p. {weekly_page})"
                records.append({
                    "cadre_id": cadre_id, "section": sec["title"], "scope": None, "role": "reference",
                    "station": sec["station"], "code": lab, "label": lab, "level": level, "period": period,
                    "value_text": vtext, "unit": unit_of(vunit), "page": brows[vri]["page"],
                    "excerpt": excerpt(rows, brows[ri]["idx"], brows[vri]["idx"]),
                    "article": "Annexe 3 (mesures de limitation par zone d'alerte ; seuils : Annexe 2 § 2)",
                    "persistence": pers, "kind": "piezo" if "Piézomètre" in sec["station"] else "flow",
                })
    return records


# --- periods as written ----------------------------------------------------------------------------------------

def period_texts(doc, kind):
    """Validity periods quoted from the order (article 3 for DDT 86 orders, article 2 for Cogest'Eau)."""
    if kind == "ddt86":
        out = {}
        for p in range(1, 8):
            for t in doc.lines(p):
                m = re.search(r"la gestion de printemps (du .*?inclus(?: \(minuit\))?)", t)
                if m:
                    out[PERIOD_SPRING] = "printemps : " + m.group(1)
                m = re.search(r"la gestion d’été (du .*?inclus)", t)
                if m:
                    out[PERIOD_SUMMER] = "été : " + m.group(1)
            if len(out) == 2:
                break
        out[PERIOD_ALL] = "du 1er avril au 31 octobre"
        return out
    return {PERIOD_SPRING: "printemps : du 1er avril au 1er juin à 8H00",
            PERIOD_SUMMER: "étiage : du 1er juin à 8H00 au 31 octobre à 24H00",
            PERIOD_ALL: "du 1er avril au 31 octobre"}


# --- stations --------------------------------------------------------------------------------------------------

EXTRA_DEPTS = {"hydro": ["16", "37", "49"], "piezo": ["16", "49"]}


def station_lists():
    hydro, piezo = [], []
    for d in ["86", "79", "17"]:
        for kind, lst in (("hydrometrie", hydro), ("piezometrie", piezo)):
            f = DATA / "hubeau" / kind / f"stations_{d}.json"
            if f.exists():
                lst.extend(json.loads(f.read_text()))
    for d in EXTRA_DEPTS["hydro"]:
        hydro.extend(hubeau_all("https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations",
                                {"code_departement": d, "size": 1000, "format": "json"},
                                OUT / "hubeau" / f"hydro_stations_{d}.json"))
    for d in EXTRA_DEPTS["piezo"]:
        piezo.extend(hubeau_all("https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/stations",
                                {"code_departement": d, "size": 5000, "format": "json"},
                                OUT / "hubeau" / f"piezo_stations_{d}.json"))
    seen, uh = set(), []
    for s in hydro:
        if s["code_station"] not in seen:
            seen.add(s["code_station"])
            uh.append(s)
    seen, up = set(), []
    for s in piezo:
        if s["code_bss"] not in seen:
            seen.add(s["code_bss"])
            up.append(s)
    return uh, up


def parse_station(text):
    """(name, place/commune, river, qualifier, bss code) from the station line of the order."""
    t = re.sub(r"\s+", " ", text.replace("�", "-")).strip()
    bss = BSS_RE.search(t)
    qual = re.findall(r"\(([^)]*)\)", t)
    t0 = re.sub(r"\([^)]*\)", " ", t)
    river = None
    m = re.search(r"\bsur (?:la |le |l’|l')(\w[\w\- ]*)$", t0.strip())
    if m:
        river = m.group(1)
        t0 = t0[:m.start()]
    m = re.search(r"bassin (?:de la |du |de l’|de l')(\w+)", t0)
    if m and not river:
        river = m.group(1)
    place = None
    m = re.search(r"\b(?:à|aux) ([A-ZÉ][\w’'\- ]+?)\s*$", t0.strip())
    if m:
        place = m.group(1).strip()
    m = re.match(r"^(?:Site hydrométrique|Station(?: de)?|Piézomètre|Commune de [^:]+: Piézomètre)\s*(?:de la |des |du |de |d’|d')?(.+)$",
                 t0.strip())
    name = m.group(1).strip() if m else t0.strip()
    if place and name.endswith(place):
        name = re.sub(r"\s+(?:à|aux)\s+" + re.escape(place) + r"$", "", name).strip()
    return name, place, river, [q for q in qual if not re.fullmatch(r"\d\d", q)], bss.group(1) if bss else None


def compact(s):
    return norm(s).replace(" ", "")


def match_hydro(name, place, river, quals, hydro):
    target = place or name
    tn = norm(target)
    if not tn:
        return None, "none", ""
    cands = []
    for s in hydro:
        com = norm(s.get("libelle_commune"))
        lib = norm(s.get("libelle_station"))
        if com == tn or tn.startswith(com + " ") or re.search(r"\ba " + re.escape(tn) + r"\b", lib):
            cands.append(s)
    note = ""
    if len(cands) > 1 and quals:
        q = [s for s in cands if any(norm(x) and norm(x) in norm(s.get("libelle_station")) for x in quals)]
        cands = q or cands
    if len(cands) > 1 and river:
        r = [s for s in cands if norm(river) in norm(s.get("libelle_cours_eau"))
             or norm(river) in norm(str(s.get("libelle_station")).split(" à ")[0])]
        cands = r or cands
    if len(cands) > 1:
        open_ = [s for s in cands if s.get("en_service") is not False]
        if len(open_) == 1:
            note = "seule station en service parmi " + ", ".join(s["code_station"] for s in cands) + " ; "
            cands = open_
    if len(cands) == 1:
        s = cands[0]
        return s["code_station"], "name", note + f"Hub'Eau: {s['libelle_station']} ({s.get('code_departement')})"
    if cands:
        note = "plusieurs stations possibles: " + ", ".join(
            f"{s['code_station']} {s['libelle_station']} ({s.get('code_departement')})" for s in cands[:5])
    else:
        note = "aucune station Hub'Eau hydrométrie trouvée"
    return None, "none", note


def match_piezo_name(name, piezo):
    n = compact(re.sub(r"(?i)^piézomètre\s+", "", name))
    out = []
    for s in piezo:
        lib = compact(re.sub(r"(?i)piézomètre", "", s.get("libelle_pe") or ""))
        if not lib:
            continue
        if lib == n or (min(len(lib), len(n)) >= 5 and (lib in n or n in lib)):
            out.append(s)
    return out


def match_stations(records, hydro, piezo):
    """Fill station_code / match_method for every record (one decision per distinct station text)."""
    by_text = {}
    for r in records:
        by_text.setdefault((r["station"], r["kind"]), None)
    decided = {}
    # pass 1: code in text, or a unique name
    for (text, kind) in by_text:
        name, place, river, quals, bss = parse_station(text)
        if bss:
            known = [s for s in piezo if s["code_bss"] == bss]
            decided[(text, kind)] = (bss, "code_in_text",
                                     f"Hub'Eau: {known[0].get('libelle_pe')} ({known[0]['nom_commune']})" if known
                                     else "code absent des listes Hub'Eau chargées")
        elif kind == "piezo":
            c = match_piezo_name(name, piezo)
            if len(c) > 1 and place:
                c = [s for s in c if norm(s["nom_commune"]) == norm(place)] or c
            if len(c) == 1:
                decided[(text, kind)] = (c[0]["code_bss"], "name",
                                         f"Hub'Eau: {c[0].get('libelle_pe')} ({c[0]['nom_commune']})")
        else:
            code, how, note = match_hydro(name, place, river, quals, hydro)
            decided[(text, kind)] = (code, how, note)
    taken = {v[0] for v in decided.values() if v and v[0]}
    # pass 2: piezometers by commune, among stations not already given to another named point
    for (text, kind) in by_text:
        if (text, kind) in decided:
            continue
        name, place, river, quals, bss = parse_station(text)
        cands = []
        if place:
            pt = tokens(place)
            cands = [s for s in piezo if s["code_bss"] not in taken and pt and pt <= tokens(s["nom_commune"])]
            same = [s for s in cands if norm(s["nom_commune"]) == norm(place)]
            cands = same or cands
        if len(cands) == 1:
            s = cands[0]
            decided[(text, kind)] = (s["code_bss"], "commune",
                                     f"seule station Hub'Eau restante sur la commune {s['nom_commune']} "
                                     f"(libellé {s.get('libelle_pe')}) — à confirmer")
        else:
            decided[(text, kind)] = (None, "none", ("plusieurs stations possibles sur la commune: " +
                                                    ", ".join(s["code_bss"] for s in cands[:5])) if cands
                                     else "aucune station Hub'Eau piézométrie trouvée")
    return decided


# --- zones -----------------------------------------------------------------------------------------------------

def zone_tokens(zone_nom):
    part = zone_nom.split(" - ", 1)[1] if " - " in zone_nom else zone_nom
    return tokens(part)


def match_zones(section, scope, cadre_id, zones):
    """VigiEau 2022 zones (of this framework order) named by the section header of the table."""
    if not section:
        return [], ("le tableau ne nomme pas de zone d'alerte (prélèvements rattachés à l'indicateur) ; "
                    "les zones VigiEau 2022 de ce bassin ne sont pas nommées dans l'arrêté-cadre")
    st = tokens(section)
    mine = zones[zones.arrete_cadre_id == cadre_id].drop_duplicates("zone_code")
    exact = [z for _, z in mine.iterrows() if zone_tokens(z.zone_nom) and zone_tokens(z.zone_nom) <= st]
    if exact and scope and re.search(r"(?i)\bbassins? de", scope):
        sc = tokens(re.split(r"(?i)\bbassins?\b", scope, maxsplit=1)[1])
        narrowed = [z for z in exact if zone_tokens(z.zone_nom) <= sc]
        if narrowed:
            exact = narrowed
    if exact:
        return [(z.zone_code, z.zone_nom) for z in exact], "nom identique"
    approx = [z for _, z in mine.iterrows() if len(zone_tokens(z.zone_nom) & st) >= 2]
    if approx:
        return [(z.zone_code, z.zone_nom) for z in approx], (
            "nom approchant (mots communs: " + ", ".join(sorted(zone_tokens(approx[0].zone_nom) & st)) + ") — à confirmer")
    return [], "aucune zone VigiEau 2022 de ce nom"


# --- main ------------------------------------------------------------------------------------------------------

def framework_orders(dept):
    meta = pd.read_csv(DATA / "vigieau" / f"arretes_{2022}_{dept}.csv")
    meta = meta[["arrete_cadre.id", "arrete_cadre.numero"]].drop_duplicates()
    return {int(r["arrete_cadre.id"]): r["arrete_cadre.numero"] for _, r in meta.iterrows()}


def identical_pdfs(paths):
    import hashlib
    h = {}
    for p in paths:
        h.setdefault(hashlib.md5(Path(p).read_bytes()).hexdigest(), []).append(p)
    return [v for v in h.values() if len(v) > 1]


def build(dept="86"):
    numeros = framework_orders(dept)
    zones = pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv")
    pdfs = {cid: PDF_DIR / dept / f"cadre_{cid}.pdf" for cid in numeros}
    duplicates = {}
    for group in identical_pdfs([p for p in pdfs.values() if p.exists()]):
        ids = sorted(int(Path(p).stem.split("_")[1]) for p in group)
        for other in ids[1:]:
            duplicates[other] = ids[0]
    hydro, piezo = station_lists()
    raw = []
    for cid, path in sorted(pdfs.items()):
        if cid in duplicates or not path.exists():
            continue
        doc = PdfText(path)
        if find_page(doc, r"^Annexe 2 à l’arrêté cadre"):
            recs, periods = parse_ddt86(doc, cid), period_texts(doc, "ddt86")
        elif find_page(doc, r"^ANNEXE 3 à l’arrêté cadre"):
            recs, periods = parse_cogesteau(doc, cid), period_texts(doc, "cogesteau")
        else:
            recs, periods = [], {}
            print(f"  WARNING: no threshold table found in {path}", file=sys.stderr)
        for r in recs:
            r["period"] = periods.get(r["period"], r["period"])
        raw.extend(recs)
    decided = match_stations(raw, hydro, piezo)
    out = []
    for cid_target in sorted(pdfs):
        src = duplicates.get(cid_target, cid_target)
        for r in raw:
            if r["cadre_id"] != src:
                continue
            code, how, snote = decided[(r["station"], r["kind"])]
            zlist, znote = match_zones(r["section"], r["scope"], cid_target, zones)
            if r["role"] == "nodal" and r["section"] is None:
                znote = "point nodal : s'applique à l'ensemble du bassin (art. 4.5)"
            if src != cid_target:
                znote += f" ; PDF identique (même md5) à cadre_{src}.pdf"
            base = {
                "zone_nom_in_text": r["section"] or r["scope"] or "", "zone_match_note": znote,
                "cadre_id": cid_target, "cadre_numero": numeros[cid_target], "role": r["role"],
                "indicator_kind": r["kind"], "station_name_in_text": r["station"], "station_code": code or "",
                "match_method": how, "station_match_note": snote, "level": r["level"],
                "level_label_in_text": r["label"], "threshold_value": parse_value(r["value_text"]),
                "threshold_text": r["value_text"], "unit": r["unit"], "period": r["period"],
                "persistence": r["persistence"], "article": r["article"], "page": r["page"],
                "source_excerpt": r["excerpt"],
            }
            for zc, _ in (zlist or [("", "")]):
                out.append(dict(base, zone_code=zc))
    df = pd.DataFrame(out, columns=COLUMNS)
    return df, {"duplicates": duplicates, "zones": zones, "numeros": numeros}


DOC = DATA.parent / "docs"
LEVEL_FR = {"vigilance": "Vigilance", "alerte": "Alerte", "alerte_renforcee": "Alerte renforcée", "crise": "Crise"}

# Gaps that need a sentence, each checked against the decoded text of the order (page numbers are PDF pages).
NOTES = {
    29769: [
        "Les 7 zones VigiEau 2022 de la Dive du Nord (secteurs Briande, Grimaudière, Dive canalisée, Marais de la "
        "Dive, Petite Maine, sources de la Dive, Prepson) ne sont pas nommées dans l'arrêté-cadre : l'Annexe 2 "
        "rattache les prélèvements aux indicateurs (Pouançay ; Cuhon 1 et 2 ; Doué-la-Fontaine) par listes de "
        "communes (p. 22). Aucun `zone_code` n'est donc rempli pour ce bassin. Un rattachement par commune "
        "(communes de l'Annexe 2 × géométrie des zones VigiEau) reste possible mais n'est pas fait ici.",
        "Point nodal « Tht du bassin du Thouet à Montreuil Bellay » (49) : deux stations Hub'Eau en service à "
        "Montreuil-Bellay (L840211001 Pont Napoléon, L840211002 Montreuil St Eloi) ; l'arrêté ne dit pas laquelle.",
        "Cuhon 1 et 2 : seuils en m négatifs (profondeur) ; Doué-la-Fontaine : seuils en m NGF (en-tête « NIVEAU "
        "en m NGF », p. 24).",
        "Pouançay : deux seuils de crise d'été, « DCR Riv » 0,45 m³/s (prélèvements en cours d'eau) et « DCR Np » "
        "0,36 m³/s (prélèvements en nappe), p. 23.",
    ],
    29791: [
        "cadre_29791.pdf et cadre_30005.pdf sont identiques octet pour octet (même md5) : les lignes de 30005 sont "
        "une copie de celles de 29791 (mêmes pages).",
        "« DIVE DE COUHE ‒ BOULEURE » (p. 27) est rattaché à la zone VigiEau « Dive du Sud et de la Bouleure » "
        "(75_86_0014) sur deux mots communs : rapprochement à confirmer.",
        "« nappes captives de l'INFRA-TOARCIEN » (p. 48-52, piézomètres Bréjeuille infra, Choué, Fontjoise, La "
        "Preille, La Raudière, Rouillé, Saizines) n'a pas de zone VigiEau 2022 du même nom : `zone_code` vide.",
        "Piézomètre du Bé de Sommières (Clain amont, p. 26) : pas de seuils par niveau ; le texte prévoit seulement "
        "des « mesures particulières » quand le niveau atteint « ‒ 7,64 mètres ». Non repris dans la table.",
        "Source de La Douce (Clouère, p. 31) : seuils en m3/h, sans station Hub'Eau ; la ligne « Débit réservé "
        "36 m3/h » n'est pas un niveau de restriction et n'est pas reprise.",
        "Lavoir des Roches-Prémaries (Clain aval, p. 47) : seuils en l/s, sans station Hub'Eau ; DSA et DSAR valent "
        "tous deux 15 l/s dans le texte.",
        "Sarzec (Clain aval, p. 46) : chaque niveau est donné deux fois, en profondeur (m) et en m NGF (« Cote NGF "
        "du repère : 81,85m ») ; les deux valeurs sont dans la table. Pas de station Sarzec dans Hub'Eau "
        "(à Montamisé, Hub'Eau n'a que 05901X0046/P « MORTIER », dernière mesure en 2001, et 05901X0017/P, dernière "
        "mesure en 1995).",
        "Bréjeuille supra « à Rom (79) » et Bréjeuille infra : absents des stations Hub'Eau piézométrie (79 et 86).",
        "Renardières (Saint-Romain) et Vallée Moreau (Roches-Prémarie-Andillé) : code BSS trouvé par commune "
        "(STROMAIN, VAMOREAU), pas par nom : à confirmer.",
        "Coquille du texte : au point de Poitiers (p. 23 et 45), le seuil de vigilance d'été est écrit « DSVP » "
        "(3,4 m³/s) ; il est classé en été d'après sa place dans le tableau.",
        "Point nodal de Poitiers : seuils SDAGE (DSA 3 m3/s, débit de crise 1,9 m3/s, p. 22) et plan complet "
        "(p. 23) qui s'appliquent à tout le bassin du Clain (art. 4.5) ; `zone_code` vide, `role` = nodal.",
    ],
    29799: [
        "« 1 ‒ Axe Vienne » (rivière Vienne, indicateurs Lussac-les-Châteaux, Ingrandes-sur-Vienne, Nouâtre) n'a pas "
        "de zone VigiEau 2022 du même nom en Vienne : `zone_code` vide.",
        "La section « 2 ‒ Sous-bassins Blourde, Blourde Talbat, Issoire Blourde, Vienne Amont » couvre trois zones "
        "VigiEau (0022, 0023, 0024) ; « 3 ‒ Clain Creuse ‒ Talbat Clain » en couvre deux (0019, 0021). Ces zones "
        "n'ont pas de station propre : leurs seuils sont ceux de Lussac-les-Châteaux ou d'Ingrandes-sur-Vienne.",
        "Le seuil de vigilance de printemps est écrit « DSV » (au lieu de « DSVP ») pour Ingrandes (p. 29, 30, 33) "
        "et Thuré (p. 31) ; il est classé au printemps d'après sa place dans le tableau.",
        "Nouâtre (37) : un seul jeu de seuils « du 1er avril au 31 octobre » (p. 25).",
    ],
    29800: [
        "« Bassin de la GARTEMPE et de l'ANGLIN » couvre deux zones VigiEau : Montmorillon (« bassin de la "
        "Gartempe ») → 75_86_0006, Angles-sur-l'Anglin (« bassin de l'Anglin ») → 75_86_0001, Vicq-sur-Gartempe "
        "(point nodal et plan complet, « bassins de la Gartempe et de l'Anglin ») → les deux.",
        "Veude-Négron : la station de référence Léméré et le point nodal Nouâtre sont en Indre-et-Loire (37).",
        "Leugny : un seul jeu de seuils « du 1er avril au 31 octobre » (p. 26).",
    ],
    29822: [
        "Arrêté-cadre Cogest'Eau (bassin de la Charente, 14 zones) : seules les zones qui listent des communes de la "
        "Vienne sont reprises : Charente-Amont (station de Vindelle, 16) et Nappe de la Bonnardelière (piézomètre, "
        "86). Les seuils viennent des tableaux par zone de l'Annexe 3 (p. 20, 22) ; ils sont aussi résumés dans "
        "l'Annexe 2 § 2 (p. 14).",
        "Pas de seuil de vigilance dans cet arrêté : 2 niveaux au printemps (Alerte Printemps, Alerte Renforcée "
        "Printemps), 3 en étiage (Alerte, Alerte Renforcée, Crise).",
        "Incohérence du texte : l'Alerte Printemps de Vindelle vaut 7 m3/s du 01/04 au 15/05, puis 4,5 m3/s « du "
        "16/05 au 01/06 » dans l'Annexe 3 (p. 20) mais « du 16/05 au 18/06 » dans l'Annexe 2 (p. 14). La table "
        "garde l'Annexe 3. L'article 2 (p. 4) fixe le printemps « du 1er avril au 1er juin à 8H00 ».",
        "Vindelle : deux stations Hub'Eau (R222001001 « La Côte », hors service ; R222001003 « Coursac », en "
        "service) ; la station en service est retenue, à confirmer.",
        "Nappe de la Bonnardelière : aucune zone VigiEau 2022 de ce nom en Vienne (la seule zone Cogest'Eau en 86 "
        "est 75_86_0002 « Charente Amont ») ; `zone_code` vide. Le texte place le piézomètre à "
        "Saint-Pierre-d'Exideuil, Hub'Eau à Blanzay (même libellé BONNARDELIERE).",
        "Point nodal de Vindelle (DOE 3 m3/s, DCR 2,5 m³/s, p. 19) : non repris (le DCR SDAGE n'est pas un niveau "
        "de l'arrêté ; le seuil « Crise » de la zone est 2,7 m3/s).",
    ],
}


def fmt_cell(g):
    vals = []
    for r in g.itertuples():
        t = r.threshold_text if r.unit not in ("m NGF",) or "NGF" in r.threshold_text else f"{r.threshold_text} NGF"
        lab = r.level_label_in_text
        vals.append(f"{lab} {t}")
    return " ; ".join(dict.fromkeys(vals))


def write_doc(df, info, dept, path):
    zones = info["zones"].drop_duplicates("zone_code").sort_values("zone_code")
    numeros = info["numeros"]
    base = df[~df.cadre_id.isin(list(info["duplicates"]))]
    ok = df[df.station_code.ne("") & df.zone_code.ne("")]
    ref = ok[ok.role == "reference"]
    cov_any = [z for z in zones.zone_code if {"alerte", "crise"} <= set(ok[ok.zone_code == z].level)]
    cov_ref = [z for z in zones.zone_code if {"alerte", "crise"} <= set(ref[ref.zone_code == z].level)]
    L = []
    w = L.append
    w(f"# Seuils des arrêtés-cadres 2022 — Vienne ({dept})")
    w("")
    w("Généré par `python -m src.regles.seuils 86` (ne pas éditer à la main). Table complète : "
      f"`data/regles/seuils_{dept}.csv` ({len(df)} lignes, une par zone × station × niveau × période).")
    w("")
    w("## Ce que contient la table")
    w("")
    w("- Chaque seuil est recopié tel qu'écrit (`threshold_text`), avec l'arrêté-cadre, l'annexe/article, la page du "
      "PDF et un extrait (`source_excerpt`). Le test `tests/test_seuils.py` vérifie que chaque `threshold_text` et "
      "chaque extrait figurent dans le texte de leur page.")
    w("- Quatre PDF sur cinq (Ghostscript) n'ont pas de couche texte exploitable (polices sans table Unicode). Le "
      "texte est reconstruit sans OCR : chaque glyphe embarqué est comparé, contour par contour, à la police Arial "
      "installée ; un contour identique donne la lettre, sinon le caractère reste `�` (jamais deviné). Les seuils "
      "ont été relus sur les pages rendues (exemples : Dive du Nord p. 23, Clain p. 46). Le PDF Cogest'Eau "
      "(29822) a une vraie couche texte.")
    w("- `role` : `reference` = point de référence d'une zone ; `nodal` = point nodal SDAGE, dont le franchissement "
      "(DSA, DCR) s'applique à tout le bassin (art. 4.5 des arrêtés DDT 86).")
    w("- Les niveaux suivent VigiEau : vigilance, alerte, alerte_renforcee, crise. DCR1/DCR2 (et « DCR Riv » / "
      "« DCR Np ») sont tous `crise` ; `level_label_in_text` garde le libellé exact.")
    w("")
    w("### Unités")
    w("")
    for u, n in df.drop_duplicates(["cadre_id", "station_name_in_text", "level_label_in_text", "threshold_text",
                                    "period", "role"]).unit.value_counts().items():
        w(f"- `{u}` : {n} seuils")
    w("")
    w("Piézomètres : les arrêtés DDT 86 donnent presque tous des **profondeurs en mètres, écrites en négatif** "
      "(« -17,60 m »). Elles se comparent à `-profondeur_nappe` de Hub'Eau (ordres de grandeur cohérents : Cuhon 1, "
      "profondeur 15,54 m le 1/08/2022, seuils -15,60 à -20 m). Deux points sont en **m NGF**, à comparer à "
      "`niveau_nappe_eau` : Doué-la-Fontaine (Dive du Nord) et la seconde colonne de Sarzec (Clain), où le texte "
      "donne la cote du repère (81,85 m) : 81,85 − 16,40 = 65,45. Le repère de l'arrêté et celui de Hub'Eau ne "
      "sont pas garantis identiques : à vérifier station par station avant de tracer la ligne de seuil.")
    w("")
    w("### Saisons")
    w("")
    w("Oui, les seuils changent avec la saison. Arrêtés DDT 86 (art. 3) : gestion de printemps « du 1er avril au "
      "3eme dimanche de juin inclus (minuit) », gestion d'été « du 3eme dimanche de juin (minuit) au 31 octobre "
      "inclus » ; quelques points n'ont qu'un jeu de seuils du 1er avril au 31 octobre (Nouâtre, Leugny, "
      "Doué-la-Fontaine, source de La Douce, lavoir des Roches-Prémaries). Au printemps il n'y a pas de niveau crise : "
      "l'alerte renforcée de printemps interdit déjà les prélèvements. Cogest'Eau (art. 2) : printemps du 1er avril "
      "au 1er juin à 8H00, étiage ensuite ; l'Alerte Printemps de Vindelle a deux valeurs selon la quinzaine. Les "
      "seuils SDAGE des points nodaux (DSA, DCR) n'ont pas de période (`period` vide).")
    w("")
    w("### Persistance")
    w("")
    w("Arrêtés DDT 86, art. 5.1 : franchissement constaté « pendant deux jours consécutifs » (moyenne journalière). "
      "Cogest'Eau, Annexe 2 § 3 : « pendant au moins deux (2) jours consécutifs » au printemps et pour la crise ; en "
      "étiage, alerte et alerte renforcée s'appliquent « au commencement d'une nouvelle période hebdomadaire » si la "
      "moyenne journalière est passée sous le seuil.")
    w("")
    w("## Couverture des 27 zones 2022")
    w("")
    w(f"- **{len(cov_any)}/27** zones ont au moins un seuil `alerte` et un seuil `crise` sur une station dont le code "
      f"Hub'Eau est trouvé ; **{len(cov_ref)}/27** en ne comptant que les points de référence (hors points nodaux).")
    missing = [z for z in zones.zone_code if z not in cov_any]
    w(f"- Zones sans seuil : {len(missing)} — " + ", ".join(
        f"{z} ({zones.set_index('zone_code').zone_nom[z].split(' - ')[-1]})" for z in missing) +
      ". Raison : l'arrêté-cadre de la Dive du Nord ne nomme pas ces secteurs (voir plus bas).")
    w("")
    w("| zone | nom VigiEau | arrêté-cadre | stations (codes) | niveaux trouvés | rattachement |")
    w("|---|---|---|---|---|---|")
    for z in zones.itertuples():
        m = df[(df.zone_code == z.zone_code) & (df.cadre_id == z.arrete_cadre_id)]
        if not len(m):
            m = df[df.zone_code == z.zone_code]
        st = ", ".join(sorted({(c or "—") for c in m.station_code}))
        lv = ", ".join(lvl for lvl in LEVELS if lvl in set(m.level))
        note = m.zone_match_note.iloc[0].split(" ; ")[0] if len(m) else "non nommée dans l'arrêté-cadre"
        w(f"| {z.zone_code} | {z.zone_nom} | {z.arrete_cadre_id} | {st or '—'} | {lv or '—'} | {note} |")
    w("")
    w("## Stations hors Vienne (séries à télécharger)")
    w("")
    out86 = base[base.station_match_note.str.contains(r"\((?:16|37|49|79|17)\)") |
                 base.station_name_in_text.str.contains(r"\((?:16|37|49|79)\)") |
                 base.station_code.str.startswith(("04855", "R222", "L7", "L84"))]
    for r in out86.drop_duplicates("station_name_in_text").itertuples():
        w(f"- {r.station_name_in_text} — `{r.station_code or 'non trouvé'}` ({r.match_method}) — "
          f"{r.station_match_note}")
    w("")
    w("## Tables par arrêté-cadre")
    for cid in sorted(base.cadre_id.unique()):
        g = base[base.cadre_id == cid]
        w("")
        dup = [a for a, b in info["duplicates"].items() if b == cid]
        w(f"### {numeros[cid]} (cadre_{cid}.pdf" + (f", identique à cadre_{dup[0]}.pdf" if dup else "") + ")")
        w("")
        for note in NOTES.get(cid, []):
            w(f"- {note}")
        w("")
        w("| zone(s) | rôle | station (texte) | code | période | Vigilance | Alerte | Alerte renforcée | Crise | p. |")
        w("|---|---|---|---|---|---|---|---|---|---|")
        keys = ["zone_nom_in_text", "role", "station_name_in_text", "period"]
        for k, b in g.groupby(keys, sort=False):
            zc = ", ".join(sorted({z for z in b.zone_code if z})) or "—"
            cells = []
            for lvl in LEVELS:
                cells.append(fmt_cell(b[b.level == lvl].drop_duplicates(["level_label_in_text", "threshold_text"]))
                             or "—")
            per = k[3] or "(sans période)"
            pages = ", ".join(sorted({str(p) for p in b.page}, key=int))
            w(f"| {zc} | {k[1]} | {k[2]} | {b.station_code.iloc[0] or '—'} | {per} | " + " | ".join(cells) +
              f" | {pages} |")
    w("")
    w("## Lacunes de rattachement des stations")
    w("")
    for r in base.drop_duplicates("station_name_in_text").itertuples():
        if r.match_method in ("none", "commune"):
            w(f"- {r.station_name_in_text} : {r.match_method} — {r.station_match_note}")
    w("")
    path.write_text("\n".join(L) + "\n")


def main(dept):
    df, info = build(dept)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"seuils_{dept}.csv"
    df.to_csv(path, index=False)
    zones = info["zones"].drop_duplicates("zone_code")
    ok = df[df.station_code.ne("") & df.zone_code.ne("")]
    covered = [z for z in zones.zone_code if {"alerte", "crise"} <= set(ok[ok.zone_code == z].level)]
    print(f"wrote {path}: {len(df)} rows, {df.station_name_in_text.nunique()} stations, "
          f"{len(covered)}/{len(zones)} zones with an alerte and a crise threshold at a matched station")
    for a, b in info["duplicates"].items():
        print(f"  cadre_{a}.pdf is byte-identical to cadre_{b}.pdf: rows copied")
    doc = DOC / f"seuils_{dept}.md"
    write_doc(df, info, dept, doc)
    print(f"wrote {doc}")


if __name__ == "__main__" and len(sys.argv) > 2 and sys.argv[1] == "dump":
    d = PdfText(sys.argv[2])
    for p in range(1, len(d) + 1):
        print(f"=====PAGE {p}=====")
        print(d.text(p))
elif __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "86")
