"""Batch rule extraction (stage a): the Nebius extraction model reads each readable order ONCE, page by page, and
writes rows of the rules table (src/assistant/schema.py). Every row is validated with pydantic and checked against
the text of its cited page; rows that fail after one retry go to data/rules/rejected_<dept>.json, never patched.

    python -m src.assistant.extract 86                      # full run (cached per page in data/rules/cache_86/)
    python -m src.assistant.extract 86 --pages 29791:24,29769:7   # only these chunks (trial)
    python -m src.assistant.extract 86 --offline            # no model call: rebuild outputs from the cache only

Outputs: data/rules/rules_<dept>.json (RulesTable), data/rules/rejected_<dept>.json, docs/rules_<dept>.md.
Zone convention: a row that applies to every zone of its order has applies_to_all_zones=true and zone_codes=[];
otherwise zone_codes lists the order's zones it applies to (never empty).
"""

import argparse
import collections
import hashlib
import json
import re
import sys
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from pydantic import ValidationError

from src.assistant.schema import Level, Measure, RuleRow, RulesTable, UserType, WaterUse

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RULES = DATA / "rules"
DOCS = ROOT / "docs"
PROMPT_VERSION = "v8"
MODEL_NAME = "nebius_extraction"
MAX_TOKENS = 6000
WORKERS = 6
FFFD = "�"
MIN_CHARS = 50          # a page with fewer visible characters has no text layer (scan)
MAX_UNKNOWN = 0.30      # a page where more than 30 % of the glyphs could not be decoded is not read

# ---------------------------------------------------------------------------------------------------------------
# Text normalisation and verbatim checks (pure functions, tested in tests/test_extract.py)
# ---------------------------------------------------------------------------------------------------------------

_PUNCT = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "‐": "-", "‑": "-", "‒": "-",
                        "–": "-", "—": "-", "−": "-", " ": " ", " ": " ", " ": " ",
                        "«": '"', "»": '"', "“": '"', "”": '"'})


def norm_text(s):
    """NFC, one kind of apostrophe / dash / quote, whitespace collapsed. Nothing else is loosened."""
    s = unicodedata.normalize("NFC", str(s or "")).translate(_PUNCT)
    return re.sub(r"\s+", " ", s).strip()


_JOINER = re.compile(rf"[\s\-{FFFD}•·]*[\-{FFFD}•·][\s\-{FFFD}•·]*")


def canon(s):
    """Text compared by the verbatim check: norm_text, then every run of dashes / bullets / glyphs the decoder could
    not read (U+FFFD), with the spaces around it, becomes one marker. So 'sous�bassin' on the page matches
    'sous-bassin' or 'sous�bassin' in an excerpt, 'ARTICLE 4 � Mesures' matches 'ARTICLE 4 – Mesures'. Letters,
    digits, words and their order stay strict. Linear time (no backtracking)."""
    return _JOINER.sub("\x00", norm_text(s))


def excerpt_pieces(excerpt):
    """The verbatim pieces of an excerpt: one passage, or table cells joined by ' … ' (or '¦')."""
    return [p.strip() for p in re.split(r"\s*(?:…|¦|\.\.\.)\s*", norm_text(excerpt)) if p.strip()]


def excerpt_in_page(excerpt, page_text):
    """Every piece of the excerpt is verbatim on the page (see canon), and one piece at least is 10 characters long
    (so an excerpt cannot be stitched from single words)."""
    pieces = [canon(p) for p in excerpt_pieces(excerpt)]
    if not pieces or max(len(p.replace("\x00", "").strip()) for p in pieces) < 10:
        return False
    page = canon(page_text)
    return all(p in page for p in pieces)


def pct_in(text, n):
    """The percentage n is written in `text` ('30 %', '30%', '-30 %')."""
    return re.search(rf"(?<![\d,.]){int(n)}\s?%", norm_text(text)) is not None


def hour_in(text, hhmm):
    """The time HH:MM is written in `text` ('11h', '11 h', '11h00', '8H00', '11:00', '20 heures')."""
    h, m = hhmm.split(":")
    h, m = int(h), int(m)
    t = norm_text(text)
    hours = [str(h), f"{h:02d}"] if h != 0 else ["0", "00", "24", "minuit"]
    for hs in hours:
        if hs == "minuit":
            if m == 0 and re.search(r"(?i)\bminuit\b", t):
                return True
            continue
        if m == 0:
            pat = rf"(?<![\d,.]){hs}\s?(?:[hH](?:\s?00)?(?![a-zA-Z0-9])|heures?\b|:00\b)"
        else:
            pat = rf"(?<![\d,.]){hs}\s?(?:[hH]|:|heures?)\s?{m:02d}\b"
        if re.search(pat, t):
            return True
    return False


MONTHS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre",
          "decembre"]


