"""Eval: accuracy, cited-article rate, cost per 1,000 questions and mean latency, for Nebius and the Claude baseline.

Every question goes through the real answer pipeline (src.assistant.answer.answer): parcel -> zone -> level in force
on the day -> rule rows -> the model writes the answer. Expected answers come from the orders' text
(eval/questions.jsonl, see docs/eval_questions.md), never from data/rules/rules_86.json.

Run: python eval/run.py [--models nebius,baseline] [--limit N] [--include-drafts] [--workers N]
  - Questions with status VALIDATED are run. While none is VALIDATED, DRAFT questions are run too (the header says
    so); --include-drafts adds them in any case. EXAMPLE questions are never run.
  - A model that is not configured (missing .env entry) or over its budget is reported as skipped, with the reason.
Writes eval/results/<timestamp>.json and docs/eval_results.md (one table + per-question mismatches).
"""

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

QUESTIONS = ROOT / "eval" / "questions.jsonl"
RESULTS = ROOT / "eval" / "results"
REPORT = ROOT / "docs" / "eval_results.md"
MODEL_LABEL = {"nebius": "Nebius", "baseline": "Claude baseline"}
VERDICTS = ("oui", "non", "sous_conditions", "inconnu")


# ---------- questions ----------

def load_questions(path=QUESTIONS, include_drafts=False):
    """(questions to run, header note). VALIDATED questions always; DRAFT ones too when asked or when none is
    VALIDATED yet; EXAMPLE never."""
    qs = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    qs = [q for q in qs if q.get("status") != "EXAMPLE"]
    validated = [q for q in qs if q.get("status") == "VALIDATED"]
    drafts = [q for q in qs if q.get("status") == "DRAFT"]
    if include_drafts:
        return validated + drafts, (f"{len(validated)} VALIDATED + {len(drafts)} DRAFT questions "
                                    f"(--include-drafts)")
    if not validated:
        return drafts, (f"no question is VALIDATED yet: running the {len(drafts)} DRAFT questions "
                        f"(expected answers not yet reviewed by the person)")
    return validated, f"{len(validated)} VALIDATED questions ({len(drafts)} DRAFT left out; --include-drafts to add)"


# ---------- article normalisation ----------

_ROMAN = {"i": 1, "v": 5, "x": 10}


