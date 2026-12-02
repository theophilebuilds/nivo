"""Scanned restriction orders (arrêtés de restriction) read by the Nebius vision model, checked by code.

85 of the 86 Vienne restriction orders of 2022 are scanned images (data/vigieau/scan_count_86.csv): no text layer, so
no script can read them. Each page is rendered to PNG (pymupdf), sent ONCE to the vision-language model
(`src.llm.chat("nebius_vision", ...)`, cached per page image hash), and the model's JSON is checked by code:

- rule rows in the RulesTable schema (doc_type "arrete_restriction", extraction_method "vision");
- the zone -> level table the order itself states, compared with VigiEau's CSV (agreements and DISAGREEMENTS);
- what changed from one order to the next, for each zone, resource and use (code only).

Zone codes never come from the model: it writes the sub-basin name as printed, and code maps it to the order's zones
(data/vigieau/zone_levels_2022_86.csv) by normalised name. Hours, percentages, dates and level labels must be written
in the model's own transcription of the passage, else the row is rejected with the reason.

    python -m src.assistant.orders_vision 86 --list        # orders / pages in scope, no model call
    python -m src.assistant.orders_vision 86 --trial       # 3 pages (header, articles with hours, table)
    python -m src.assistant.orders_vision 86               # full scope (cached; stops at the token cap)
    python -m src.assistant.orders_vision 86 --offline     # rebuild the outputs from the cache, no model call

Outputs: data/rules/rules_restriction_86.json (RulesTable), data/rules/order_levels_86.json,
data/rules/order_changes_86.json, data/rules/vision_cache_86/ (page images, model answers, report.json).
Method, checks and limits: docs/orders_vision.md.
"""

import argparse
import base64
import collections
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd
import pymupdf
from pydantic import ValidationError

from src import llm
from src.assistant.extract import _ascii, canon, date_in, excerpt_pieces, hour_in, norm_text, parse_json_answer, pct_in
from src.assistant.schema import Level, Measure, RuleRow, RulesTable, UserType, WaterUse

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RULES = DATA / "rules"
MODEL_NAME = "nebius_vision"
PROMPT_VERSION = "ov1"
DEMO_ZONES = ("75_86_0012", "75_86_0031", "75_86_0013")  # Vonne, Clain amont, Boivre
DPI = 120             # page image sent to the model (A4 -> 992 x 1403 px, gray)
THUMB_DPI = 50        # triage thumbnail ("is this page only a list of communes?")
INK_DPI = 30          # ink measure for the blank-page skip (no model)
MIN_INK = 0.004       # share of dark pixels under which a page is blank / near blank: not sent
MAX_TOKENS = 6000
TOKEN_CAP = 1_200_000  # cap for this work (all "nebius_vision" calls in data/llm_usage.jsonl)
TRIAL = [("29847", 1), ("29847", 4), ("29847", 2)]  # header, articles with hours (11h-18h), table (levels)
LEVELS = [lv.value for lv in Level]


class VisionBudget(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------------------------
# Scope: orders of 2022 whose zones include the demo zones
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class Order:
    arrete_id: str
    numero: str
    date_debut: str
    date_fin: str
    arrete_cadre_id: str
    pdf: str                      # relative to the project root
    path: Path
    zones: list = field(default_factory=list)       # [{"code", "nom", "types"}] from the CSV
    csv_levels: dict = field(default_factory=dict)  # {(zone_code, "SUP"|"SOU"): niveau}
    pages: int = 0


def orders_in_scope(dept="86", zones=DEMO_ZONES, csv_path=None, pdf_dir=None):
    """The restriction orders whose CSV zones include one of `zones`, ordered by date_debut (then id)."""
    csv_path = Path(csv_path or DATA / "vigieau" / f"zone_levels_2022_{dept}.csv")
    pdf_dir = Path(pdf_dir or DATA / "vigieau" / "pdf" / dept)
    z = pd.read_csv(csv_path, dtype={"arrete_id": str, "arrete_cadre_id": str})
    ids = set(z.loc[z["zone_code"].isin(zones), "arrete_id"])
    out = []
    for aid, g in z[z["arrete_id"].isin(ids)].groupby("arrete_id"):
        r = g.iloc[0]
        path = pdf_dir / f"arrete_{aid}.pdf"
        try:
            rel = str(path.resolve().relative_to(ROOT))
        except ValueError:
            rel = str(path)
        zl = [{"code": code, "nom": " ".join(str(gg["zone_nom"].iloc[0]).split()), "types": sorted(set(gg["zone_type"]))}
              for code, gg in g.groupby("zone_code")]
        n = 0
        if path.exists():
            with pymupdf.open(path) as d:
                n = len(d)
        out.append(Order(aid, r["numero"], r["date_debut"], r["date_fin"], str(r["arrete_cadre_id"]), rel, path, zl,
                         {(x["zone_code"], x["zone_type"]): x["niveau"] for _, x in g.iterrows()}, n))
    return sorted(out, key=lambda o: (o.date_debut, o.arrete_id))


def scope_lines(orders, zones=DEMO_ZONES):
    lines = [f"{len(orders)} orders, {sum(o.pages for o in orders)} pages in scope (zones {', '.join(zones)}):"]
    for o in orders:
        demo = sorted(f"{c}:{t}={lv}" for (c, t), lv in o.csv_levels.items() if c in zones)
        lines.append(f"  {o.arrete_id} {o.numero} {o.date_debut}..{o.date_fin} cadre {o.arrete_cadre_id}: "
                     f"{o.pages} p, {len(o.zones)} zones; demo {', '.join(demo)}")
    return lines


# ---------------------------------------------------------------------------------------------------------------
# Rendering (pymupdf) and the cheap blank-page skip
# ---------------------------------------------------------------------------------------------------------------

def render_page(path, page, dpi=DPI):
    """PNG bytes (gray) of 1-based `page`."""
    with pymupdf.open(path) as d:
        return d[page - 1].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False).tobytes("png")


