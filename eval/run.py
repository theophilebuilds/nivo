"""Eval: accuracy, cited-article rate, cost per 1,000 questions and mean latency, for Nebius and the baseline.

Run: python eval/run.py                      # real questions only (status != EXAMPLE)
     python eval/run.py --include-examples   # also the EXAMPLE questions (format check)
A model with missing keys in .env is skipped. Results go to eval/results/<timestamp>.json.
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

QUESTIONS = ROOT / "eval" / "questions.jsonl"
RESULTS = ROOT / "eval" / "results"
MAX_CONTEXT_CHARS = 120_000

SYSTEM = (
    "Tu es un assistant qui lit des arrêtés sécheresse français. Réponds uniquement à partir du texte fourni. "
    "Réponds en JSON : {\"answer\": \"...\", \"allowed\": \"oui\" | \"non\" | \"sous_conditions\" | \"inconnu\", "
    "\"article\": \"Article N\"}. Cite toujours l'article. Si le texte ne permet pas de répondre, allowed = \"inconnu\"."
)


def load_questions(include_examples):
    qs = [json.loads(l) for l in QUESTIONS.read_text().splitlines() if l.strip()]
    qs = [q for q in qs if include_examples or q.get("status") != "EXAMPLE"]
    return [q for q in qs if q["expected"]["allowed"] != "TO_FILL"]


def article_key(s):
    """'Article 2.1', 'article 2-1 :', 'Art. 2.1' -> '2.1'. None if no number."""
    if not s:
        return None
    m = re.search(r"(?i)art(?:icle|\.)?\s*(\d+(?:[.\-]\d+)*)", s) or re.search(r"(\d+(?:[.\-]\d+)*)", s)
    return m.group(1).replace("-", ".") if m else None


def parse_answer(text):
    """Model text -> dict with answer / allowed / article. Tolerates code fences and extra text."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        d = {}
    return {"answer": d.get("answer", text), "allowed": str(d.get("allowed", "inconnu")).strip().lower(),
            "article": d.get("article")}


def score(rows):
    """rows: [{expected, predicted, latency_s, cost_usd}] -> metrics. Pure function (tested in tests/)."""
    n = len(rows)
    if n == 0:
        return {"n": 0, "accuracy": None, "cited_article_rate": None, "cost_per_1000_usd": None, "mean_latency_s": None}
    acc = sum(r["predicted"]["allowed"] == r["expected"]["allowed"] for r in rows) / n
    cited = sum(article_key(r["predicted"].get("article")) is not None
                and article_key(r["predicted"].get("article")) == article_key(r["expected"]["article"]) for r in rows) / n
    costs = [r["cost_usd"] for r in rows]
    cost = None if any(c is None for c in costs) else 1000 * sum(costs) / n
    return {"n": n, "accuracy": round(acc, 3), "cited_article_rate": round(cited, 3),
            "cost_per_1000_usd": round(cost, 4) if cost is not None else None,
            "mean_latency_s": round(sum(r["latency_s"] for r in rows) / n, 3)}


_text_cache = {}


def context(q):
    pdf = q.get("source", {}).get("pdf")
    if not pdf:
        return ""
    if pdf not in _text_cache:
        import pymupdf
        _text_cache[pdf] = "\n".join(p.get_text() for p in pymupdf.open(ROOT / pdf))[:MAX_CONTEXT_CHARS]
    return _text_cache[pdf]


def run_model(name, qs):
    from src.llm import chat
    rows = []
    for q in qs:
        msgs = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Texte de l'arrêté ({q['source']['order']}) :\n{context(q)}\n\n"
                                            f"Date : {q['date']}\nQuestion : {q['question']}"}]
        r = chat(name, msgs, temperature=0)
        rows.append({"id": q["id"], "expected": q["expected"], "predicted": parse_answer(r["text"]),
                     "latency_s": r["latency_s"], "cost_usd": r["cost_usd"], "model": r["model"],
                     "prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"]})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-examples", action="store_true")
    args = ap.parse_args()
    from src.llm import missing
    qs = load_questions(args.include_examples)
    print(f"{len(qs)} questions" + ("" if args.include_examples else " (EXAMPLE questions excluded; --include-examples to add them)"))
    out = {"run_at": datetime.now().isoformat(timespec="seconds"), "n_questions": len(qs), "models": {}}
    for name in ("nebius", "baseline"):
        miss = missing(name)
        if miss:
            print(f"{name}: SKIPPED, missing {', '.join(miss)} in .env")
            out["models"][name] = {"skipped": f"missing {miss}"}
            continue
        rows = run_model(name, qs)
        out["models"][name] = {"metrics": score(rows), "rows": rows}
        print(f"{name}: {out['models'][name]['metrics']}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"results: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