def _roman(s):
    total, prev = 0, 0
    for ch in reversed(s):
        v = _ROMAN[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


_KEY_RE = re.compile(r"(?i)\b(annexe|article|art)\b\.?\s*(?:n\s*[°o]\s*)?(\d+(?:\s*[.\-]\s*\d+)*|[ivx]+\b)")


def article_key(s):
    """'Annexe 2' / 'annexe II' -> ('annexe', '2'); 'Article 4.1.1' / 'art. 4-1-1' -> ('article', '4.1.1').
    None when no article or annex reference is found."""
    if not s:
        return None
    t = str(s).replace("1er", "1")
    m = _KEY_RE.search(t)
    if not m:
        return None
    kind = "annexe" if m.group(1).lower() == "annexe" else "article"
    num = re.sub(r"\s+", "", m.group(2)).replace("-", ".").lower()
    if re.fullmatch(r"[ivx]+", num):
        num = str(_roman(num))
    return kind, num


def all_article_keys(text):
    """Every article / annex reference in a free text."""
    out = set()
    for m in _KEY_RE.finditer(str(text or "").replace("1er", "1")):
        k = article_key(m.group(0))
        if k:
            out.add(k)
    return out


def article_hit(expected, cited):
    """The expected article is among the cited ones: same key, or a cited sub-article of it
    (expected 'Article 4.1' is met by a cited 'Article 4.1.1')."""
    e = article_key(expected)
    if e is None:
        return False
    for c in cited or []:
        k = c if isinstance(c, tuple) else article_key(c)
        if k and k[0] == e[0] and (k[1] == e[1] or k[1].startswith(e[1] + ".")):
            return True
    return False


# ---------- scoring (pure, tested in tests/test_eval_scoring.py) ----------

def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def score(rows):
    """rows: one per question, {expected: {allowed, article}, predicted: {allowed, cited_articles}, model_called,
    cost_usd, latency_ms, tokens: {total}, citation_check}. Returns the metrics of one model."""
    n = len(rows)
    if n == 0:
        return {"n": 0, "accuracy": None, "cited_article_rate": None, "n_with_article": 0,
                "citation_check_failed": 0, "model_calls": 0, "no_model_call": 0, "cost_per_1000_usd": None,
                "cost_unknown": False, "mean_tokens_per_question": None, "mean_tokens_per_model_call": None,
                "mean_latency_ms_model_calls": None, "mean_latency_ms_all": None}
    acc = sum(r["predicted"]["allowed"] == r["expected"]["allowed"] for r in rows) / n
    with_art = [r for r in rows if r["expected"].get("article")]
    cited = (sum(article_hit(r["expected"]["article"], r["predicted"].get("cited_articles")) for r in with_art)
             / len(with_art)) if with_art else None
    called = [r for r in rows if r.get("model_called")]
    # a question answered without a model call costs nothing; a model call with an unknown price makes the cost unknown
    unknown = any(r.get("cost_usd") is None for r in called)
    cost = None if unknown else 1000 * _mean((r.get("cost_usd") or 0.0) for r in rows)
    tok = [(r.get("tokens") or {}).get("total") or 0 for r in rows]
    lat_called = _mean(r["latency_ms"] for r in called)
    return {"n": n, "accuracy": round(acc, 3),
            "cited_article_rate": round(cited, 3) if cited is not None else None, "n_with_article": len(with_art),
            "citation_check_failed": sum(r.get("citation_check") == "failed" for r in called),
            "model_calls": len(called), "no_model_call": n - len(called),
            "cost_per_1000_usd": round(cost, 4) if cost is not None else None, "cost_unknown": unknown,
            "mean_tokens_per_question": round(_mean(tok), 1),
            "mean_tokens_per_model_call": round(_mean((r["tokens"]["total"] for r in called)), 1) if called else None,
            "mean_latency_ms_model_calls": round(lat_called) if lat_called is not None else None,
            "mean_latency_ms_all": round(_mean(r["latency_ms"] for r in rows))}


# ---------- running ----------

def to_row(q, res):
    """One answer() result -> the stored row (expected next to predicted)."""
    cited = list(res.get("model_articles") or [])
    keys = set(filter(None, (article_key(c) for c in cited))) | all_article_keys(res.get("answer"))
    row_articles = [c.get("article") for c in res.get("citations") or [] if c.get("article")]
    exp = q["expected"]
    return {"id": q["id"], "question": q["question"], "profile_id": q.get("profile_id"),
            "parcel_id": q.get("parcel_id"), "day": q["day"], "expected": exp,
            "predicted": {"allowed": res.get("allowed"), "answer": res.get("answer"), "model_articles": cited,
                          "cited_articles": sorted(f"{k} {n}" for k, n in keys)},
            "level_in_force": (res.get("in_force_today") or {}).get("level"),
            "zone": (res.get("zone") or {}).get("code"), "water_use": res.get("water_use"),
            "status": res.get("status"), "model_called": bool(res.get("model")), "model": res.get("model"),
            "citation_check": res.get("citation_check"), "citation_problems": res.get("citation_problems"),
            "citations": [{k: c.get(k) for k in ("rule_id", "article", "doc_numero", "page", "excerpt")}
                          for c in res.get("citations") or []],
            "expected_article_in_rows": (article_hit(exp.get("article"), row_articles)
                                         if exp.get("article") else None),
            "tokens": res.get("tokens") or {"prompt": 0, "completion": 0, "total": 0},
            "cost_usd": res.get("cost_usd"), "latency_ms": res.get("latency_ms")}


def run_model(name, qs, answer_fn=None, missing_fn=None, workers=1):
    """{rows, skipped}. `answer_fn` / `missing_fn` are injectable for tests (defaults: the real pipeline, src.llm)."""
    if answer_fn is None or missing_fn is None:
        from src import llm
        from src.assistant.answer import answer
        answer_fn = answer_fn or answer
        missing_fn = missing_fn or llm.missing
    from src.assistant.answer import ModelUnavailable
    miss = missing_fn(name)
    if miss:
        return {"rows": [], "skipped": f"{', '.join(miss)} missing in .env"}

    def one(q):
        res = answer_fn(q["question"], profile_id=q.get("profile_id"), parcel_id=q.get("parcel_id"),
                        day=q["day"], model=name)
        return to_row(q, res)

    rows = []
    try:
        if workers <= 1:
            for q in qs:
                rows.append(one(q))
                print(f"  {name} {q['id']}: {rows[-1]['predicted']['allowed']} (expected {q['expected']['allowed']})",
                      flush=True)
        else:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                rows = list(ex.map(one, qs))
    except ModelUnavailable as e:
        return {"rows": rows, "skipped": f"model unavailable after {len(rows)} questions: {e}"}
    return {"rows": rows, "skipped": None}


# ---------- report ----------

def _pct(x):
    return "—" if x is None else f"{100 * x:.0f} %"


def _cost(m):
    if m.get("cost_per_1000_usd") is not None:
        return f"{m['cost_per_1000_usd']:.2f} USD"
    if m.get("cost_unknown"):
        return f"unknown (price not set; {m['mean_tokens_per_question']:.0f} tokens/question)"
    return "—"


def _lat(m):
    if m.get("mean_latency_ms_model_calls") is None:
        return f"— ({m['mean_latency_ms_all']} ms all)" if m.get("mean_latency_ms_all") is not None else "—"
    return f"{m['mean_latency_ms_model_calls']} ms ({m['mean_latency_ms_all']} ms all)"


def results_table(models):
    """models: {name: {metrics, skipped}} -> the one markdown table."""
    lines = ["| model | accuracy | cited-article rate | cost per 1,000 questions | mean latency (model calls; all) "
             "| questions run | model calls |",
             "|---|---|---|---|---|---|---|"]
    for name in ("nebius", "baseline"):
        if name not in models:
            continue
        m, skipped = models[name].get("metrics") or {}, models[name].get("skipped")
        label = MODEL_LABEL.get(name, name)
        if skipped and not m.get("n"):
            lines.append(f"| {label} | skipped: {skipped} | — | — | — | 0 | 0 |")
            continue
        cited = (f"{_pct(m['cited_article_rate'])} (of {m['n_with_article']})"
                 if m.get("cited_article_rate") is not None else "—")
        lines.append(f"| {label}{' (stopped: ' + skipped + ')' if skipped else ''} | {_pct(m['accuracy'])} | {cited} "
                     f"| {_cost(m)} | {_lat(m)} | {m['n']} | {m['model_calls']} |")
    return "\n".join(lines)


def mismatches(rows):
    return [r for r in rows if r["predicted"]["allowed"] != r["expected"]["allowed"]
            or (r["expected"].get("article") and not article_hit(r["expected"]["article"],
                                                                   r["predicted"]["cited_articles"]))]


def write_report(out, path=REPORT):
    lines = ["# Eval results (Vienne 86, 2022 replay)", "",
             f"Generated by `python eval/run.py` on {out['run_at']}. Do not edit by hand: re-run it.", "",
             f"**Caveat: {out['header']}.** The expected verdicts and articles were drafted from the framework order "
             "text (arrêté-cadre Clain n°156_2022, VigiEau 29791) and are DRAFT until the person validates them "
             "(docs/eval_questions.md). The numbers below are provisional.", "",
             results_table(out["models"]), "",
             "- accuracy: predicted verdict (oui / non / sous_conditions / inconnu) equals the expected one.",
             "- cited-article rate: among questions with an expected article, share where the answer cites it "
             "(model's `articles` list or the answer text; 'Annexe 2' = 'annexe II', 'Article 4.1.1' = 'art. 4.1.1'; "
             "a cited sub-article counts).",
             "- cost per 1,000 questions: mean cost per question x 1000; a question answered without a model call "
             "costs 0. 'unknown' while the price in eval/prices.json is null.",
             "- mean latency: over the questions that called the model, and (in brackets) over all questions."]
    for name, d in out["models"].items():
        m = d.get("metrics") or {}
        if not m.get("n"):
            continue
        lines += ["", f"## {MODEL_LABEL.get(name, name)}", "",
                  f"- {m['n']} questions, {m['model_calls']} model calls, {m['no_model_call']} answered without a "
                  "model call (no order in force, or no matching rule row): both models get the same deterministic "
                  "answer there.",
                  f"- citation_check failures (the model cited an article that is not in the rows it was given): "
                  f"{m['citation_check_failed']} of {m['model_calls']} model calls.",
                  f"- tokens: {d.get('tokens_total', 0)} in total, {m['mean_tokens_per_question']} per question, "
                  f"{m['mean_tokens_per_model_call']} per model call (to compute the cost once the price is known).",
                  ""]
        mm = mismatches(d["rows"])
        lines += [f"### Mismatches ({len(mm)})", ""]
        if not mm:
            lines.append("None.")
            continue
        lines += ["| id | parcel / day / level | question | expected | got | expected article cited? | "
                  "expected article in rows given? | status |", "|---|---|---|---|---|---|---|---|"]
        for r in mm:
            e = r["expected"]
            art = e.get("article") or "—"
            hit = ("—" if not e.get("article") else
                   ("yes" if article_hit(e["article"], r["predicted"]["cited_articles"]) else "no"))
            inrows = {True: "yes", False: "no", None: "—"}[r["expected_article_in_rows"]]
            got_art = ", ".join(r["predicted"]["cited_articles"]) or "none"
            q = r["question"].replace("|", "/")
            lines.append(f"| {r['id']} | {r['parcel_id']} / {r['day']} / {r['level_in_force']} | {q} | "
                         f"{e['allowed']} ({art}) | {r['predicted']['allowed']} ({got_art}) | {hit} | {inrows} | "
                         f"{r['status']} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="nebius,baseline")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--include-drafts", action="store_true")
    ap.add_argument("--workers", type=int, default=1, help="parallel questions per model (1 = sequential latency)")
    args = ap.parse_args(argv)
    qs, header = load_questions(include_drafts=args.include_drafts)
    if args.limit:
        qs = qs[:args.limit]
        header += f"; --limit {args.limit}"
    print(f"{len(qs)} questions — {header}")
    from src import llm
    out = {"run_at": datetime.now().isoformat(timespec="seconds"), "header": header, "n_questions": len(qs),
           "models": {}}
    for name in [m.strip() for m in args.models.split(",") if m.strip()]:
        before = llm.usage_so_far(name) if name == "nebius" else None
        t0 = time.perf_counter()
        r = run_model(name, qs, workers=args.workers)
        if r["skipped"] and not r["rows"]:
            print(f"{name}: skipped: {r['skipped']}")
        rows = r["rows"]
        d = {"skipped": r["skipped"], "metrics": score(rows), "rows": rows,
             "tokens_total": sum(x["tokens"]["total"] for x in rows), "wall_s": round(time.perf_counter() - t0, 1)}
        if before is not None:
            d["nebius_tokens_logged_before"], d["nebius_tokens_logged_after"] = before, llm.usage_so_far(name)
        out["models"][name] = d
        if rows:
            print(f"{name}: {d['metrics']}  tokens={d['tokens_total']}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    write_report(out)
    print(results_table(out["models"]))
    print(f"results: {path.relative_to(ROOT)}; report: {REPORT.relative_to(ROOT)}")
    return out


if __name__ == "__main__":
    main()