_DARK = bytes(range(128))


def ink_ratio(path, page, dpi=INK_DPI):
    """Share of dark pixels (< 128 on 255) of the page at low resolution."""
    with pymupdf.open(path) as d:
        s = d[page - 1].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False).samples
    return (len(s) - len(s.translate(None, _DARK))) / max(len(s), 1)


def image_part(png):
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}


# ---------------------------------------------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------------------------------------------

SYSTEM = f"""You read ONE scanned page (an image) of a French drought restriction order (arrêté préfectoral de
restriction des usages de l'eau), département de la Vienne (86), 2022. Answer with ONE JSON object only, no other text:
{{"page_kind": ..., "headings": [...], "order": {{...}}, "zone_levels": [...], "rows": [...]}}
Read only what is printed on THIS page. A field the page does not show is null (or []). Never guess a level, an hour,
a date, a percentage or a zone; never use what you know of other orders.

- page_kind: "header" (first page: title, Vu, Considérant), "articles" (articles in prose), "table" (mostly a table),
  "annex" (annex: list of communes, copy of framework tables), "signature" (the signature block is on the page),
  "other". A page that is only a list of communes: page_kind "annex" and empty order / zone_levels / rows.
- headings: the article / annex headings printed on this page, in order, short ("ARTICLE 2", "ANNEXE 2").
- order (only from this page): numero = the order number as printed (e.g. "2022_DDT_SEB_379"); signed_on = the date
  the order is dated / signed ("en date du ...", "Fait à Poitiers, le ..."), YYYY-MM-DD; start / end = the dates the
  measures start / end when the page states them, YYYY-MM-DD; abrogates = numbers of the orders it abrogates, as
  printed. Unknown -> null / [].
- zone_levels: one item per zone (sous-bassin) and indicator whose alert level THIS order sets on this page:
  {{"zone_name_in_text": the sub-basin name as printed ("La Vonne"), "indicator_in_text": the indicator / station
  as printed or null, "resource": "SUP" (rivière, cours d'eau, indicateur rivière) | "SOU" (nappe, eaux souterraines)
  | null (both, or not said), "context": the table title or heading the level belongs to, short, as printed,
  "level_label_in_text": the level as printed ("Alerte renforcée de printemps"), "level": one of {LEVELS} or null,
  "from_date": YYYY-MM-DD when printed ("à compter du lundi 16 mai 2022"), else null,
  "excerpt": your exact transcription of that table row / passage (zone, level, date), at most 300 characters}}.
  A table cell that spans several rows applies to each of them.
- rows: one row = ONE water use + ONE measure, for given zones, at given levels:
  {{"zones": [sub-basin names as printed], "all_zones": true when the passage applies to every zone of the order (then
  zones = []), "zone_text": the zone / indicator as printed or null, "resource_types": ["SUP"] | ["SOU"] | [] (both /
  not said), "levels": the levels printed for this measure ([] when the passage names none),
  "water_use": one of {[w.value for w in WaterUse]},
  "use_text": the use as printed, "user_types": subset of {[u.value for u in UserType]} ([] = all),
  "measure": one of {[m.value for m in Measure]}, "measure_text": the measure as printed (short),
  "volume_reduction_pct": integer only when a reduction % is printed ("VHR -50 %", "réduction de 30 %"), else null,
  "time_slots_allowed" / "time_slots_forbidden": [{{"start": "HH:MM", "end": "HH:MM"}}] only when hours are printed
  ("interdits entre 11h et 18h" -> forbidden 11:00-18:00), "days_rule": as printed or null, "period_text": season as
  printed or null, "start_date" / "end_date": YYYY-MM-DD only when printed with its year, else null,
  "exceptions": as printed, short, or null, "article": the article / annex the passage falls under AS PRINTED ON THIS
  PAGE ("ARTICLE 2", "ANNEXE 2"), null when its heading is on an earlier page,
  "source_excerpt": your exact transcription of the passage or table row (10 to 600 characters) that contains the
  use, the measure and every hour, percentage and date of the row}}.
  Mapping: "Alerte renforcée (de printemps)" = alerte_renforcee; "Crise" = crise; "Alerte (de printemps)" = alerte;
  "Prélèvements à usage agricole", irrigation = irrigation_agricole; pelouses, jardins, espaces verts =
  arrosage_jardins_espaces_verts; golfs, terrains de sport = golfs_terrains_sport; piscines = remplissage_piscines;
  ICPE / industrie = industrie; a measure on every withdrawal = tous_prelevements. "Prélèvements interdits" = interdit;
  VHR / volume reduction / time slots = restreint.
ZONES lists this order's zones (code: name) so that you recognise their names; write the names AS PRINTED on the page,
never codes. A zone not in ZONES gives no item and no row."""