def _ascii(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def date_in(text, d):
    """A calendar date is written in `text`: its day and year, with the month by name or number."""
    t = _ascii(norm_text(text))
    day = rf"(?<!\d)0?{d.day}(?:er)?(?!\d)"
    if str(d.year) not in t:
        return False
    if re.search(rf"{day}\s+{MONTHS[d.month - 1]}", t):
        return True
    return re.search(rf"{day}\s?[/.-]\s?0?{d.month}(?!\d)", t) is not None


def article_in(article, page_text, headings):
    """The article / annex the row cites is named on the page or in the headings carried over from earlier pages."""
    a = norm_text(article)
    num = re.search(r"\d+(?:\.\d+)*", a)
    # "Article 4", "Annexe 3", "Paragraphe 3", or a bare sub-article number as the orders write it ("4.1.1")
    if not num or not re.match(r"(?i)^(article|art\.?|annexe|paragraphe|§|\d+\.\d+)", a):
        return False
    n = re.escape(num.group(0))
    kind = "annexe" if a.lower().startswith("annexe") else "paragraphe" if a.lower().startswith(("paragraphe", "§")) \
        else "article"
    for hay in [page_text] + list(headings):
        h = norm_text(hay).lower()
        if kind == "annexe" and re.search(rf"annexe\s*n?°?\s*{n}(?![\d.]\d)", h):
            return True
        if kind == "paragraphe" and re.search(rf"paragraphe\s*{n}(?![\d.]\d)", h):
            return True
        if kind == "article":
            if re.search(rf"art(?:icle|\.)?\s*{n}(?![\d.]\d)", h):
                return True
            # a numbered sub-article heading at the start of a line: "4.1.1 ‒ Usages irrigation agricole"
            for line in str(hay).splitlines():
                if re.match(rf"\s*{n}\.?\s*(?:[-‒–:{FFFD}]|\s[A-Za-zÀ-ÿ])", line):
                    return True
    return False


def parse_json_answer(text):
    """First JSON object of a model answer: strips <think> blocks and ``` fences, ignores text around the object."""
    if text is None:
        raise ValueError("empty answer")
    t = re.sub(r"(?s)<think>.*?</think>", "", text).strip()
    m = re.search(r"(?s)```(?:json)?\s*(\{.*?\})\s*```", t)
    if m:
        t = m.group(1)
    start = t.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    obj, _ = json.JSONDecoder().raw_decode(t[start:])
    if not isinstance(obj, dict):
        raise ValueError("answer is not a JSON object")
    return obj


# ---------------------------------------------------------------------------------------------------------------
# Chunks
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class Chunk:
    doc_type: str
    doc_id: str
    doc_numero: str
    pdf: str                 # path relative to the project root, e.g. data/vigieau/pdf/86/cadre_29791.pdf
    page: int
    text: str
    zones: list = field(default_factory=list)      # [{"code", "nom", "types"}]
    headings: list = field(default_factory=list)   # heading lines carried over from earlier pages
    hints: list = field(default_factory=list)      # reference points of this page -> zone codes (seuils_86.csv)
    layout: str = ""   # the page as shown to the model: table lines carry their cells' x ranges (see layout_text)
    columns: list = field(default_factory=list)    # table cells' text read down each cell range (see layout_text)
    annexes: list = field(default_factory=list)    # annex titles from the order's table of contents

    @property
    def verify_text(self):
        """What an excerpt piece must be verbatim in: the page text, or the text of one table column read top down
        (a multi-line cell). Columns are kept apart by a separator that no piece can span."""
        return "\n\x01\n".join([self.text] + self.columns)

    @property
    def key(self):
        return f"{self.doc_id}_p{self.page}"

    @property
    def zone_codes(self):
        return {z["code"] for z in self.zones}


HEADING_RES = [re.compile(p) for p in [
    r"^(ARTICLE|Article)\s+\d+",
    rf"^\d{{1,2}}(?:\.\d{{1,2}}){{0,3}}\.?\s*[-‒–:{FFFD}]\s*[A-Za-zÀ-ÿ]",
    r"(?i)^annexe\s*\d+",
    r"^Paragraphe\s+\d+",
    r"(?i)^sous.bassin\b",
    r"^\d+\.\s+[A-ZÀ-Ý][A-ZÀ-Ý' \-]{3,}",
    r"(?i)^(Site hydrom|Piézomètre|Mesures particulières|MESURES GÉNÉRALES|Indicateurs? de référence)",
]]


def heading_lines(text):
    """[(category, line)] of the heading-like lines of a page (category = index in HEADING_RES)."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if 3 < len(s) < 160:
            cat = next((i for i, r in enumerate(HEADING_RES) if r.match(s)), None)
            if cat is not None:
                out.append((cat, s))
    return out


def carry_headings(last, text):
    """Update {category: (order, line)} with the headings of a page: the latest heading of each kind is kept."""
    for cat, line in heading_lines(text):
        last[cat] = (max([o for o, _ in last.values()] + [0]) + 1, line)
    return last


# A page that names no measure at all is not sent to the model (saves tokens; listed in docs/rules_86.md).
RULE_WORDS = re.compile(r"(?i)interdi|réduction|VHR|suspension|arrêt total|sensibilis|limitation|dérogation|restriction")


def page_status(text):
    vis = re.sub(r"\s", "", text)
    if len(vis) < MIN_CHARS:
        return "no text layer (scan or blank)"
    if vis.count(FFFD) / len(vis) > MAX_UNKNOWN:
        return f"{vis.count(FFFD) / len(vis):.0%} of glyphs not decodable"
    if not RULE_WORDS.search(text):
        return "no restriction word on the page (not sent to the model)"
    return None


def readable_orders(dept):
    """Orders with a text layer (scan_count_<dept>.csv kind text/mixed), byte-identical duplicates removed."""
    sc = pd.read_csv(DATA / "vigieau" / f"scan_count_{dept}.csv")
    sc = sc[sc["kind"] != "scan"].sort_values(["type", "id"], ascending=[False, True])  # cadres first
    seen, out, dupes = {}, [], []
    for _, r in sc.iterrows():
        path = DATA / "vigieau" / "pdf" / dept / r["file"]
        if not path.exists():
            continue
        h = hashlib.md5(path.read_bytes()).hexdigest()
        if h in seen:
            dupes.append((r["file"], seen[h]))
            continue
        seen[h] = r["file"]
        out.append({"doc_type": "arrete_cadre" if r["type"] == "cadre" else "arrete_restriction",
                    "doc_id": str(r["id"]), "doc_numero": r["numero"], "path": path,
                    "date_debut": r["date_debut"], "date_fin": r["date_fin"]})
    return out, dupes


def order_zones(dept, doc):
    z = pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv")
    col = "arrete_cadre_id" if doc["doc_type"] == "arrete_cadre" else "arrete_id"
    z = z[z[col].astype(str) == doc["doc_id"]]
    out = []
    for code, g in z.groupby("zone_code"):
        out.append({"code": code, "nom": " ".join(str(g["zone_nom"].iloc[0]).split()),
                    "types": sorted(set(g["zone_type"]))})
    return out


def station_hints(dept, doc_id):
    p = DATA / "regles" / f"seuils_{dept}.csv"
    if not p.exists():
        return {}
    s = pd.read_csv(p)
    s = s[(s["cadre_id"].astype(str) == doc_id) & s["zone_code"].notna()]
    out = collections.defaultdict(lambda: collections.defaultdict(set))
    for _, r in s.iterrows():
        out[int(r["page"])][r["station_name_in_text"]].add(r["zone_code"])
    return {p: [f"{st} -> {', '.join(sorted(c))}" for st, c in d.items()] for p, d in out.items()}


LAYOUT_RE = re.compile(r"@\d+-\d+ ?")


def vertical_rules(page):
    """Vertical table rules drawn on a pymupdf page: [(x, y0, y1)]."""
    out = []
    for g in page.get_drawings():
        for it in g["items"]:
            if it[0] == "l" and abs(it[1].x - it[2].x) < 1:
                out.append((it[1].x, min(it[1].y, it[2].y), max(it[1].y, it[2].y)))
            elif it[0] == "re" and it[1].width < 2 and it[1].height > 4:
                out.append((it[1].x0, it[1].y0, it[1].y1))
    return out


def layout_text(rows, rules=()):
    """(layout, columns): see layout_lines; `columns` = for each cell range, its cells' texts top down, joined."""
    lines, cols = layout_lines(rows, rules)
    return lines, [" ".join(v) for v in cols.values() if len(v) > 1]


def layout_lines(rows, rules=()):
    """Page text for the model. On a page with tables (a line with several cells), every cell is prefixed with
    '@x0-x1 ': the left and right table rules around it (the borders of its cell; its text extent where no rule is
    drawn), and cells are separated by ' ¦ '. A merged cell spanning several level columns then shows a range that
    covers their headers. Removing the markers (clean_excerpt) gives back the plain page text."""
    cols = collections.defaultdict(list)
    if not any(len(r["cells"]) > 1 for r in rows):
        return "\n".join(r["text"] for r in rows), cols
    lines = []
    for r in rows:
        y = r["y"] - 3  # baseline -> inside the text line
        cover = [x for x, y0, y1 in rules if y0 - 0.5 <= y <= y1 + 0.5]
        cells = []
        for a, b, t in r["cells"]:
            left = max((x for x in cover if x <= a + 1), default=a)
            right = min((x for x in cover if x >= b - 1), default=b)
            cells.append(f"@{int(left)}-{int(right)} {t}")
            cols[(int(left), int(right))].append(t)
        lines.append(" ¦ ".join(cells))
    return "\n".join(lines), cols


SEP = " … "


def clean_excerpt(e):
    """An excerpt copied from the layout text, without the '@x0-x1' markers this module added; the '¦' between
    table cells becomes ' … ' (the excerpt is then a list of verbatim pieces). Content unchanged."""
    e = re.sub(r"\s+", " ", LAYOUT_RE.sub("", str(e or ""))).strip()
    return re.sub(r"\s*¦\s*", SEP, e).strip(" …")


def build_chunks(dept):
    from src.regles.seuils import PdfText
    orders, dupes = readable_orders(dept)
    chunks, skipped = [], []
    for doc in orders:
        pdf = PdfText(doc["path"])
        zones = order_zones(dept, doc)
        hints = station_hints(dept, doc["doc_id"])
        last = {}
        texts = {p: pdf.text(p) for p in range(1, len(pdf) + 1)}
        annexes = [line.strip() for t in texts.values() for line in t.splitlines()
                   if re.match(r"(?i)^\s*annexe\s*\d+\s*:\s*\S", line)]
        for p in range(1, len(pdf) + 1):
            text = texts[p]
            why = page_status(text)
            layout, columns = layout_text(pdf.rows(p), vertical_rules(pdf.doc[p - 1])) if not why else ("", [])
            if why:
                skipped.append({"doc_id": doc["doc_id"], "pdf": doc["path"].name, "page": p, "reason": why})
            else:
                chunks.append(Chunk(doc["doc_type"], doc["doc_id"], doc["doc_numero"],
                                    str(doc["path"].relative_to(ROOT)), p, text, zones,
                                    [h for _, h in sorted(last.values())], hints.get(p, []),
                                    layout, columns, annexes))
                carry_headings(last, text)
    return orders, dupes, chunks, skipped


# ---------------------------------------------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------------------------------------------

SYSTEM = f"""You extract water-restriction rules from ONE page of a French drought order (arrêté) of the Vienne
département (86), 2022. Answer with JSON only: {{"rows": [ ... ]}}. If the page states no restriction rule (visas,
definitions, lists of communes, thresholds without measures, procedures, controls, governance), answer {{"rows": []}}.

One row = ONE water use + ONE measure, at the alert level(s) where that same measure applies, for given zones. When
the measure differs between levels (e.g. "Interdit entre 11h et 18h" in Alerte, "Interdiction" in Alerte renforcée
and Crise), write one row per measure. Each row is a FLAT
JSON object with these fields (the order and page are added by code):
- article: the article / annex as written ("Article 4.1.1", "Annexe 3", "Paragraphe 3"); when its heading is on an
  earlier page use HEADINGS BEFORE THIS PAGE.
- source_excerpt: 10 to 600 characters copied VERBATIM from PAGE TEXT, character for character (keep the �
  characters, the accents, the punctuation). Prose: one contiguous passage. Tables: the cells that back the row
  (row header with the use, the level column header if needed, the measure cells), each copied whole and joined with
  " ¦ "; drop the @x0-x1 markers. It must contain the use (or the heading it falls under), the measure, and every
  percentage, hour and day rule you put in the row. Never add, reword or reorder words inside a passage or cell.
  A cell whose text runs over several lines (same @range) may be copied whole; if a line mixes two cells, copy its
  pieces separately, joined with " ¦ ".
TABLES: on a page with tables, each cell starts with "@x0-x1": the left and right borders of its table cell (in
points). A cell belongs to the column(s) whose header range (e.g. Vigilance / Alerte / Alerte renforcée / Crise) lies
inside its x0-x1: a merged cell whose range covers several level headers applies to EACH of those levels. A cell's
text continues on the next lines with the same range. Read the levels from the ranges, not from the line order.
Example, headers "@220-310 Alerte ¦ @310-413 Alerte renforcée ¦ @413-501 Crise" and the line "@33-147 Arrosage des
espaces verts ¦ @220-413 Interdiction sauf plantations ¦ @413-501 Interdiction": two rows, [alerte,
alerte_renforcee] "Interdiction sauf plantations" and [crise] "Interdiction".
- zone_codes / applies_to_all_zones: true and [] when the passage applies to every zone of the order (a general
  article, the table of uses "par zone d'alerte"); otherwise false and the codes from ZONES that the passage names
  (sub-basin name, or reference point listed in REFERENCE POINTS). Use only codes from ZONES. A passage about a zone
  not in ZONES (another département) gives no row. Never guess a zone.
- zone_text: the zone / sub-basin / reference point as written, or null.
- resource_types: ["SUP"] when the passage is about withdrawals in rivers / surface water ("prélèvements en rivière",
  "cours d'eau", "eaux superficielles", "nappe alluviale", a site hydrométrique / débit indicator); ["SOU"] when it is
  about groundwater ("eaux souterraines", "prélèvements en nappe(s)", a piézomètre indicator); [] when the passage
  does not distinguish them (both).
- levels: subset of {[l.value for l in Level]}. "Alerte Renforcée" = alerte_renforcee, DCR / DCR1 / DCR2 / PCR /
  "Crise" = crise, seuils DSV/DSVP/PSV = vigilance, DSA/DSAP/PSA = alerte, DSAR/DSARP/PSAR = alerte_renforcee.
  Spring (printemps) and summer (été / étiage) measures are separate rows (say which in period_text).
- water_use: one of {[w.value for w in WaterUse]}.
  Irrigation withdrawals / volumes hebdomadaires (VHR) of irrigants = irrigation_agricole; in an annex whose title
  (ANNEX TITLES or the page) is about "usage irrigation agricole" / "usages agricoles", the measures on
  "prélèvements" are irrigation_agricole. Pelouses, massifs,
  jardins potagers, espaces verts = arrosage_jardins_espaces_verts. Terrains de sport and golfs =
  golfs_terrains_sport. Piscines = remplissage_piscines. ICPE / industrial = industrie. A measure on every
  withdrawal of the zone (all uses) = tous_prelevements.
- use_text: the use as written.
- user_types: subset of {[u.value for u in UserType]} from the P/E/C/A legend (P=particulier, E=entreprise,
  C=collectivite, A=exploitation_agricole); [] = every user or not stated.
- measure: one of {[m.value for m in Measure]}: interdit (forbidden, possibly with exceptions), restreint (allowed
  with limits: volume cut, time slots, days), autorise (explicitly allowed), sensibilisation (information only).
- measure_text: the measure as written, short (max ~200 characters).
- volume_reduction_pct: integer, ONLY when the text writes a reduction percentage ("réduit de 30 %", "VHR -30 %",
  "50 % de réduction"). A cap such as "7 % max. du volume autorisé" is not a reduction: null, keep it in measure_text.
- time_slots_allowed / time_slots_forbidden: [{{"start": "HH:MM", "end": "HH:MM"}}] only when hours are written
  ("Interdit entre 11h et 18h" -> forbidden 11:00-18:00).
- days_rule: days rule copied verbatim ("3 jours/7", "mercredi, vendredi, dimanche"), else null.
- period_text: the season as written ("Gestion d'été du 3ème dimanche de juin au 31 octobre"), else null.
- start_date / end_date: "YYYY-MM-DD" only for a calendar date written WITH its year on the page, else null.
- exceptions: exceptions / derogations as written, short, else null.
Only what PAGE TEXT states: no rule from general knowledge, no rule from HEADINGS or REFERENCE POINTS alone.
"""


def user_message(c):
    page = c.layout or c.text
    zones = "\n".join(f"- {z['code']}: {z['nom']} ({'/'.join(z['types'])})" for z in c.zones) or "- (none)"
    heads = "\n".join(f"- {h}" for h in c.headings) or "- (none)"
    hints = "\n".join(f"- {h}" for h in c.hints) or "- (none)"
    annexes = "\n".join(f"- {a}" for a in c.annexes) or "- (not listed)"
    return (f"ORDER: {c.doc_type} {c.doc_id} ({c.doc_numero})\n"
            f"ZONES of this order in Vienne (code: name (SUP=surface water, SOU=groundwater)):\n{zones}\n"
            f"ANNEX TITLES of this order (table of contents):\n{annexes}\n"
            f"REFERENCE POINTS on this page -> zones (from a separate threshold parser):\n{hints}\n"
            f"HEADINGS BEFORE THIS PAGE (context only, never an excerpt):\n{heads}\n"
            f"PAGE: {c.page}\nPAGE TEXT:\n<<<\n{page}\n>>>")


def retry_message(failures):
    lines = ["Some rows failed the checks. Return {\"rows\": [...]} with ONLY these rows corrected, flat as before (same rules: "
             "excerpt verbatim from PAGE TEXT, numbers present in the excerpt, codes from ZONES). Drop a row the page "
             "does not support. A piece of the excerpt must be exactly one line or one cell of PAGE TEXT (or the "
             "consecutive lines of one cell): split it into smaller pieces joined with ' ¦ ' rather than merging "
             "lines. Failures:"]
    for i, (row, errs) in enumerate(failures, 1):
        lines.append(f"{i}. row: {json.dumps(row, ensure_ascii=False)[:1500]}\n   errors: {'; '.join(errs)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------------------------------------------

RESOURCE_WORDS = {  # on the ASCII-folded page text
    "SUP": r"riviere|cours d.eau|superficiel|alluvial|hydrometri|debit",
    "SOU": r"souterrain|nappe|piezom",
}


SOURCE_FIELDS = ("article", "source_excerpt")
LIST_FIELDS = ("zone_codes", "resource_types", "user_types", "time_slots_allowed", "time_slots_forbidden")


def assemble(raw, c):
    """A full RuleRow dict from a model row. The model writes flat rows (article and source_excerpt at the top
    level); code adds the order and page of the chunk it read. A row that already has a `source` object is kept as
    is, so its order / page are checked against the chunk."""
    raw = dict(raw)
    raw["rule_id"] = raw.get("rule_id") or "pending"
    for k in LIST_FIELDS:  # the model writes null for "none"; the schema's empty value is []
        if k in raw and raw[k] is None:
            raw[k] = []
    if not isinstance(raw.get("source"), dict):
        raw["source"] = {"doc_type": c.doc_type, "doc_id": c.doc_id, "doc_numero": c.doc_numero, "pdf": c.pdf,
                         "page": c.page, **{k: raw.pop(k) for k in SOURCE_FIELDS if k in raw}}
    else:
        raw["source"] = dict(raw["source"])
    if isinstance(raw["source"].get("source_excerpt"), str):
        raw["source"]["source_excerpt"] = clean_excerpt(raw["source"]["source_excerpt"])
    return raw


def validate_row(raw, c):
    """(RuleRow, []) when the row passes the schema and every check against the page of chunk `c`; else (None, errors)."""
    if not isinstance(raw, dict):
        return None, ["row is not a JSON object"]
    raw = assemble(raw, c)
    try:
        row = RuleRow.model_validate(raw)
    except ValidationError as e:
        return None, [f"schema: {'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()]
    errs = []
    s = row.source
    for name, want in [("doc_type", c.doc_type), ("doc_id", c.doc_id), ("doc_numero", c.doc_numero), ("pdf", c.pdf),
                       ("page", c.page)]:
        if getattr(s, name) != want:
            errs.append(f"source.{name} is {getattr(s, name)!r}, expected {want!r}")
    if not excerpt_in_page(s.source_excerpt, c.verify_text):
        errs.append("source_excerpt is not verbatim on the page")
    ex = s.source_excerpt
    if not article_in(s.article, c.text, c.headings):
        cands = [h for h in c.headings + [h for cat, h in heading_lines(c.text) if cat <= 3]
                 if re.match(r"(?i)^(article|annexe|paragraphe|\d+\.\d+)", h)]
        errs.append(f"article {s.article!r} is not named on the page nor in the headings before it"
                    + (f" (cite one of: {'; '.join(repr(h[:60]) for h in cands[-4:])})" if cands else ""))
    bad = [z for z in row.zone_codes if z not in c.zone_codes]
    if bad:
        errs.append(f"zone codes not in this order's zones: {bad}")
    if row.applies_to_all_zones and row.zone_codes:
        errs.append("applies_to_all_zones=true requires zone_codes=[]")
    if not row.applies_to_all_zones and not row.zone_codes:
        errs.append("zone_codes is empty but applies_to_all_zones=false")
    context = _ascii(norm_text(c.text + " " + " ".join(c.headings)))
    for rt in row.resource_types:
        if not re.search(RESOURCE_WORDS[rt], context):
            errs.append(f"resource_types {rt} but neither the page nor the headings before it speak of "
                        f"{'surface water' if rt == 'SUP' else 'groundwater'}")
    if row.volume_reduction_pct is not None and not pct_in(ex, row.volume_reduction_pct):
        errs.append(f"volume_reduction_pct {row.volume_reduction_pct} % is not written in the excerpt")
    for kind, slots in [("allowed", row.time_slots_allowed), ("forbidden", row.time_slots_forbidden)]:
        for t in slots:
            for hhmm in (t.start, t.end):
                if not hour_in(ex, hhmm):
                    errs.append(f"time {hhmm} ({kind} slot) is not written in the excerpt")
    if row.days_rule and not all(canon(p) in canon(ex) for p in excerpt_pieces(row.days_rule) or ["\x01"]):
        errs.append(f"days_rule {row.days_rule!r} is not written in the excerpt")
    for name in ("start_date", "end_date"):
        d = getattr(row, name)
        if d is not None and not date_in(ex, d):
            errs.append(f"{name} {d} is not written (day, month, year) in the excerpt")
    return (None, errs) if errs else (row, [])


def validate_answer(text, c):
    """Validate one model answer for chunk `c`: (valid rows, [(raw row, errors)], parse error or None)."""
    try:
        obj = parse_json_answer(text)
    except (ValueError, json.JSONDecodeError) as e:
        return [], [], f"unparsable answer: {e}"
    rows = obj.get("rows")
    if not isinstance(rows, list):
        return [], [], "answer has no 'rows' list"
    ok, bad = [], []
    for r in rows:
        row, errs = validate_row(r, c)
        if row:
            ok.append(row)
        else:
            bad.append((r, errs))
    return ok, bad, None


# ---------------------------------------------------------------------------------------------------------------
# Model calls (cached per chunk)
# ---------------------------------------------------------------------------------------------------------------

# JSON mode (response_format json_object) is accepted by the endpoint. In the first trial run (thinking still on) it
# gave empty or broken answers that used the whole max_tokens; plain "JSON only" prompting is used since, and JSON
# mode was not re-tested with thinking off. Set USE_JSON_MODE = True to try it again.
USE_JSON_MODE = False
_json_mode = {"ok": USE_JSON_MODE}
_lock = threading.Lock()


def _call(messages):
    from openai import BadRequestError
    from src import llm
    # The model reasons before answering by default: on an order page it spent the whole max_tokens thinking and
    # returned no content (trial run). Thinking is switched off through the chat template.
    kw = {"temperature": 0, "max_tokens": MAX_TOKENS, "extra_body": {"chat_template_kwargs": {"thinking": False}}}
    if _json_mode["ok"]:
        try:
            return llm.chat(MODEL_NAME, messages, response_format={"type": "json_object"}, **kw)
        except BadRequestError as e:
            if "response_format" not in str(e) and "json" not in str(e).lower():
                raise
            with _lock:
                _json_mode["ok"] = False
    return llm.chat(MODEL_NAME, messages, **kw)


def cache_path(dept, c):
    return RULES / f"cache_{dept}" / f"{c.key}.json"


def cache_key(c):
    h = hashlib.sha256((PROMPT_VERSION + SYSTEM + user_message(c)).encode()).hexdigest()
    return h[:16]


def run_chunk(dept, c, offline=False):
    """Model answers for chunk `c` (first answer, and the retry answer if some rows failed). Cached."""
    p = cache_path(dept, c)
    key = cache_key(c)
    if p.exists():
        cached = json.loads(p.read_text())
        if cached.get("key") == key:
            return cached
    if offline:
        return None
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_message(c)}]
    r1 = _call(messages)
    calls = [{k: r1[k] for k in ("model", "prompt_tokens", "completion_tokens", "latency_s", "cost_usd")}]
    answers = [r1["text"]]
    ok, bad, perr = validate_answer(r1["text"], c)
    if perr or bad:
        msg = (f"Your answer is not valid JSON ({perr}). Write it again as valid JSON only, {{\"rows\": [...]}}, "
               f"flat rows, every string escaped and every brace and bracket closed."
               if perr else retry_message(bad))
        # the failing rows are quoted in `msg`: the first answer is not sent again (fewer tokens)
        r2 = _call([messages[0], {"role": "user", "content": messages[1]["content"] + "\n\n" + msg}])
        calls.append({k: r2[k] for k in ("model", "prompt_tokens", "completion_tokens", "latency_s", "cost_usd")})
        answers.append(r2["text"])
    out = {"key": key, "doc_id": c.doc_id, "page": c.page, "answers": answers, "calls": calls}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    tmp.replace(p)
    return out


def _raw_key(r):
    """Loose identity of a model row (raw dict or RuleRow): use as written, levels, measure."""
    if isinstance(r, RuleRow):
        return norm_text(r.use_text).lower(), tuple(sorted(l.value for l in r.levels)), r.measure.value
    if not isinstance(r, dict):
        return None
    lv = r.get("levels") if isinstance(r.get("levels"), list) else []
    return norm_text(r.get("use_text")).lower(), tuple(sorted(map(str, lv))), str(r.get("measure"))


def semantic_key(row):
    """Identity of a kept row within one page (excerpt and ids aside)."""
    return (_raw_key(row), row.water_use.value, norm_text(row.measure_text).lower(), tuple(sorted(row.zone_codes)),
            row.applies_to_all_zones, tuple(sorted(row.resource_types)), row.period_text)


def rows_from_cache(c, cached):
    """Replay validation on the cached answers: (valid rows, rejected records). The first answer's valid rows are
    kept; when some rows failed, the retry answer's valid rows are added (unless the same rule is already kept), and
    rows still failing, or dropped by the model on retry, are rejected with their reasons."""
    ok, bad, perr = validate_answer(cached["answers"][0], c)
    rejected = []
    if perr or bad:
        if len(cached["answers"]) < 2:
            rejected += [{"reason": perr, "row": None}] if perr else [{"reason": "; ".join(e), "row": r} for r, e in bad]
        else:
            ok2, bad2, perr2 = validate_answer(cached["answers"][1], c)
            have = {semantic_key(r) for r in ok}
            ok = ok + [r for r in ok2 if semantic_key(r) not in have]
            if perr2:
                rejected.append({"reason": f"first answer: {perr}; retry: {perr2}", "row": None}) if perr else None
                rejected += [{"reason": f"{'; '.join(e)} (retry unparsable: {perr2})", "row": r} for r, e in bad]
            else:
                rejected += [{"reason": "; ".join(e) + " (after retry)", "row": r} for r, e in bad2]
                answered = {_raw_key(r) for r in ok2} | {_raw_key(r) for r, _ in bad2}
                rejected += [{"reason": "; ".join(e) + " (dropped by the model on retry)", "row": r}
                             for r, e in bad if _raw_key(r) not in answered]
    for r in rejected:
        r.update({"doc_id": c.doc_id, "pdf": c.pdf, "page": c.page})
    return ok, rejected


def row_key(row):
    d = row.model_dump(mode="json")
    d.pop("rule_id")
    return json.dumps(d, sort_keys=True, ensure_ascii=False)


# ---------------------------------------------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------------------------------------------

def run(dept="86", pages=None, offline=False, workers=WORKERS, write=True):
    orders, dupes, chunks, skipped = build_chunks(dept)
    if pages:
        want = {(d, int(p)) for d, p in (x.split(":") for x in pages.split(","))}
        chunks = [c for c in chunks if (c.doc_id, c.page) in want]
    print(f"{len(chunks)} chunks to read ({len(skipped)} pages skipped, {len(dupes)} duplicate PDFs)")
    results = {}
    todo = [c for c in chunks if run_chunk(dept, c, offline=True) is None]
    print(f"{len(chunks) - len(todo)} cached, {len(todo)} to call" + (" (offline: not called)" if offline else ""))
    if todo and not offline:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(run_chunk, dept, c): c for c in todo}
            for i, f in enumerate(as_completed(futs), 1):
                c = futs[f]
                try:
                    out = f.result()
                    ntok = sum((k["prompt_tokens"] or 0) + (k["completion_tokens"] or 0) for k in out["calls"])
                    print(f"  [{i}/{len(todo)}] {c.key}: {len(out['calls'])} call(s), {ntok} tokens", flush=True)
                except Exception as e:  # BudgetExceeded included: stop everything
                    print(f"  [{i}/{len(todo)}] {c.key}: FAILED {type(e).__name__}: {e}", flush=True)
                    for g in futs:
                        g.cancel()
                    if type(e).__name__ == "BudgetExceeded":
                        raise
    rows, rejected, missing = [], [], []
    seen = set()
    usage = collections.Counter()
    for c in chunks:
        cached = run_chunk(dept, c, offline=True)
        if cached is None:
            missing.append(c.key)
            continue
        for k in cached["calls"]:
            usage["calls"] += 1
            usage["prompt_tokens"] += k["prompt_tokens"] or 0
            usage["completion_tokens"] += k["completion_tokens"] or 0
        ok, rej = rows_from_cache(c, cached)
        rejected += rej
        n = 0
        for row in ok:
            k = row_key(row)
            if k in seen:
                continue
            seen.add(k)
            n += 1
            row.rule_id = f"{c.doc_id}-p{c.page}-{n}"
            rows.append(row)
    table = RulesTable(rows=rows)
    if write:
        RULES.mkdir(parents=True, exist_ok=True)
        (RULES / f"rules_{dept}.json").write_text(table.model_dump_json(indent=1))
        (RULES / f"rejected_{dept}.json").write_text(json.dumps(rejected, ensure_ascii=False, indent=1, default=str))
        info = {"orders": orders, "dupes": dupes, "chunks": chunks, "skipped": skipped, "missing": missing,
                "usage": usage, "pages": pages}
        if not pages:
            write_doc(dept, table, rejected, info)
    print(f"{len(rows)} rows, {len(rejected)} rejected, {len(missing)} chunks without answer; "
          f"tokens: {usage['prompt_tokens']} in + {usage['completion_tokens']} out in {usage['calls']} calls")
    return table, rejected, missing


