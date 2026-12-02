import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run import article_key, parse_answer, score  # noqa: E402


def test_article_key_normalises():
    assert article_key("Article 2.1") == "2.1"
    assert article_key("article 2-1 :") == "2.1"
    assert article_key("Art. 12") == "12"
    assert article_key(None) is None


def test_parse_answer_with_fence():
    p = parse_answer('```json\n{"answer": "Oui", "allowed": "OUI", "article": "Article 2.1"}\n```')
    assert p["allowed"] == "oui" and p["article"] == "Article 2.1"


def test_parse_answer_garbage_is_unknown():
    assert parse_answer("pas de json")["allowed"] == "inconnu"


def test_score():
    rows = [
        {"expected": {"allowed": "oui", "article": "Article 2.1"},
         "predicted": {"allowed": "oui", "article": "article 2.1"}, "latency_s": 1.0, "cost_usd": 0.001},
        {"expected": {"allowed": "non", "article": "Article 5"},
         "predicted": {"allowed": "oui", "article": None}, "latency_s": 3.0, "cost_usd": 0.003},
    ]
    m = score(rows)
    assert m == {"n": 2, "accuracy": 0.5, "cited_article_rate": 0.5, "cost_per_1000_usd": 2.0, "mean_latency_s": 2.0}


def test_score_unknown_cost_and_empty():
    rows = [{"expected": {"allowed": "oui", "article": "Article 1"}, "predicted": {"allowed": "oui", "article": "Article 1"},
             "latency_s": 1.0, "cost_usd": None}]
    assert score(rows)["cost_per_1000_usd"] is None
    assert score([])["n"] == 0
