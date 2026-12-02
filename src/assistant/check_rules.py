"""Hand check of the rules table: print N random rules next to their source text (no model call).

    python -m src.assistant.check_rules 86 [--n 10] [--seed N]

For each rule: its key fields, then the verbatim excerpt it cites and the page lines around it (lines of the excerpt
marked with '>'), read again from the PDF, so a person can check the row against the order.
"""

import argparse
import json
import random
import textwrap

from src.assistant.extract import ROOT, RULES, canon, excerpt_pieces
from src.assistant.schema import RulesTable

CONTEXT_LINES = 4
_docs = {}


def page_lines(pdf, page):
    from src.regles.seuils import PdfText
    if pdf not in _docs:
        _docs[pdf] = PdfText(ROOT / pdf)
    return _docs[pdf].lines(page)


def occurrences(p, lines, max_span=12):
    """Line runs (a, b) where the canonical piece `p` sits, smallest run per start line."""
    out = []
    for a in range(len(lines)):
        for b in range(a, min(len(lines), a + max_span)):
            if p in canon("\n".join(lines[a:b + 1])):
                if not out or out[-1][1] != b:   # a run starting later that ends on the same line is smaller
                    out.append((a, b))
                else:
                    out[-1] = (a, b)
                break
    return out


def locate(excerpt, lines, window=15):
    """Indexes of the page lines holding the excerpt. The longest verbatim piece is the anchor; every other piece is
    marked where it occurs closest to the anchor. A piece read down a table column (a multi-line cell) is marked on
    the lines near the anchor whose cells are part of it."""
    pieces = sorted({canon(x) for x in excerpt_pieces(excerpt)}, key=len, reverse=True)
    found = {p: occurrences(p, lines) for p in pieces}
    anchor = next(((a + b) / 2 for p in pieces for a, b in found[p][:1]), None)
    if anchor is None:
        return []
    marked = set()
    for p in pieces:
        if found[p]:
            a, b = min(found[p], key=lambda r: abs((r[0] + r[1]) / 2 - anchor))
            marked |= set(range(a, b + 1))
            continue
        for j, line in enumerate(lines):
            if abs(j - anchor) <= window and any(len(x) >= 4 and x in p for x in (canon(c) for c in line.split("  "))):
                marked.add(j)
    return sorted(marked)


def fmt_slots(slots):
    return ", ".join(f"{t.start}-{t.end}" for t in slots) or "-"


def show(row, i, n):
    s = row.source
    zones = "ALL zones of the order" if row.applies_to_all_zones else ", ".join(row.zone_codes)
    fields = [
        ("rule", row.rule_id),
        ("order", f"{s.doc_type} {s.doc_id} ({s.doc_numero})"),
        ("cited", f"{s.article}, page {s.page} of {s.pdf}"),
        ("zones", zones + (f"  [as written: {row.zone_text}]" if row.zone_text else "")),
        ("resource", "/".join(row.resource_types) or "SUP+SOU (not distinguished)"),
        ("levels", ", ".join(l.value for l in row.levels)),
        ("use", f"{row.water_use.value}  [as written: {row.use_text}]"),
        ("users", ", ".join(u.value for u in row.user_types) or "every user"),
        ("measure", f"{row.measure.value}: {row.measure_text}"),
        ("reduction", f"{row.volume_reduction_pct} %" if row.volume_reduction_pct is not None else "-"),
        ("allowed", fmt_slots(row.time_slots_allowed)),
        ("forbidden", fmt_slots(row.time_slots_forbidden)),
        ("days", row.days_rule or "-"),
        ("period", row.period_text or "-"),
        ("dates", f"{row.start_date or '-'} -> {row.end_date or '-'}"),
        ("exceptions", row.exceptions or "-"),
    ]
    print("=" * 100)
    print(f"[{i}/{n}] RULE")
    for k, v in fields:
        print(textwrap.fill(str(v), 100, initial_indent=f"  {k:<11}", subsequent_indent=" " * 13))
    print("  SOURCE excerpt (verbatim):")
    print(textwrap.fill(" ".join(s.source_excerpt.split()), 96, initial_indent="    | ", subsequent_indent="    | "))
    try:
        lines = page_lines(s.pdf, s.page)
    except Exception as e:  # PDF missing or fonts missing: the excerpt above is still shown
        print(f"  (page text unavailable: {e})")
        return
    marked = locate(s.source_excerpt, lines)
    if not marked:
        print("  !! excerpt NOT found on the page")
        return
    a, b = marked[0], marked[-1]
    print(f"  PAGE {s.page} lines {a + 1}-{b + 1} of {len(lines)} (lines holding the excerpt marked >; table cells "
          f"are separated by two spaces):")
    for j in range(max(0, a - CONTEXT_LINES), min(len(lines), b + CONTEXT_LINES + 1)):
        print(f"   {'>' if j in marked else ' '} {lines[j]}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="print random rules next to their source text")
    ap.add_argument("dept", nargs="?", default="86")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args(argv)
    path = RULES / f"rules_{a.dept}.json"
    table = RulesTable.model_validate(json.loads(path.read_text()))
    rng = random.Random(a.seed)
    rows = rng.sample(table.rows, min(a.n, len(table.rows)))
    print(f"{len(rows)} random rules out of {len(table.rows)} ({path.relative_to(ROOT)}), seed={a.seed}")
    for i, r in enumerate(rows, 1):
        show(r, i, len(rows))


if __name__ == "__main__":
    main()