TRIAGE = ("Is this scanned page ONLY a list of communes (municipality names in columns or tables, possibly under "
          "sub-basin / indicator headings), with no article, no measure and no alert level? Answer JSON only: "
          '{"communes_list": true} or {"communes_list": false}.')

REREAD = ("SECOND READ, rows only: answer {\"rows\": [...]} with the rows of this page, same row format and rules as "
          "above (no page_kind, headings, order or zone_levels).")


def zone_list_text(order):
    return "\n".join(f"- {z['code']}: {z['nom']}" for z in sorted(order.zones, key=lambda z: z["code"])) or "- (none)"


def read_messages(order, page, png, reread=False):
    text = f"ORDER: arrêté de restriction, page {page}\nZONES:\n{zone_list_text(order)}" + (f"\n\n{REREAD}" if reread
                                                                                          else "")
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": [{"type": "text", "text": text}, image_part(png)]}]


def triage_messages(png):
    return [{"role": "user", "content": [{"type": "text", "text": TRIAGE}, image_part(png)]}]


# ---------------------------------------------------------------------------------------------------------------
# Model calls, cached per page image hash (+ prompt and zone list): a page is never sent twice
# ---------------------------------------------------------------------------------------------------------------

def _chat(messages, **kw):
    """One call to the vision model (monkeypatched in the tests). Gemma 3 has no thinking switch: no
    chat_template_kwargs; parse_json_answer strips a <think> block anyway."""
    return llm.chat(MODEL_NAME, messages, **kw)


def spent_tokens():
    return llm.usage_so_far(MODEL_NAME)


def answer_key(kind, png, context=""):
    h = hashlib.sha256()
    for part in (PROMPT_VERSION, kind, SYSTEM if kind != "triage" else TRIAGE, context):
        h.update(part.encode())
    h.update(png)
    return h.hexdigest()[:24]


def cached_answer(cache_dir, kind, png, messages, context="", offline=False, max_tokens=MAX_TOKENS, cap=TOKEN_CAP):
    """{"answers": [text, (retry text)], "calls": [...]} for this page image, from the cache or one model call (one
    retry when the answer is not parsable JSON). None when offline and not cached."""
    key = answer_key(kind, png, context)
    p = Path(cache_dir) / "answers" / f"{kind}_{key}.json"
    if p.exists():
        return json.loads(p.read_text())
    if offline:
        return None
    out = {"key": key, "kind": kind, "answers": [], "calls": []}
    msgs = messages
    for attempt in range(2):
        if spent_tokens() >= cap:
            raise VisionBudget(f"vision token cap reached ({cap} tokens in data/llm_usage.jsonl): ask the person")
        r = _chat(msgs, temperature=0, max_tokens=max_tokens)
        out["answers"].append(r["text"])
        out["calls"].append({k: r.get(k) for k in ("model", "prompt_tokens", "completion_tokens", "latency_s",
                                                    "cost_usd")})
        try:
            parse_json_answer(r["text"])
            break
        except (ValueError, json.JSONDecodeError) as e:
            if attempt == 0:
                msgs = messages[:-1] + [{"role": "user", "content": list(messages[-1]["content"]) + [
                    {"type": "text", "text": f"Your previous answer was not valid JSON ({e}). Answer again with ONE "
                                             f"valid JSON object only."}]}]
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    tmp.replace(p)
    return out


def first_json(cached):
    """The first parsable JSON object among the cached answers, or (None, error)."""
    err = "no answer"
    for t in (cached or {}).get("answers", []):
        try:
            return parse_json_answer(t), None
        except (ValueError, json.JSONDecodeError) as e:
            err = f"unparsable answer: {e}"
    return None, err


# ---------------------------------------------------------------------------------------------------------------
# Zone names -> codes (code only, from the order's zone list)
# ---------------------------------------------------------------------------------------------------------------

_STOP = {"le", "la", "les", "l", "du", "de", "des", "d", "bassin", "sous"}


def _core(name):
    """The sub-basin part of a zone name: 'Bassin du Clain - sous bassin de la Vonne' -> 'de la Vonne'."""
    s = re.sub(r"\(.*?\)", " ", str(name or ""))
    m = re.search(r"(?i)sous[\s-]*bassin\s+(.*)$", s)
    return m.group(1) if m else s


def name_key(name):
    """Normalised name: ASCII, lower case, no parentheses, no articles ('La Vonne' -> 'vonne')."""
    s = _ascii(norm_text(_core(name)))
    return " ".join(w for w in re.split(r"[^a-z0-9]+", s) if w and w not in _STOP)


def zone_aliases(zones):
    """{normalised name: code}: the full name, its sub-basin part, and each part of a sub-basin named 'X et Y'
    ('Dive du Sud et de la Bouleure' -> 'dive sud', 'bouleure') when that part names one zone only."""
    cand = collections.defaultdict(set)
    for z in zones:
        for k in {name_key(z["nom"])} | {name_key(p) for p in re.split(r"\s+et\s+", _core(z["nom"]))}:
            if k:
                cand[k].add(z["code"])
    return {k: next(iter(v)) for k, v in cand.items() if len(v) == 1}


