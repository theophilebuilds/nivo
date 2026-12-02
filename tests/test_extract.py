"""Rule extraction from the order (core logic): the checks that decide whether a model-written row is kept.
No model call: a recorded answer of the extraction model is replayed (tests/fixtures/extract_29769_p25.json)."""

import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.assistant.extract import (Chunk, article_in, clean_excerpt, date_in, excerpt_in_page, hour_in,  # noqa: E402
                                   parse_json_answer, pct_in, validate_answer, validate_row)

FIXTURE = Path(__file__).parent / "fixtures" / "extract_29769_p25.json"


@pytest.fixture(scope="module")
def recorded():
    d = json.loads(FIXTURE.read_text())
    return Chunk(**d["chunk"]), d["answer"]


@pytest.fixture()
def chunk(recorded):
    return recorded[0]


def good_row():
    """A flat row as the model writes it, true to page 25 (Annexe 3, 'Arrosage des pelouses' in Alerte)."""
    return {
        "article": "Annexe 3",
        "source_excerpt": "Arrosage des pelouses, ¦ Interdit entre 11h et 18h",
        "zone_codes": [], "applies_to_all_zones": True, "zone_text": None, "resource_types": [],
        "levels": ["alerte"], "water_use": "arrosage_jardins_espaces_verts",
        "use_text": "Arrosage des pelouses, massifs fleuris", "user_types": [],
        "measure": "interdit", "measure_text": "Interdit entre 11h et 18h",
        "volume_reduction_pct": None, "time_slots_allowed": [],
        "time_slots_forbidden": [{"start": "11:00", "end": "18:00"}],
        "days_rule": None, "period_text": None, "start_date": None, "end_date": None, "exceptions": None,
    }


def test_valid_row_passes(chunk):
    row, errs = validate_row(good_row(), chunk)
    assert errs == []
    assert row.source.page == 25 and row.source.doc_id == "29769" and row.source.pdf.endswith("cadre_29769.pdf")
    assert row.source.source_excerpt == "Arrosage des pelouses, … Interdit entre 11h et 18h"


def test_excerpt_not_on_page_is_rejected(chunk):
    r = good_row()
    r["source_excerpt"] = "Arrosage des pelouses interdit toute la journée en alerte"
    row, errs = validate_row(r, chunk)
    assert row is None and any("not verbatim" in e for e in errs)


def test_reworded_cell_is_rejected(chunk):
    r = good_row()
    r["source_excerpt"] = "Arrosage des pelouses, ¦ Interdit de 11h à 18h"
    assert validate_row(r, chunk)[0] is None


@pytest.mark.parametrize("field,value,needle", [
    ("zone_codes", ["75_86_0009"], "zone"),            # a Clain zone, not a zone of this Dive du Nord order
    ("zone_codes", ["75_79_0001"], "zone_codes"),      # not a Vienne code at all (schema)
    ("levels", ["orange"], "levels"),
    ("levels", [], "levels"),
    ("article", "", "article"),
    ("article", "Article 9", "article"),               # not named on page 25 nor in the headings before it
    ("water_use", "arrosage", "water_use"),
])
def test_wrong_zone_level_article_is_rejected(chunk, field, value, needle):
    r = good_row()
    r[field] = value
    if field == "zone_codes":
        r["applies_to_all_zones"] = False
    row, errs = validate_row(r, chunk)
    assert row is None and any(needle in e for e in errs), errs


def test_missing_article_is_rejected(chunk):
    r = good_row()
    del r["article"]
    row, errs = validate_row(r, chunk)
    assert row is None and any("article" in e for e in errs)


def test_zone_convention(chunk):
    r = good_row()
    r["applies_to_all_zones"] = False          # no zone given and not all zones
    assert validate_row(r, chunk)[0] is None
    r = good_row()
    r["zone_codes"] = ["75_86_0016"]           # all zones flag with a list
    assert validate_row(r, chunk)[0] is None
    r["applies_to_all_zones"] = False          # a zone of this order
    assert validate_row(r, chunk)[0] is not None


def test_reduction_not_in_excerpt_is_rejected(chunk):
    r = good_row()
    r["volume_reduction_pct"] = 30
    row, errs = validate_row(r, chunk)
    assert row is None and any("volume_reduction_pct" in e for e in errs)


def test_time_slot_not_in_excerpt_is_rejected(chunk):
    r = good_row()
    r["time_slots_forbidden"] = [{"start": "08:00", "end": "20:00"}]
    row, errs = validate_row(r, chunk)
    assert row is None and any("08:00" in e for e in errs)


def test_wrong_page_in_source_is_rejected(chunk):
    r = good_row()
    r["source"] = {"doc_type": "arrete_cadre", "doc_id": "29769", "doc_numero": chunk.doc_numero, "pdf": chunk.pdf,
                   "page": 24, "article": r.pop("article"), "source_excerpt": r.pop("source_excerpt")}
    row, errs = validate_row(r, chunk)
    assert row is None and any("source.page" in e for e in errs)


