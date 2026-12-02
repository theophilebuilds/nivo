"""Measures step (a) of the advisor (src/assistant/advisor.py, understanding) against two keyword scripts.

    python eval/understanding.py            # runs the model on the questions not cached yet (resumes after an error)
    python eval/understanding.py --reuse    # rebuilds the report from the cached replies (no model call)
    python eval/understanding.py --fresh    # ignores the cached replies

Questions: eval/understanding.jsonl (written by the builder, DRAFT labels) and eval/understanding_heldout.jsonl
(written by the person, never seen when the prompt was written; reported separately). Lines starting with '#' are
comments. On each question:
- keyword script: `answer.detect_use` (the script the product used before the advisor);
- keyword script+: the same script given the vocabulary of the model's prompt (every example word of
  advisor.UNDERSTAND_SYSTEM as a keyword, whole words only, tried first), so the comparison measures understanding,
  not a word list;
- advisor step (a), Nebius: one call per question, with the question's profile and day, no conversation.
Water-use accuracy for all three, user type / resource / site for the model, the clarification rate on the ambiguous
questions and on the clear ones, tokens and latency -> docs/understanding_results.md. Raw replies are cached in
data/eval/understanding_raw.json (git-ignored). Stops before 150,000 Nebius tokens.
"""

import argparse
import json
import re
import statistics
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import llm  # noqa: E402
from src.assistant import advisor as AD  # noqa: E402
from src.assistant import answer as A  # noqa: E402
from src.assistant import context as C  # noqa: E402

QUESTIONS = ROOT / "eval" / "understanding.jsonl"
HELDOUT = ROOT / "eval" / "understanding_heldout.jsonl"
CACHE = ROOT / "data" / "eval" / "understanding_raw.json"
REPORT = ROOT / "docs" / "understanding_results.md"
TOKEN_CAP = 150_000

# Script+: every example word of the model's prompt (advisor.UNDERSTAND_SYSTEM, list of uses), normalised like
# answer._norm, tried in this order before the original keyword list. Nothing here comes from the test questions.
PROMPT_VOCABULARY = [
    ("autre", ["plan d eau", "etang", "reserve", "brumis", "creuser un forage", "ceder du volume", "ceder",
               "travaux en riviere"]),
    ("nettoyage_voiries_facades", ["grande eau", "facade", "toiture", "cours", "sols", "batiment"]),
    ("industrie", ["process industriel", "refroidissement", "nettoyage des lignes", "cuves de production"]),
    ("lavage_vehicules", ["vehicule", "camion", "tracteur", "engin"]),
    ("prelevement_agricole_autre", ["pulverisateur"]),
    ("micro_irrigation", ["goutte a goutte", "micro aspersion"]),
    ("golfs_terrains_sport", ["green", "fairway", "depart", "terrain de sport", "terrains de sport"]),
    ("arrosage_jardins_espaces_verts", ["pelouse", "massif", "potager", "espaces verts"]),
    ("remplissage_piscines", ["piscine"]),
    ("fontaines", ["fontaine"]),
    ("eau_potable", ["eau potable"]),
    ("irrigation_agricole", ["enrouleur", "pivot", "rampe", "aspersion", "irrigu"]),
    ("abreuvement", ["faire boire", "boire"]),
]


def load(path):
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def _save(model_out, used, name):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"model": name, "tokens": used, "replies": model_out}, ensure_ascii=False, indent=1,
                                default=str))