def map_zone(name, zones):
    """Code of the zone whose normalised name equals `name` normalised; None when no zone (or several) match."""
    return zone_aliases(zones).get(name_key(name))


# ---------------------------------------------------------------------------------------------------------------
# Checks (code only)
# ---------------------------------------------------------------------------------------------------------------

def level_from_label(label):
    """Level written in a label ('Alerte renforcée de printemps' -> alerte_renforcee); None when it names none."""
    a = _ascii(norm_text(label))
    if re.search(r"\bcrise\b", a):
        return "crise"
    if re.search(r"\balerte\s*renforc", a):
        return "alerte_renforcee"
    if re.search(r"\balerte\b", a):
        return "alerte"
    if re.search(r"\bvigilance\b", a):
        return "vigilance"
    return None


def _in(piece, text):
    """`piece` is written in `text` (case, accents, punctuation and spacing aside)."""
    k = lambda s: re.sub(r"[^a-z0-9]+", " ", _ascii(norm_text(s))).strip()  # noqa: E731
    return bool(k(piece)) and f" {k(piece)} " in f" {k(text)} "


def _iso(v):
    if v in (None, ""):
        return None
    return date.fromisoformat(str(v)).isoformat()


def check_level(item, order, page):
    """(record, errors) for one zone_levels item of the model."""
    if not isinstance(item, dict):
        return None, ["zone level is not a JSON object"]
    errs = []
    name = item.get("zone_name_in_text")
    code = map_zone(name, order.zones) if name else None
    if not code:
        errs.append(f"zone name {name!r} is not in the order's zone list")
    res = item.get("resource")
    if res not in ("SUP", "SOU", None):
        errs.append(f"resource {res!r} is not SUP, SOU or null")
    label = item.get("level_label_in_text") or ""
    lv = level_from_label(label)
    if lv is None:
        errs.append(f"unknown level label {label!r}")
    model_lv = item.get("level")
    if model_lv is not None and model_lv not in LEVELS:
        errs.append(f"unknown level {model_lv!r}")
    elif model_lv is not None and lv is not None and model_lv != lv:
        errs.append(f"level {model_lv!r} does not match the label {label!r} ({lv})")
    ex = str(item.get("excerpt") or "")
    if label and not _in(label, ex):
        errs.append("level label is not in the transcription")
    if name and not _in(name, ex):
        errs.append("zone name is not in the transcription")
    try:
        fd = _iso(item.get("from_date"))
    except ValueError:
        fd, _ = None, errs.append(f"from_date {item.get('from_date')!r} is not YYYY-MM-DD")
    if fd and not date_in(ex, date.fromisoformat(fd)):
        errs.append(f"from_date {fd} is not written in the transcription")
    if errs:
        return None, errs
    return {"arrete_id": order.arrete_id, "numero": order.numero, "page": page, "zone_code": code,
            "zone_name_in_text": name, "indicator_in_text": item.get("indicator_in_text"), "resource": res,
            "context": item.get("context"), "level_label_in_text": label, "level": lv, "from_date": fd,
            "excerpt": ex}, []


def _art_num(a):
    m = re.search(r"\d+(?:\.\d+)*", str(a or ""))
    return m.group(0) if m else None


def _art_kind(a):
    return "annexe" if re.match(r"(?i)\s*annexe", str(a or "")) else "article"


def article_seen(article, headings):
    """The article / annex number is one of the headings (this page's, or the last one of earlier pages)."""
    n, k = _art_num(article), _art_kind(article)
    return bool(n) and any(_art_num(h) == n and _art_kind(h) == k for h in headings if h)


ROW_DROP = ("zones", "all_zones", "zone_codes", "applies_to_all_zones", "article", "source_excerpt", "rule_id",
            "source", "zone_name_in_text")
LIST_FIELDS = ("resource_types", "user_types", "time_slots_allowed", "time_slots_forbidden", "levels")