def test_recorded_answer_replays(recorded):
    """The recorded answer for page 25: every kept row passes, the one with hours missing from its excerpt does not."""
    chunk, answer = recorded
    ok, bad, perr = validate_answer(answer, chunk)
    assert perr is None
    assert len(ok) == 16 and len(bad) == 1
    assert any("11:00" in e for e in bad[0][1])
    potagers = [r for r in ok if r.use_text.startswith("Arrosage des jardins potagers")]
    assert potagers and {l.value for l in potagers[0].levels} == {"alerte", "alerte_renforcee", "crise"}
    assert [(t.start, t.end) for t in potagers[0].time_slots_forbidden] == [("11:00", "18:00")]


def test_parse_fenced_and_noisy_answers():
    assert parse_json_answer('```json\n{"rows": []}\n```') == {"rows": []}
    assert parse_json_answer('Voici les règles :\n```\n{"rows": [{"a": 1}]}\n```\nFin.') == {"rows": [{"a": 1}]}
    assert parse_json_answer('<think>page 3...</think>\nSure! {"rows": [{"a": "x}"}]} trailing') == {"rows": [{"a": "x}"}]}
    with pytest.raises(ValueError):
        parse_json_answer("no json here")
    with pytest.raises(ValueError):
        parse_json_answer(None)


def test_verbatim_tolerates_only_decoder_gaps_and_spacing():
    page = "ARTICLE 4 � Mesures de restriction\nSous�bassin CLAIN  AMONT\nRéduction de 30 % (VHR -30 %)"
    assert excerpt_in_page("ARTICLE 4 – Mesures de restriction", page)
    assert excerpt_in_page("Sous-bassin CLAIN AMONT", page)
    assert excerpt_in_page("Sous�bassin CLAIN AMONT Réduction de 30 %", page)
    assert not excerpt_in_page("Sous-bassin CLAIN AVAL", page)
    assert not excerpt_in_page("Réduction de 50 % (VHR -30 %)", page)
    assert not excerpt_in_page("30 %", page)                          # too short to back a row
    assert clean_excerpt("@33-147 Arrosage des jardins ¦ @220-501 Interdit") == "Arrosage des jardins … Interdit"


def test_value_finders():
    assert pct_in("réduit de 30 % (VHR -30 %)", 30) and pct_in("VHR -50%", 50)
    assert not pct_in("réduit de 30 %", 3) and not pct_in("130 %", 30)
    assert hour_in("Interdit entre 11h et 18h", "11:00") and hour_in("de 8 h à 20 h", "08:00")
    assert hour_in("débute chaque jeudi à 8H00", "08:00") and hour_in("entre 20h et 8h", "20:00")
    assert not hour_in("Interdit entre 11h et 18h", "10:00") and not hour_in("110 m3", "11:00")
    assert date_in("du 1er avril 2022 au 31 octobre 2022", date(2022, 4, 1))
    assert date_in("à compter du 15/06/2022", date(2022, 6, 15))
    assert not date_in("du 1er avril au 3ème dimanche de juin", date(2022, 4, 1))


def test_article_finder():
    page = "4.1.1 ‒ Usages irrigation agricole\nARTICLE 5 � Prise et levée\nANNEXE 3 à l’arrêté cadre"
    assert article_in("Article 4.1.1", page, [])
    assert article_in("4.1.1", page, [])
    assert article_in("Article 5", page, [])
    assert article_in("Annexe 3", page, [])
    assert article_in("Annexe 2", "", ["Annexe 2 à l’arrêté cadre du bassin du Clain"])
    assert not article_in("Article 6", page, [])
    assert not article_in("1. CHARENTE-AMONT", page, [])
    assert not article_in("", page, [])


def test_rows_in_output_file_are_valid():
    """If the full run has been made: every stored row validates against RulesTable and, when the PDFs are here,
    passes again every check against the page it cites (no model call)."""
    from src.assistant.extract import build_chunks
    from src.assistant.schema import RulesTable
    root = Path(__file__).resolve().parents[1]
    p = root / "data" / "rules" / "rules_86.json"
    if not p.exists():
        pytest.skip("data/rules/rules_86.json not built")
    t = RulesTable.model_validate(json.loads(p.read_text()))
    assert t.rows and len({r.rule_id for r in t.rows}) == len(t.rows)
    if not (root / "data" / "vigieau" / "pdf" / "86" / "cadre_29769.pdf").exists():
        return
    chunks = {(c.doc_id, c.page): c for c in build_chunks("86")[2]}
    for r in t.rows:
        row, errs = validate_row(r.model_dump(mode="json"), chunks[(r.source.doc_id, r.source.page)])
        assert not errs, (r.rule_id, errs)
