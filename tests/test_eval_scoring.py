"""Eval scoring (eval/run.py): article normalisation, accuracy, cited-article rate, cost, skipped model. No model call."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run import (article_hit, article_key, load_questions, results_table, run_model, score,  # noqa: E402
                 to_row)


def test_article_key_normalises():
    assert article_key("Annexe 2") == ("annexe", "2")
    assert article_key("annexe II") == ("annexe", "2")
    assert article_key("Annexe IV de l'arrêté") == ("annexe", "4")
    assert article_key("Article 4.1.1") == ("article", "4.1.1")
    assert article_key("art. 4.1.1") == ("article", "4.1.1")
    assert article_key("article 4-1-1 :") == ("article", "4.1.1")
    assert article_key("Article 1er") == ("article", "1")
    assert article_key("ARTICLE 6") == ("article", "6")
    assert article_key(None) is None
    assert article_key("voir le tableau") is None


def test_article_hit():
    assert article_hit("Annexe 2", ["annexe II"])
    assert article_hit("Article 4.1.1", ["Annexe 3", "art. 4.1.1"])
    assert article_hit("Article 4.1", ["Article 4.1.1"])          # a cited sub-article counts
    assert not article_hit("Article 4.1.1", ["Article 4.1"])      # a broader article does not
    assert not article_hit("Annexe 2", ["Article 2"])             # annex 2 is not article 2
    assert not article_hit("Annexe 3", [])
    assert not article_hit(None, ["Annexe 3"])


def _row(exp, got, exp_art=None, cited=(), called=True, cost=0.001, lat=1000, tok=500, check="ok"):
    return {"expected": {"allowed": exp, "article": exp_art},
            "predicted": {"allowed": got, "cited_articles": list(cited)},
            "model_called": called, "cost_usd": cost if called else None, "latency_ms": lat,
            "tokens": {"total": tok if called else 0}, "citation_check": check if called else "not_applicable"}


def test_score_accuracy_cited_cost_latency():
    rows = [
        _row("oui", "oui", "Annexe 3", ["annexe III"], cost=0.002, lat=2000, tok=1000),
        _row("non", "sous_conditions", "Annexe 2", ["Annexe 3"], cost=0.004, lat=4000, tok=3000, check="failed"),
        _row("oui", "oui", None, called=False, lat=10),        # no order in force: no model call, costs 0
        _row("inconnu", "inconnu", None, cost=0.0, lat=3000, tok=2000),
    ]
    m = score(rows)
    assert m["n"] == 4 and m["accuracy"] == 0.75
    assert m["n_with_article"] == 2 and m["cited_article_rate"] == 0.5
    assert m["model_calls"] == 3 and m["no_model_call"] == 1
    assert m["citation_check_failed"] == 1
    assert m["cost_per_1000_usd"] == 1.5                     # (0.002 + 0.004 + 0 + 0) / 4 * 1000
    assert m["mean_tokens_per_question"] == 1500.0 and m["mean_tokens_per_model_call"] == 2000.0
    assert m["mean_latency_ms_model_calls"] == 3000 and m["mean_latency_ms_all"] == 2252


def test_score_unknown_cost_and_empty():
    m = score([_row("oui", "oui", cost=None), _row("oui", "oui", called=False)])
    assert m["cost_per_1000_usd"] is None and m["cost_unknown"] is True
    assert m["mean_tokens_per_question"] == 250.0
    # only deterministic answers: cost is known (zero), latency over model calls is None
    m = score([_row("oui", "oui", called=False)])
    assert m["cost_per_1000_usd"] == 0.0 and m["mean_latency_ms_model_calls"] is None
    assert score([])["n"] == 0
    assert "unknown" in results_table({"nebius": {"metrics": score([_row("oui", "oui", cost=None)]),
                                                  "skipped": None}})


Q = {"id": "t1", "question": "Puis-je irriguer ?", "profile_id": "p", "parcel_id": "x", "day": "2022-07-20",
     "expected": {"allowed": "non", "article": "Annexe 2"}}


def test_skipped_model_missing_key():
    called = []
    r = run_model("baseline", [Q], answer_fn=lambda *a, **k: called.append(1),
                  missing_fn=lambda name: ["BASELINE_API_KEY"])
    assert r == {"rows": [], "skipped": "BASELINE_API_KEY missing in .env"} and not called
    table = results_table({"baseline": {"metrics": score([]), "skipped": r["skipped"]}})
    assert "Claude baseline | skipped: BASELINE_API_KEY missing in .env" in table


def test_model_unavailable_mid_run_is_skipped():
    from src.assistant.answer import ModelUnavailable

    def boom(*a, **k):
        raise ModelUnavailable("Nebius token budget reached")
    r = run_model("nebius", [Q], answer_fn=boom, missing_fn=lambda name: [])
    assert r["rows"] == [] and "budget" in r["skipped"]


def test_to_row_reads_answer_output():
    res = {"allowed": "non", "answer": "Non (annexe II de l'arrêté).", "model_articles": ["Annexe 2"],
           "citations": [{"rule_id": "r1", "article": "Annexe 2", "doc_numero": "n", "page": 35, "excerpt": "e"}],
           "status": "answered", "model": "m", "citation_check": "ok", "citation_problems": [],
           "tokens": {"prompt": 10, "completion": 5, "total": 15}, "cost_usd": None, "latency_ms": 1200,
           "in_force_today": {"level": "crise"}, "zone": {"code": "75_86_0012"}}
    row = to_row(Q, res)
    assert row["model_called"] and row["expected_article_in_rows"] is True
    assert row["predicted"]["cited_articles"] == ["annexe 2"]
    assert score([row])["cited_article_rate"] == 1.0 and score([row])["accuracy"] == 1.0


def test_load_questions_drafts_until_validated(tmp_path):
    p = tmp_path / "q.jsonl"
    p.write_text("\n".join(json.dumps(q) for q in [
        {"id": "a", "status": "DRAFT", "expected": {"allowed": "oui"}},
        {"id": "b", "status": "EXAMPLE", "expected": {"allowed": "oui"}}]))
    qs, note = load_questions(p)
    assert [q["id"] for q in qs] == ["a"] and "no question is VALIDATED" in note
    p.write_text(p.read_text() + "\n" + json.dumps({"id": "c", "status": "VALIDATED", "expected": {"allowed": "non"}}))
    assert [q["id"] for q in load_questions(p)[0]] == ["c"]
    assert [q["id"] for q in load_questions(p, include_drafts=True)[0]] == ["c", "a"]


def test_questions_file_is_well_formed():
    qs = [json.loads(l) for l in (Path(__file__).resolve().parents[1] / "eval" / "questions.jsonl").read_text()
          .splitlines() if l.strip()]
    assert len(qs) == 40 and len({q["id"] for q in qs}) == 40
    for q in qs:
        e = q["expected"]
        assert e["allowed"] in ("oui", "non", "sous_conditions", "inconnu")
        assert (e["article"] is None) == (e["allowed"] == "inconnu" or e["level_in_force"] == "aucune"), q["id"]
        assert e["source_excerpt"] is None or len(e["source_excerpt"]) <= 200