# ---------------------------------------------------------------------------------------------------------------
# Report (docs/rules_<dept>.md)
# ---------------------------------------------------------------------------------------------------------------

def usage_log_totals():
    p = DATA / "llm_usage.jsonl"
    tot = collections.Counter()
    if p.exists():
        for line in p.read_text().splitlines():
            r = json.loads(line)
            if r["name"] == MODEL_NAME:
                tot["calls"] += 1
                tot["prompt_tokens"] += r.get("prompt_tokens") or 0
                tot["completion_tokens"] += r.get("completion_tokens") or 0
                tot["cost_usd"] += r.get("cost_usd") or 0
                tot["cost_unknown"] += r.get("cost_usd") is None
    return tot


def vigieau_comparison(dept, rows, day="2022-08-15"):
    """VigiEau's own structured restrictions on `day` (irrigation theme) next to our irrigation rows at that level."""
    p = DATA / "vigieau" / "zones_2022" / f"zones_{dept}_{day}.geojson"
    if not p.exists():
        return None
    g = json.loads(p.read_text())
    zones = pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv")
    cadre_of = dict(zip(zones["zone_code"], zones["arrete_cadre_id"].astype(str)))
    out = []
    for f in g["features"]:
        pr = f["properties"]
        if pr.get("type") != "SUP":
            continue
        lvl = pr.get("niveauGravite")
        vig = sorted({" ".join((r.get("description") or "").split())[:80] for r in (pr.get("restrictions") or [])
                      if r.get("thematique") == "Irriguer"})
        ours = sorted({f"{r.measure.value}" + (f" -{r.volume_reduction_pct} %" if r.volume_reduction_pct else "")
                       + (f" ({r.period_text[:30]})" if r.period_text else "")
                       for r in rows if r.water_use.value in ("irrigation_agricole", "tous_prelevements")
                       and lvl in [x.value for x in r.levels] and "printemps" not in (r.period_text or "").lower()
                       and (pr["code"] in r.zone_codes or (r.applies_to_all_zones
                                                           and r.source.doc_id == cadre_of.get(pr["code"])))})
        out.append((pr["code"], pr["nom"], lvl, vig, ours))
    return sorted(out)