def run_model(qs, model, fresh=False):
    """One step-(a) call per question; replies are saved after each call and reused on a re-run (resume after a
    provider error) unless --fresh. Provider overloaded: waits and retries, then stops (re-run to resume)."""
    if llm.missing(model):
        sys.exit(f"model {model!r} is not configured: set {', '.join(llm.missing(model))} in .env")
    cached = {} if fresh or not CACHE.exists() else json.loads(CACHE.read_text())
    out, used = cached.get("replies", {}), cached.get("tokens", 0)
    name = cached.get("model") or model
    for q in qs:
        if q["id"] in out:
            continue
        if used >= TOKEN_CAP:
            print(f"stopped at {used} tokens (cap {TOKEN_CAP}) before {q['id']}")
            break
        profile, _ = C.get_parcel(q["profile_id"], None)
        for wait in (20, 60, None):
            try:
                r = AD.understand(q["question"], profile, date.fromisoformat(q["day"]), model=model)
                break
            except AD.ModelBusy as e:
                if wait is None:
                    _save(out, used, name)
                    sys.exit(f"{q['id']}: provider still failing ({e}); re-run to resume")
                print(f"{q['id']}: {e}; retrying in {wait} s")
                time.sleep(wait)
        used += r["tokens"]["total"]
        name = r["model"] or name
        out[q["id"]] = {"raw": r["raw"], "understanding": r["understanding"], "tokens": r["tokens"],
                        "model": r["model"]}
        _save(out, used, name)
        u = r["understanding"]
        print(f"{q['id']} {u['water_use']!s:32} ask={u['needs_clarification']!s:5} {r['tokens']['total']:5} tok "
              f"{r['tokens']['latency_ms']:5} ms")
    return out, used, name


STEMS = {"brumis", "irrigu"}  # word beginnings (brumiser, brumisation; irriguer, irrigation…)


def _kw_re(kw):
    """Whole words only ("cours" must not match "parcours"); a plural s/x is allowed; a stem matches a word start."""
    k = re.escape(kw)
    return re.compile(rf"(?<![a-z0-9]){k}[a-z]*" if kw in STEMS else rf"(?<![a-z0-9]){k}(?:s|x)?(?![a-z0-9])")


PROMPT_VOCABULARY_RE = [(use, [_kw_re(kw) for kw in kws], kws) for use, kws in PROMPT_VOCABULARY]


def detect_use_plus(question):
    q = A._norm(question)
    for use, pats, kws in PROMPT_VOCABULARY_RE:
        for pat, kw in zip(pats, kws):
            if pat.search(q):
                return use, kw
    return A.detect_use(question)


def run_scripts(qs):
    out = {}
    for q in qs:
        t0 = time.perf_counter()
        use, kw = A.detect_use(q["question"])
        t1 = time.perf_counter()
        use_p, kw_p = detect_use_plus(q["question"])
        out[q["id"]] = {"water_use": use, "keyword": kw, "latency_ms": (t1 - t0) * 1000,
                        "plus": use_p, "plus_keyword": kw_p, "plus_latency_ms": (time.perf_counter() - t1) * 1000}
    return out


def _pct(n, d):
    return f"{n}/{d} ({round(100 * n / d)} %)" if d else "—"


def score(qs, model_out, script_out):
    keys = ("use_script", "use_plus", "use_model", "ut_script", "ut_model", "res_model", "site_model", "ask_amb",
            "ask_clear")
    s, rows = {k: [0, 0] for k in keys}, []

    def add(k, good):
        s[k][0] += int(good)
        s[k][1] += 1

    for q in qs:
        m = model_out.get(q["id"])
        if not m:
            continue
        e = q["expected"]
        u, raw = m["understanding"], m["raw"] or {}
        profile, _ = C.get_parcel(q["profile_id"], None)
        sc = script_out[q["id"]]
        add("use_script", sc["water_use"] in e["water_use"])
        add("use_plus", sc["plus"] in e["water_use"])
        add("use_model", u["water_use"] in e["water_use"])
        add("ut_script", profile.get("user_type") in e["user_type"])
        add("ut_model", u["user_type"] in e["user_type"])
        model_res = raw.get("resource") if raw.get("resource") in AD.RESOURCES else None
        add("res_model", model_res in e["resource"])
        if not u["needs_clarification"]:
            add("site_model", u["site_id"] == q["parcel_id"] or (e["needs_clarification"] is None))
        if e["needs_clarification"] is True:
            add("ask_amb", u["needs_clarification"])
        elif e["needs_clarification"] is False:
            add("ask_clear", u["needs_clarification"])
        rows.append((q, sc, u, model_res, m))
    return s, rows