def check_row(raw, order, page, page_headings, carried, order_levels):
    """(RuleRow, errors, note) for one model row. Zone codes from the name mapping only (a `zone_codes` the model
    wrote is ignored); levels from the passage, or, when it names none, the levels this order states for the row's
    zones (note says so); article as printed on the page, or the last heading of the earlier pages."""
    if not isinstance(raw, dict):
        return None, ["row is not a JSON object"], None
    errs, note = [], None
    names = [n for n in (raw.get("zones") or []) if n]
    all_zones = bool(raw.get("all_zones"))
    codes = []
    for n in names:
        c = map_zone(n, order.zones)
        if c is None:
            errs.append(f"zone name {n!r} is not in the order's zone list")
        elif c not in codes:
            codes.append(c)
    if all_zones and names:
        errs.append("all_zones=true with zone names")
    if not all_zones and not names:
        errs.append("no zone and all_zones=false")
    d = {k: v for k, v in raw.items() if k not in ROW_DROP}
    for k in LIST_FIELDS:
        if d.get(k) is None:
            d[k] = []
    if isinstance(d.get("resource_types"), str):
        d["resource_types"] = [d["resource_types"]]
    if not d["levels"]:
        zs = codes if not all_zones else [z["code"] for z in order.zones]
        res = d["resource_types"] or ["SUP", "SOU", None]
        lv = sorted({x["level"] for x in order_levels if x["zone_code"] in zs and x["resource"] in res + [None]},
                    key=LEVELS.index)
        if lv:
            d["levels"], note = lv, "levels not printed in the passage: the levels this order states for its zones"
        else:
            errs.append("no level in the passage and none stated by the order for its zones")
    article = raw.get("article")
    if article:
        if not article_seen(article, list(page_headings or [])):
            errs.append(f"article {article!r} is not among this page's headings {page_headings}")
    else:
        article = carried
        if not article:
            errs.append("no article on the page and no heading on the earlier pages")
    d["rule_id"] = "pending"
    d["zone_codes"], d["applies_to_all_zones"] = codes, all_zones
    d["source"] = {"doc_type": "arrete_restriction", "doc_id": order.arrete_id, "doc_numero": order.numero,
                   "pdf": order.pdf, "page": page, "article": article or "", "extraction_method": "vision",
                   "source_excerpt": norm_text(raw.get("source_excerpt"))}
    try:
        row = RuleRow.model_validate(d)
    except ValidationError as e:
        return None, errs + [f"schema: {'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()], note
    ex = row.source.source_excerpt
    if row.volume_reduction_pct is not None and not pct_in(ex, row.volume_reduction_pct):
        errs.append(f"volume_reduction_pct {row.volume_reduction_pct} % is not in the transcription")
    for kind, slots in (("allowed", row.time_slots_allowed), ("forbidden", row.time_slots_forbidden)):
        for t in slots:
            for hhmm in (t.start, t.end):
                if not hour_in(ex, hhmm):
                    errs.append(f"hour {hhmm} ({kind} slot) is not in the transcription")
    if row.days_rule and not all(canon(p) in canon(ex) for p in excerpt_pieces(row.days_rule) or ["\x01"]):
        errs.append(f"days_rule {row.days_rule!r} is not in the transcription")
    for name in ("start_date", "end_date"):
        dv = getattr(row, name)
        if dv is not None and not date_in(ex, dv):
            errs.append(f"{name} {dv} is not in the transcription")
    return (None, errs, note) if errs else (row, [], note)


def row_identity(row):
    """What two reads must agree on to confirm a row."""
    return (tuple(sorted(row.zone_codes)), row.applies_to_all_zones, tuple(sorted(row.resource_types)),
            row.water_use.value, tuple(sorted(lv.value for lv in row.levels)), row.measure.value,
            row.volume_reduction_pct, tuple((t.start, t.end) for t in row.time_slots_forbidden),
            tuple((t.start, t.end) for t in row.time_slots_allowed), row.start_date)


# ---------------------------------------------------------------------------------------------------------------
# Reading the orders
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class PageRead:
    order: Order
    page: int
    image: str
    status: str                  # "read", "blank", "communes_list", "missing", "error"
    obj: dict | None = None
    reread: dict | None = None
    calls: list = field(default_factory=list)
    error: str | None = None


def read_order(order, cache_dir, offline=False, triage=True, double=False, pages=None, cap=TOKEN_CAP, log=print):
    out = []
    img_dir = Path(cache_dir) / "png"
    img_dir.mkdir(parents=True, exist_ok=True)
    context = zone_list_text(order)
    for p in range(1, order.pages + 1):
        if pages is not None and p not in pages:
            continue
        png = render_page(order.path, p)
        img = img_dir / f"arrete_{order.arrete_id}_p{p}.png"
        if not img.exists():
            img.write_bytes(png)
        try:
            rel = str(img.resolve().relative_to(ROOT))
        except ValueError:
            rel = str(img)
        pr = PageRead(order, p, rel, "read")
        if ink_ratio(order.path, p) < MIN_INK:
            pr.status = "blank"
            out.append(pr)
            continue
        if triage:
            thumb = render_page(order.path, p, THUMB_DPI)
            t = cached_answer(cache_dir, "triage", thumb, triage_messages(thumb), offline=offline, max_tokens=30,
                              cap=cap)
            if t is None:
                pr.status = "missing"
                out.append(pr)
                continue
            pr.calls += t["calls"]
            tobj, _ = first_json(t)
            if tobj and tobj.get("communes_list") is True:
                pr.status = "communes_list"
                out.append(pr)
                continue
        a = cached_answer(cache_dir, "read", png, read_messages(order, p, png), context, offline, cap=cap)
        if a is None:
            pr.status = "missing"
            out.append(pr)
            continue
        pr.calls += a["calls"]
        pr.obj, pr.error = first_json(a)
        if pr.obj is None:
            pr.status = "error"
        elif double and pr.obj.get("rows"):
            b = cached_answer(cache_dir, "reread", png, read_messages(order, p, png, reread=True), context, offline,
                              cap=cap)
            if b is not None:
                pr.calls += [dict(c, reread=True) for c in b["calls"]]
                pr.reread, _ = first_json(b)
        ntok = sum((c.get("prompt_tokens") or 0) + (c.get("completion_tokens") or 0) for c in pr.calls)
        log(f"  {order.arrete_id} p{p}: {pr.status}" + (f" ({pr.error})" if pr.error else "")
            + (f", {len((pr.obj or {}).get('rows') or [])} rows, {len((pr.obj or {}).get('zone_levels') or [])} "
               f"levels" if pr.obj else "") + (f", {ntok} tokens" if ntok else ""))
        out.append(pr)
    return out


def _list(v):
    return v if isinstance(v, list) else []


def build_order(order, reads):
    """Rows, levels, rejected records and the order header as read, for one order's page reads (code only)."""
    levels, rejected, rows, header = [], [], [], {}
    for pr in reads:
        if not pr.obj:
            continue
        o = pr.obj.get("order") if isinstance(pr.obj.get("order"), dict) else {}
        for k in ("numero", "signed_on", "start", "end"):
            if o.get(k) and k not in header:
                header[k] = {"value": o[k], "page": pr.page}
        for x in _list(o.get("abrogates")):
            header.setdefault("abrogates", []).append({"value": x, "page": pr.page})
        for item in _list(pr.obj.get("zone_levels")):
            rec, errs = check_level(item, order, pr.page)
            if rec:
                rec["image"] = pr.image
                levels.append(rec)
            else:
                rejected.append({"what": "zone_level", "arrete_id": order.arrete_id, "page": pr.page,
                                 "image": pr.image, "reason": "; ".join(errs), "item": item})
    for i, rec in enumerate(levels, 1):
        rec["level_id"] = f"L{order.arrete_id}-p{rec['page']}-{i}"
    carried = None
    notes = {}
    for pr in reads:
        if not pr.obj:
            continue
        heads = [h for h in _list(pr.obj.get("headings")) if isinstance(h, str)]
        page_heads = heads + ([carried] if carried else [])
        kept = []
        for raw in _list(pr.obj.get("rows")):
            row, errs, note = check_row(raw, order, pr.page, page_heads, carried, levels)
            if row:
                kept.append((row, note))
            else:
                rejected.append({"what": "rule_row", "arrete_id": order.arrete_id, "page": pr.page, "image": pr.image,
                                 "reason": "; ".join(errs), "row": raw})
        if pr.reread is not None:  # double read: keep the rows both reads agree on
            second = set()
            for raw in _list(pr.reread.get("rows")):
                r2, _, _ = check_row(raw, order, pr.page, page_heads, carried, levels)
                if r2:
                    second.add(row_identity(r2))
            confirmed = []
            for row, note in kept:
                if row_identity(row) in second:
                    confirmed.append((row, note))
                else:
                    rejected.append({"what": "rule_row", "arrete_id": order.arrete_id, "page": pr.page,
                                     "image": pr.image, "reason": "not confirmed by the second read",
                                     "row": row.model_dump(mode="json")})
            kept = confirmed
        seen = set()
        n = 0
        for row, note in kept:
            k = json.dumps(row.model_dump(mode="json", exclude={"rule_id"}), sort_keys=True)
            if k in seen:
                continue
            seen.add(k)
            n += 1
            row.rule_id = f"R{order.arrete_id}-p{pr.page}-{n}"
            rows.append(row)
            if note:
                notes[row.rule_id] = note
        if heads:
            carried = heads[-1]
    return rows, levels, rejected, header, notes


# ---------------------------------------------------------------------------------------------------------------
# Cross-checks with VigiEau's CSV and changes between consecutive orders (code only)
# ---------------------------------------------------------------------------------------------------------------

def _numero_core(s):
    m = re.search(r"(\d{4})\D{0,3}DDT\D{0,3}SEB\D{0,3}(\d+)", _ascii(str(s or "")), re.I)
    return f"{m.group(1)}_DDT_SEB_{m.group(2)}" if m else None


def check_header(order, header):
    """(i) The order's number and dates as read vs the CSV."""
    def val(k):
        return (header.get(k) or {}).get("value")
    out = {"arrete_id": order.arrete_id, "numero_csv": order.numero, "date_debut_csv": order.date_debut,
           "date_fin_csv": order.date_fin, "read": header}
    nc, nr = _numero_core(order.numero), _numero_core(val("numero"))
    out["numero"] = "not read" if not nr else ("agree" if nc == nr else f"DIFFER: order {nr}, CSV {nc}")
    for k, csv_v in (("start", order.date_debut), ("end", order.date_fin)):
        try:
            v = _iso(val(k))
        except ValueError:
            v = None
        out[k] = "not stated on the pages read" if not v else ("agree" if v == csv_v else
                                                               f"DIFFER: order {v}, CSV {csv_v}")
    return out


def compare_levels(order, levels):
    """(ii) Order-stated levels vs the CSV level for the same order, zone and type. An item with resource null
    (both) is compared with the CSV's SUP and SOU rows."""
    stated = collections.defaultdict(list)
    for x in levels:
        for t in ([x["resource"]] if x["resource"] else ["SUP", "SOU"]):
            stated[(x["zone_code"], t)].append(x)
    out = []
    for (code, t), xs in sorted(stated.items()):
        lv = sorted({x["level"] for x in xs}, key=LEVELS.index)
        csv_v = order.csv_levels.get((code, t))
        if csv_v is None:
            status = "missing_in_csv"
        elif lv == [csv_v]:
            status = "agree"
        elif csv_v in lv:
            status = "partial"  # the order states several levels (several indicators); the CSV holds one of them
        else:
            status = "DISAGREE"
        out.append({"arrete_id": order.arrete_id, "numero": order.numero, "zone_code": code, "resource": t,
                    "demo_zone": code in DEMO_ZONES, "csv_level": csv_v, "order_levels": lv, "status": status,
                    "date_debut_csv": order.date_debut,
                    "stated": [{k: x[k] for k in ("level_id", "page", "image", "level", "level_label_in_text",
                                                  "indicator_in_text", "context", "from_date", "excerpt")}
                               for x in xs]})
    for (code, t), csv_v in sorted(order.csv_levels.items()):
        if (code, t) not in stated:
            out.append({"arrete_id": order.arrete_id, "numero": order.numero, "zone_code": code, "resource": t,
                        "demo_zone": code in DEMO_ZONES, "csv_level": csv_v, "order_levels": [],
                        "status": "not_read_in_order", "date_debut_csv": order.date_debut, "stated": []})
    return out


def rule_summary(row):
    """The structured content compared between two orders (free text aside: two scans are transcribed apart)."""
    return {"levels": [lv.value for lv in row.levels], "measure": row.measure.value,
            "volume_reduction_pct": row.volume_reduction_pct,
            "time_slots_forbidden": [f"{t.start}-{t.end}" for t in row.time_slots_forbidden],
            "time_slots_allowed": [f"{t.start}-{t.end}" for t in row.time_slots_allowed],
            "days_rule": row.days_rule, "start_date": row.start_date.isoformat() if row.start_date else None,
            "end_date": row.end_date.isoformat() if row.end_date else None}


def order_states(order, rows, levels):
    """{(zone_code, resource, use): (sorted summaries, cites)}; use "level" for the order-stated level."""
    st = collections.defaultdict(lambda: (set(), set()))
    zones = [z["code"] for z in order.zones]
    for r in rows:
        for z in (zones if r.applies_to_all_zones else r.zone_codes):
            for t in (r.resource_types or ["SUP", "SOU"]):
                s, c = st[(z, t, r.water_use.value)]
                s.add(json.dumps(rule_summary(r), sort_keys=True))
                c.add(r.rule_id)
    for x in levels:
        for t in ([x["resource"]] if x["resource"] else ["SUP", "SOU"]):
            s, c = st[(x["zone_code"], t, "level")]
            s.add(x["level"])
            c.add(x["level_id"])
    return {k: (sorted(s), sorted(c)) for k, (s, c) in st.items()}


def compute_changes(orders, rows_by_order, levels_by_order, complete=None):
    """Changes between consecutive orders (by date_debut), per zone, resource and use. `complete` = ids of orders
    whose every non-skipped page was read: an 'added' / 'removed' item needs both orders complete."""
    complete = set(complete if complete is not None else [o.arrete_id for o in orders])
    states = {o.arrete_id: order_states(o, rows_by_order.get(o.arrete_id, []), levels_by_order.get(o.arrete_id, []))
              for o in orders}
    items = []
    for a, b in zip(orders, orders[1:]):
        sa, sb = states[a.arrete_id], states[b.arrete_id]
        both = a.arrete_id in complete and b.arrete_id in complete
        for key in sorted(set(sa) | set(sb)):
            va, vb = sa.get(key), sb.get(key)
            if va and vb and va[0] == vb[0]:
                continue
            if (va is None or vb is None) and not both:
                continue
            kind = "changed" if va and vb else ("added" if vb else "removed")
            z, t, use = key

            def show(v):
                if v is None:
                    return None
                return v[0] if use == "level" else [json.loads(s) for s in v[0]]
            items.append({"zone_code": z, "resource": t, "use": use, "kind": kind, "demo_zone": z in DEMO_ZONES,
                          "from_order": {"arrete_id": a.arrete_id, "numero": a.numero},
                          "to_order": {"arrete_id": b.arrete_id, "numero": b.numero},
                          "date": b.date_debut, "date_source": "VigiEau CSV date_debut of to_order",
                          "before": show(va), "after": show(vb),
                          "cites": sorted((va[1] if va else []) + (vb[1] if vb else []))})
    return items


# ---------------------------------------------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------------------------------------------

def _usage(reads):
    u = collections.Counter()
    for pr in reads:
        for c in pr.calls:
            u["calls"] += 1
            u["reread_calls"] += bool(c.get("reread"))
            u["prompt_tokens"] += c.get("prompt_tokens") or 0
            u["completion_tokens"] += c.get("completion_tokens") or 0
            u["cost_usd"] += c.get("cost_usd") or 0
            if c.get("reread"):
                u["reread_tokens"] += (c.get("prompt_tokens") or 0) + (c.get("completion_tokens") or 0)
    return dict(u)


def run(dept="86", trial=False, offline=False, triage=True, double=False, out_dir=None, cache_dir=None, orders=None,
        cap=TOKEN_CAP, log=print):
    out_dir = Path(out_dir or RULES)
    cache_dir = Path(cache_dir or RULES / f"vision_cache_{dept}")
    orders = orders if orders is not None else orders_in_scope(dept)
    for line in scope_lines(orders):
        log(line)
    if trial:
        want = collections.defaultdict(set)
        for aid, p in TRIAL:
            want[aid].add(p)
        orders = [o for o in orders if o.arrete_id in want]
        triage, double = False, True
    all_reads, stopped = [], None
    for o in orders:
        try:
            all_reads += read_order(o, cache_dir, offline, triage, double, want[o.arrete_id] if trial else None, cap,
                                    log)
        except (VisionBudget, llm.BudgetExceeded) as e:
            stopped = str(e)
            log(f"STOPPED: {e}")
            break
    reads_by = collections.defaultdict(list)
    for pr in all_reads:
        reads_by[pr.order.arrete_id].append(pr)
    rows, levels, rejected, headers, notes, comparison = [], [], [], [], {}, []
    rows_by, levels_by = {}, {}
    for o in orders:
        r, lv, rej, head, nt = build_order(o, reads_by.get(o.arrete_id, []))
        rows += r
        levels += lv
        rejected += rej
        notes.update(nt)
        rows_by[o.arrete_id], levels_by[o.arrete_id] = r, lv
        headers.append(check_header(o, head))
        comparison += compare_levels(o, lv)
    complete = [o.arrete_id for o in orders
                if reads_by.get(o.arrete_id) and len(reads_by[o.arrete_id]) == o.pages
                and not any(pr.status in ("missing", "error") for pr in reads_by[o.arrete_id])]
    changes = compute_changes(orders, rows_by, levels_by, complete) if not trial else []
    table = RulesTable(rows=rows)
    usage = _usage(all_reads)
    status_count = collections.Counter(pr.status for pr in all_reads)
    report = {"scope": scope_lines(orders), "trial": trial, "triage": triage, "double_read": double,
              "stopped": stopped, "pages": dict(status_count), "complete_orders": complete,
              "pages_not_read": [{"arrete_id": pr.order.arrete_id, "page": pr.page, "status": pr.status,
                                  "error": pr.error, "image": pr.image} for pr in all_reads if pr.status != "read"],
              "usage_this_scope": usage, "vision_tokens_logged_total": spent_tokens(), "rejected": rejected}
    levels_doc = {"note": "Zone levels as each scanned restriction order states them (read by the vision model, "
                          "checked by code), compared with VigiEau's CSV (data/vigieau/zone_levels_2022_86.csv) for "
                          "the same order, zone and type. status: agree | partial (the order states several levels "
                          "for the zone, e.g. one per indicator; the CSV holds one of them) | DISAGREE | "
                          "missing_in_csv | not_read_in_order. resource null in the order = both SUP and SOU.",
                  "orders": headers, "levels": levels,
                  "disagreements": [c for c in comparison if c["status"] in ("DISAGREE", "missing_in_csv")],
                  "comparison": comparison, "rows_with_levels_from_order_table": notes}
    target = cache_dir / "trial" if trial else out_dir
    target.mkdir(parents=True, exist_ok=True)
    (target / f"rules_restriction_{dept}.json").write_text(table.model_dump_json(indent=1))
    (target / f"order_levels_{dept}.json").write_text(json.dumps(levels_doc, ensure_ascii=False, indent=1,
                                                                 default=str))
    if not trial:
        (target / f"order_changes_{dept}.json").write_text(json.dumps(
            {"note": "Changes between consecutive orders (VigiEau date_debut order), per zone, resource and use; "
                     "use 'level' = the level the order states. Computed by code from rules_restriction_86.json and "
                     "order_levels_86.json. 'added' / 'removed' only between two orders read completely.",
             "items": changes}, ensure_ascii=False, indent=1))
    (target / "report.json" if trial else cache_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1, default=str))
    st = collections.Counter(c["status"] for c in comparison)
    log(f"{len(rows)} rows, {len(levels)} zone levels, {len(rejected)} rejected; level comparison {dict(st)}; "
        f"{len(changes)} change items; pages {dict(status_count)}")
    log(f"tokens (this scope, cached answers): {usage.get('prompt_tokens', 0)} in + "
        f"{usage.get('completion_tokens', 0)} out in {usage.get('calls', 0)} calls, "
        f"{usage.get('cost_usd', 0):.4f} USD; all vision calls logged: {spent_tokens()}")
    log(f"wrote {target}")
    return {"rows": table, "levels": levels_doc, "changes": changes, "report": report}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read the scanned 2022 restriction orders with the Nebius vision model.")
    ap.add_argument("dept", nargs="?", default="86")
    ap.add_argument("--trial", action="store_true", help=f"only {TRIAL} (double read on)")
    ap.add_argument("--offline", action="store_true", help="no model call: rebuild the outputs from the cache")
    ap.add_argument("--list", action="store_true", help="print the orders / pages in scope and stop")
    ap.add_argument("--no-triage", action="store_true", help="send list-of-communes pages to the full read too")
    ap.add_argument("--double-read", action="store_true", help="re-ask the rows of every page that has rows")
    a = ap.parse_args(argv)
    if a.list:
        for line in scope_lines(orders_in_scope(a.dept)):
            print(line)
        return 0
    if not a.offline and llm.missing(MODEL_NAME):
        print(f"Refused: the vision model is not configured ({', '.join(llm.missing(MODEL_NAME))} not set in .env). "
              f"Set NEBIUS_MODEL_VISION (a vision-language model id from the Nebius Token Factory console), or use "
              f"--offline to rebuild the outputs from the cache.", file=sys.stderr)
        return 2
    run(a.dept, trial=a.trial, offline=a.offline, triage=not a.no_triage, double=a.double_read)
    return 0


if __name__ == "__main__":
    sys.exit(main())