NOTES = """## Method

- Stage (a) of the assistant: `python -m src.assistant.extract 86`. The extraction model (`NEBIUS_MODEL_EXTRACTION`,
  through `src.llm.chat("nebius_extraction", ...)`, temperature 0, JSON mode) reads each readable page ONCE and writes
  rows of the rules table (`src/assistant/schema.py`). At question time the model never reads a PDF.
- Text: `src.regles.seuils.PdfText` (decodes the framework orders whose fonts have no ToUnicode map; glyphs it cannot
  decode become U+FFFD). One chunk = one page, plus context: the order's Vienne zones (code, name, SUP/SOU), the
  reference points of that page already mapped to zones by `src.regles.seuils` (data/regles/seuils_86.csv), and the
  last headings of the earlier pages (so a table continued from the previous page keeps its article and sub-basin).
- Checks on every row (code, no model): pydantic `RuleRow`; `source.doc_type/doc_id/doc_numero/pdf/page` equal the
  chunk; `source_excerpt` is verbatim on the page (whitespace collapsed, one kind of apostrophe/dash/quote; a glyph
  the decoder could not read matches any one character; nothing else loosened); the cited article/annex is named on the
  page or in the headings before it; zone codes belong to the order; `volume_reduction_pct`, every time-slot hour,
  `days_rule` and any start/end date are written in the excerpt. A chunk with a failing row gets ONE retry with the
  error messages; rows still failing go to `data/rules/rejected_86.json` with the reason. No row is edited by hand.
- Zone convention: `applies_to_all_zones=true` and `zone_codes=[]` when the passage applies to every zone of the
  order (general articles, Annexe 3 "usages" table); stage (b) then takes the zones of the order from
  `data/vigieau/zone_levels_2022_86.csv` (column `arrete_cadre_id` = `source.doc_id`). Otherwise `zone_codes` lists
  the zones (never empty).
- Identical rows are kept once. `rule_id` = `<doc_id>-p<page>-<n>`. Model answers are cached per page in
  `data/rules/cache_86/` (keyed by prompt + page text): a re-run calls the model only for new or changed chunks;
  `--offline` rebuilds the outputs from the cache with no call.
- Hand check: `python -m src.assistant.check_rules 86 [--n 10] [--seed N]` prints random rows next to their excerpt
  and the page lines around it.

## Trial run (before the full run)

Four pages: cadre_29791 p24 (Annexe 2 table per reference point), cadre_29769 p7 (Article 4.1.1 irrigation table),
cadre_29769 p25 (Annexe 3 table of uses), cadre_29822 p20 (Cogest'Eau zone table). No page of a restriction order
could be used (see above). What the trial showed, and what changed:
- The model thinks before answering by default: it used the whole `max_tokens` and returned no content. Thinking is
  switched off (`chat_template_kwargs: {thinking: false}`); JSON mode (`response_format`) is not used.
- The plain text of a table interleaves its cells line by line, and the model put measures under the wrong level
  (e.g. 'Interdit entre 11h et 18h' given to Alerte renforcée and Crise for lawns). The page is now shown with each
  cell's table borders (`@x0-x1`, from the PDF's vertical rules), so a merged cell spanning several level columns is
  visible. After the change, the 16 rows kept for cadre_29769 p25 were compared with the rendered page image: all
  match the table (levels, measure, hours).
- A table excerpt cannot be one contiguous passage: it is a list of verbatim cells joined by ' … ', each checked on
  the page (or down its table column for a multi-line cell), one of them at least 10 characters long.
- Nested `source` objects produced invalid JSON: the model writes flat rows; code adds order and page. The model
  writes `null` for empty lists: code reads it as `[]` (no other normalisation).

## What does not fit the schema (read before using the table)

- Annexe 4 of the DDT 86 framework orders ('prélèvements dans le réseau AEP', uses supplied by the public drinking-
  water network, 4 'niveaux') gives rows that look like the Annexe 3 rows ('prélevant dans le milieu naturel'). The
  schema has no field for the supply (environment vs public network); `resource_types` (SUP/SOU) is empty on them.
  Tell them apart by `source.article` ('Annexe 4' vs 'Annexe 3').
- Spring ('Gestion de printemps', 1 April to the 3rd Sunday of June) and summer ('Gestion d'été', to 31 October)
  measures differ; the season is only in `period_text` (free text) and `start_date`/`end_date` stay empty (the orders
  give recurring seasons, not dated periods).
- DCR1 and DCR2 (two crisis thresholds) are both `crise`; `measure_text` tells them apart.
- Cogest'Eau (Charente Amont, 75_86_0002) caps the weekly volume ('7 % max. du volume autorisé'): not a reduction,
  so `volume_reduction_pct` is empty and the cap is only in `measure_text`.
- In Annexe 2 tables the model often labels the measures on 'prélèvements' rattached to an indicator as
  `tous_prelevements` rather than `irrigation_agricole`, although the annex is titled 'usage irrigation agricole'.
  For an irrigation question, select both uses.
- Drip irrigation ('goutte-à-goutte') rows are sometimes `micro_irrigation`, sometimes `irrigation_agricole`.
- Rows on the Vienne axis ('prélèvements en rivière Vienne ou axe Vienne') are marked `applies_to_all_zones`: they
  apply to withdrawals on the axis, wherever the zone.
- Reference points with no zone in data/regles/seuils_86.csv (Cuhon and Doué-la-Fontaine piezometers of the Dive du
  Nord order; Deux-Sèvres piezometers of the Clain order; Charente zones outside Vienne) give no row: the model was
  told never to guess a zone, and rows without a zone are rejected.
"""