def table(s, rows, model_out, script_out):
    f = lambda k: _pct(*s[k])  # noqa: E731
    toks = [model_out[q["id"]]["tokens"] for q, *_ in rows]
    lat = [t["latency_ms"] for t in toks]
    tot_p, tot_c = sum(t["prompt"] for t in toks), sum(t["completion"] for t in toks)
    sl = [script_out[q["id"]]["latency_ms"] for q, *_ in rows]
    spl = [script_out[q["id"]]["plus_latency_ms"] for q, *_ in rows]
    if not rows:
        return ["No question run."]
    return [
        "| Measure | Keyword script | Keyword script+ (prompt vocabulary) | Nebius model (step a) |",
        "|---|---|---|---|",
        f"| Water use, {s['use_model'][1]} questions | {f('use_script')} | {f('use_plus')} | {f('use_model')} |",
        f"| User type | {f('ut_script')} (profile default) | same as script | {f('ut_model')} |",
        f"| Resource read from the text (SUP / SOU / none) | not read | not read | {f('res_model')} |",
        f"| Site picked, when no question asked | needs the parcel from the UI | same | {f('site_model')} |",
        f"| Asks a clarification on the ambiguous ones | never | never | {f('ask_amb')} |",
        f"| Asks a clarification on the clear ones (unneeded) | never | never | {f('ask_clear')} |",
        f"| Tokens | 0 | 0 | {tot_p + tot_c:,} ({tot_p:,} in, {tot_c:,} out), "
        f"{round((tot_p + tot_c) / max(len(toks), 1))} per question |",
        f"| Latency, mean / p95 | {statistics.mean(sl):.3f} ms | {statistics.mean(spl):.3f} ms | "
        f"{statistics.mean(lat):.0f} ms / {sorted(lat)[int(0.95 * (len(lat) - 1))]:.0f} ms |",
    ]


def per_question(rows):
    L = ["| id | question | expected use | script | script+ | model | model asked | site / resource read |",
         "|---|---|---|---|---|---|---|---|"]
    for q, sc, u, res, m in rows:
        e = q["expected"]
        mark = lambda v: ("ok" if v in e["water_use"] else "**wrong**")  # noqa: E731
        ask = ("yes: " + (u["clarification_question"] or "")) if u["needs_clarification"] else "no"
        exp_ask = {True: " (expected)", False: " (**unneeded**)" if u["needs_clarification"] else "", None: ""}[
            e["needs_clarification"]]
        if e["needs_clarification"] is True and not u["needs_clarification"]:
            exp_ask = " (**expected a question**)"
        L.append(f"| {q['id']} | {q['question'].replace('|', '/')} | {' / '.join(e['water_use'])} | "
                 f"{sc['water_use']} ({mark(sc['water_use'])}) | {sc['plus']} ({mark(sc['plus'])}) | "
                 f"{u['water_use']} ({mark(u['water_use'])}) | {ask.replace('|', '/')}{exp_ask} | "
                 f"{u['site_id'] or '—'} / {res or '—'} |")
    return L


def report(qs, held, model_out, script_out, model_name):
    s, rows = score(qs, model_out, script_out)
    s40, rows40 = score([q for q in qs if q["id"].startswith("q")], model_out, script_out)
    s12, rows12 = score([q for q in qs if q["id"].startswith("n")], model_out, script_out)
    sh, rowsh = score(held, model_out, script_out)
    not_run = [q["id"] for q in held if q["id"] not in model_out]
    n_amb = sum(q["expected"]["needs_clarification"] is True for q in qs)
    L = [
        "# Understanding: Nebius model vs keyword scripts",
        "",
        f"**Conclusion.** On the 40 eval questions the keyword script given the prompt's vocabulary (script+) is close "
        f"to the model: {_pct(*s40['use_plus'])} against {_pct(*s40['use_model'])}. The model's real edge is on new "
        f"wording, the 12 new questions written as a business owner would (not taken from the eval): script+ {_pct(*s12['use_plus'])}, model "
        f"{_pct(*s12['use_model'])}; and it is the only one that asks back when a question is ambiguous "
        f"({_pct(*s['ask_amb'])} of the ambiguous ones). This is still not an independent measurement: the builder "
        "wrote the prompt, the 12 new questions and the labels. It becomes one when the person writes the held-out "
        "questions (`eval/understanding_heldout.jsonl`).",
        "",
        "> **Read this first: this measurement is not independent.** The model's prompt (`UNDERSTAND_SYSTEM` in "
        "`src/assistant/advisor.py`) was written by the builder with these test questions in view: its examples of "
        "each use (plan d'eau, étang, réserve, brumiser, creuser un forage, céder du volume, remplir le pulvérisateur, "
        "camions, tracteurs, nettoyer à grande eau des bâtiments…) are the cases the plain keyword script gets wrong, "
        "and the rule on cleaning an industrial site was added after the dairy question failed. The builder also wrote "
        "the 12 new questions and every label (DRAFT), and only "
        f"{n_amb} questions are labelled ambiguous. To make the comparison measure understanding rather than a word "
        "list, the **keyword script+** column gives the script the same vocabulary as the prompt. The only independent "
        "score is the **held-out** section below: questions the person writes in "
        "`eval/understanding_heldout.jsonl`, never seen when the prompt was written.",
        "",
        f"Generated by `python eval/understanding.py` on {datetime.now():%Y-%m-%d %H:%M}. Model: `{model_name}` on "
        "Nebius Token Factory, temperature 0, one call per question, no conversation history. The model replies were "
        "produced with the prompt as it was before the round-2 changes (out-of-scope intent added since); "
        "`--reuse` rebuilds this page from them without any model call.",
        "",
        "- Keyword script: `src.assistant.answer.detect_use` (first keyword that matches). It reads the water use only; "
        "the user type is the profile's default; the resource is not read (the script needs the parcel picked in the "
        "UI).",
        "- Keyword script+: the same, with every example word of the model's prompt tried first, whole words only "
        "(a plural s/x allowed; `PROMPT_VOCABULARY` in `eval/understanding.py`).",
        "- Labels accept more than one value where the orders allow it; `needs_clarification` is true (a question is "
        "expected), false (none expected) or either.",
        "",
        f"## Builder's set ({len(rows)} questions, DRAFT labels)",
        "",
        *table(s, rows, model_out, script_out),
        "",
        f"Water use on the 40 eval questions: script {_pct(*s40['use_script'])}, script+ {_pct(*s40['use_plus'])}, "
        f"model {_pct(*s40['use_model'])}. On the 12 new questions: script {_pct(*s12['use_script'])}, script+ "
        f"{_pct(*s12['use_plus'])}, model {_pct(*s12['use_model'])}.",
        "",
        "When the model asks about the use itself it leaves `water_use` empty, which is counted wrong: "
        + (", ".join(q["id"] for q, _, u, _, _ in rows if u["needs_clarification"] and not u["water_use"]) or "none")
        + ". The scripts never ask: on an ambiguous question they answer with whatever keyword matched first.",
        "",
        "Cost: Nebius prices for this model are not filled in `eval/prices.json` yet, so cost is reported as tokens.",
        "",
        "## Held-out set (written by the person)",
        "",
    ]
    if not held:
        L += ["**No held-out question yet.** `eval/understanding_heldout.jsonl` is waiting for 10 to 15 questions "
              "written by the person, in their own words, with their labels (format in the file's first lines). Then "
              "run `python eval/understanding.py` (it calls the model only on the questions not cached yet)."]
    else:
        L += [f"{len(held)} questions" + (f"; not run yet: {', '.join(not_run)}" if not_run else "") + ".", "",
              *table(sh, rowsh, model_out, script_out), "", *per_question(rowsh)]
    L += ["", "## Per question (builder's set)", "", *per_question(rows), "",
          "Raw replies: `data/eval/understanding_raw.json` (git-ignored).", ""]
    REPORT.write_text("\n".join(L))
    print(f"wrote {REPORT.relative_to(ROOT)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true", help="rebuild the report from data/eval/understanding_raw.json")
    ap.add_argument("--model", default="nebius")
    ap.add_argument("--fresh", action="store_true", help="ignore the cached replies and call the model on every question")
    args = ap.parse_args()
    qs, held = load(QUESTIONS), load(HELDOUT)
    if args.reuse:
        cache = json.loads(CACHE.read_text())
        model_out, name = cache["replies"], cache.get("model")
    else:
        model_out, used, name = run_model(qs + held, args.model, fresh=args.fresh)
    report(qs, held, model_out, run_scripts(qs + held), name)


if __name__ == "__main__":
    main()