def write_doc(dept, table, rejected, info):
    rows = table.rows
    L = [f"# Rules table, Vienne ({dept}), 2022", "",
         "Generated by `python -m src.assistant.extract 86` (do not edit by hand: re-run it).", "", NOTES]
    L += ["## Orders read", "", "| order | type | numero | pages read | pages skipped | rows |", "|---|---|---|---|---|---|"]
    by_doc = collections.Counter(r.source.doc_id for r in rows)
    read = collections.Counter(c.doc_id for c in info["chunks"])
    skipped = collections.defaultdict(list)
    for s in info["skipped"]:
        skipped[s["doc_id"]].append(s)
    for o in info["orders"]:
        sk = skipped[o["doc_id"]]
        sk_txt = ", ".join(f"p{s['page']} ({s['reason']})" for s in sk) if sk else "-"
        if len(sk) > 4:
            reasons = collections.Counter(re.sub(r"^\d+%", "most", s["reason"]) for s in sk)
            sk_txt = f"{len(sk)} pages: " + "; ".join(f"{n} × {r}" for r, n in reasons.items()) + \
                     " (pages " + ", ".join(str(s["page"]) for s in sk) + ")"
        L.append(f"| {o['path'].name} | {o['doc_type']} | {o['doc_numero']} | {read[o['doc_id']]} | {sk_txt} | "
                 f"{by_doc[o['doc_id']]} |")
    L.append("")
    for a, b in info["dupes"]:
        L.append(f"- `{a}` is byte-identical to `{b}`: not read again (its rows are those of `{b}`).")
    sc = pd.read_csv(DATA / "vigieau" / f"scan_count_{dept}.csv")
    scans = sc[sc["kind"] == "scan"]
    L += [f"- {len(scans)} restriction orders are scanned images with no text layer: not read (no OCR, decision "
          f"pending). Their measures are those of the framework orders' tables (the restriction orders only set the "
          f"level per zone), but the restriction orders' own wording is not in this table.",
          "- The text pages of the 2 'mixed' restriction orders (arrete_29849 p7-11, arrete_29845 p12-16) are drawn "
          "with Type3 fonts that neither pymupdf nor the Arial decoder can read (> 90 % undecodable glyphs). By their "
          "rendered image they are the same 'mesures de restriction des usages' annex as the framework orders' "
          "Annexe 3 (read here). Not read.", ""]
    L += ["## Rows per order and level", "", "| order | " + " | ".join(l.value for l in Level) + " | rows |",
          "|---|" + "---|" * (len(Level) + 1)]
    for o in info["orders"]:
        rs = [r for r in rows if r.source.doc_id == o["doc_id"]]
        if not rs:
            continue
        L.append(f"| {o['doc_id']} | " + " | ".join(str(sum(l in r.levels for r in rs)) for l in Level) +
                 f" | {len(rs)} |")
    L += ["", "(a row can cover several levels)", "", "## Rows per water use and measure", "",
          "| water use | " + " | ".join(m.value for m in Measure) + " | rows |", "|---|" + "---|" * (len(Measure) + 1)]
    for w in WaterUse:
        rs = [r for r in rows if r.water_use == w]
        if rs:
            L.append(f"| {w.value} | " + " | ".join(str(sum(r.measure == m for r in rs)) for m in Measure) +
                     f" | {len(rs)} |")
    # zone coverage
    zl = pd.read_csv(DATA / "vigieau" / f"zone_levels_2022_{dept}.csv")
    all_zones = sorted(zl["zone_code"].unique())
    cadres_of = zl.groupby("zone_code")["arrete_cadre_id"].apply(lambda s: set(s.astype(str))).to_dict()

    def covered(use_filter, level):
        z = set()
        for r in rows:
            if use_filter(r) and level in r.levels:
                if r.applies_to_all_zones:
                    z |= {c for c in all_zones if r.source.doc_id in cadres_of[c]}
                else:
                    z |= set(r.zone_codes)
        return z
    L += ["", f"## Zones covered (out of {len(all_zones)})", "",
          "A zone is covered at a level when at least one row applies to it at that level (directly, or through an "
          "`applies_to_all_zones` row of its framework order).", "",
          "| rows | " + " | ".join(l.value for l in Level) + " |", "|---|" + "---|" * len(Level)]
    for name, f in [("irrigation_agricole", lambda r: r.water_use == WaterUse.irrigation_agricole),
                    ("irrigation_agricole or tous_prelevements",
                     lambda r: r.water_use in (WaterUse.irrigation_agricole, WaterUse.tous_prelevements)),
                    ("any use", lambda r: True)]:
        L.append(f"| {name} | " + " | ".join(f"{len(covered(f, l))}/{len(all_zones)}" for l in Level) + " |")
    missing_irr = {l.value: sorted(set(all_zones) - covered(lambda r: r.water_use == WaterUse.irrigation_agricole, l))
                   for l in Level}
    L += [""] + [f"- irrigation, {l}: not covered: {', '.join(z) if z else 'none'}" for l, z in missing_irr.items()]
    # rejects
    L += ["", f"## Rejected rows ({len(rejected)})", "",
          "Rows the model wrote that failed a check after the retry (data/rules/rejected_86.json). Main reasons:", ""]
    reasons = collections.Counter()
    for r in rejected:
        reason = re.sub(r" \(cite one of: .*?\)(?=;|$| \()", "", str(r["reason"]))
        for part in re.split(r"; (?=schema|source|article|zone|resource|volume|time|days|start_date|end_date|first|retry)",
                             reason):
            reasons[re.sub(r"'.*?'|\".*?\"|\[.*?\]|\d+(\.\d+)?", "…", part)[:110]] += 1
    for k, n in reasons.most_common(12):
        L.append(f"- {n} × {k}")
    if info["missing"]:
        L += ["", f"Chunks with no model answer (call failed): {', '.join(info['missing'])}"]
    # comparison
    comp = vigieau_comparison(dept, rows)
    if comp:
        def agrees(lvl, vig, ours):
            """crise: both forbid; other levels: a reduction percentage in common."""
            if lvl == "crise":
                return any("interdi" in v.lower() for v in vig) and any(o.startswith("interdit") for o in ours)
            pv = {int(x) for v in vig for x in re.findall(r"(\d+)\s?%", v)}
            po = {int(x) for o in ours for x in re.findall(r"-(\d+) %", o)}
            return bool(pv & po)
        with_vig = [x for x in comp if x[3] and any(x[3])]
        agree = sum(agrees(lvl, vig, ours) for _, _, lvl, vig, ours in with_vig)
        missing_ours = [code for code, _, _, vig, ours in with_vig if not ours]
        L += ["", "## Cross-check with VigiEau's structured restrictions on 2022-08-15", "",
              "VigiEau publishes its own structured restrictions per zone (data/vigieau/zones_2022/"
              "zones_86_2022-08-15.geojson, theme 'Irriguer'). Compared only, never used as a source row. Our side: "
              "rows for irrigation_agricole or tous_prelevements at the zone's level that day, spring rows left out. "
              f"Surface-water zones: {len(comp)}, {len(with_vig)} with a VigiEau irrigation text. They agree on "
              f"{agree} (crise: both forbid irrigation; alerte / alerte renforcée: a reduction % in common); we have "
              f"no row for {len(missing_ours)} ({', '.join(missing_ours) or 'none'}).", "",
              "| zone | level on 2022-08-15 | VigiEau (Irriguer) | our rows at that level (measure, reduction, period) |",
              "|---|---|---|---|"]
        for code, nom, lvl, vig, ours in comp:
            L.append(f"| {code} | {lvl} | {' / '.join(vig) or '-'} | {' / '.join(ours) or '-'} |")
    u, log = info["usage"], usage_log_totals()
    L += ["", "## Tokens and cost", "",
          f"- This table's cached answers: {u['calls']} calls, {u['prompt_tokens']:,} prompt + "
          f"{u['completion_tokens']:,} completion = {u['prompt_tokens'] + u['completion_tokens']:,} tokens.",
          f"- All `{MODEL_NAME}` calls in data/llm_usage.jsonl (trial runs included): {log['calls']} calls, "
          f"{log['prompt_tokens']:,} + {log['completion_tokens']:,} = "
          f"{log['prompt_tokens'] + log['completion_tokens']:,} tokens.",
          "- Cost: " + (f"{log['cost_usd']:.2f} USD" if log["calls"] and not log["cost_unknown"] else
                        "unknown (eval/prices.json has no Nebius price)."), ""]
    (DOCS / f"rules_{dept}.md").write_text("\n".join(L))
    print(f"wrote {DOCS / f'rules_{dept}.md'}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dept", nargs="?", default="86")
    ap.add_argument("--pages", help="only these chunks: doc_id:page,doc_id:page")
    ap.add_argument("--offline", action="store_true", help="no model call: use the cache only")
    ap.add_argument("--workers", type=int, default=WORKERS)
    a = ap.parse_args(argv)
    run(a.dept, a.pages, a.offline, a.workers)


if __name__ == "__main__":
    sys.exit(main())
