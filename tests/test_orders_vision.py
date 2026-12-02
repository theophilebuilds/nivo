"""Scanned restriction orders read by the vision model (core logic: rule extraction from the order). The model is
mocked: a recorded-style noisy answer (tests/fixtures/orders_vision_answer_90002.txt) is replayed on a small PDF
generated here; the zones come from a mini CSV (tests/fixtures/orders_vision_zones.csv)."""

import json
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.assistant import orders_vision as ov  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
ANSWER = (FIX / "orders_vision_answer_90002.txt").read_text()


@pytest.fixture()
def pdf_dir(tmp_path):
    """Two 2-page 'scanned' orders: page 1 with text, page 2 blank."""
    d = tmp_path / "pdf"
    d.mkdir()
    for aid in ("90001", "90002"):
        doc = pymupdf.open()
        p = doc.new_page()
        for i in range(40):
            p.insert_text((50, 60 + i * 18), f"ARTICLE {i} - Prelevements interdits entre 11h et 18h, arrete {aid}",
                          fontsize=11)
        doc.new_page()  # blank
        doc.save(d / f"arrete_{aid}.pdf")
    return d


@pytest.fixture()
def orders(pdf_dir):
    return ov.orders_in_scope("86", zones=("75_86_0012",), csv_path=FIX / "orders_vision_zones.csv", pdf_dir=pdf_dir)


class FakeModel:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, messages, **kw):
        self.calls.append((messages, kw))
        text = self.answers(messages) if callable(self.answers) else self.answers
        return {"model": "fake-vlm", "text": text, "prompt_tokens": 1000, "completion_tokens": 100, "latency_s": 0.1,
                "cost_usd": 0.0001}


@pytest.fixture()
def no_budget_log(monkeypatch):
    monkeypatch.setattr(ov, "spent_tokens", lambda: 0)


def test_scope_ordered_by_date(orders):
    assert [o.arrete_id for o in orders] == ["90001", "90002"]
    assert orders[1].pages == 2 and orders[1].csv_levels[("75_86_0012", "SOU")] == "alerte"


def test_render_cache_and_blank_skip(orders, tmp_path, monkeypatch, no_budget_log):
    png = ov.render_page(orders[1].path, 1)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert ov.ink_ratio(orders[1].path, 2) < ov.MIN_INK < ov.ink_ratio(orders[1].path, 1)
    fake = FakeModel(ANSWER)
    monkeypatch.setattr(ov, "_chat", fake)
    cache = tmp_path / "cache"
    reads = ov.read_order(orders[1], cache, triage=False, log=lambda *a: None)
    assert [r.status for r in reads] == ["read", "blank"]  # the blank page is never sent
    assert len(fake.calls) == 1
    msgs, kw = fake.calls[0]
    assert kw["temperature"] == 0 and "extra_body" not in kw  # no thinking switch for the VLM
    parts = msgs[-1]["content"]
    assert parts[0]["type"] == "text" and "75_86_0012" in parts[0]["text"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    # second run: the page is cached by its image hash, no second call
    reads2 = ov.read_order(orders[1], cache, triage=False, log=lambda *a: None)
    assert len(fake.calls) == 1 and reads2[0].obj == reads[0].obj
    assert (cache / "png" / "arrete_90002_p1.png").exists()
    # offline and not cached: no call, page reported missing
    reads3 = ov.read_order(orders[0], cache, offline=True, triage=False, log=lambda *a: None)
    assert reads3[0].status == "missing" and len(fake.calls) == 1


def test_triage_skips_communes_list(orders, tmp_path, monkeypatch, no_budget_log):
    fake = FakeModel(lambda m: '{"communes_list": true}' if "communes" in str(m[-1]["content"][0]["text"])
                     else ANSWER)
    monkeypatch.setattr(ov, "_chat", fake)
    reads = ov.read_order(orders[1], tmp_path, triage=True, log=lambda *a: None)
    assert reads[0].status == "communes_list" and len(fake.calls) == 1


def test_budget_cap_stops_before_calling(orders, tmp_path, monkeypatch):
    fake = FakeModel(ANSWER)
    monkeypatch.setattr(ov, "_chat", fake)
    monkeypatch.setattr(ov, "spent_tokens", lambda: 2_000_000)
    with pytest.raises(ov.VisionBudget):
        ov.read_order(orders[1], tmp_path, triage=False, log=lambda *a: None)
    assert fake.calls == []


def test_parse_noisy_answer():
    obj, err = ov.first_json({"answers": ["not json at all", ANSWER]})
    assert err is None and obj["page_kind"] == "table" and len(obj["rows"]) == 3
    assert ov.first_json({"answers": ["no json"]})[0] is None


def test_zone_mapping_by_name(orders):
    z = orders[1].zones
    assert ov.map_zone("La Vonne", z) == "75_86_0012"
    assert ov.map_zone("sous-bassin de la Vonne", z) == "75_86_0012"
    assert ov.map_zone("Le Clain amont", z) == "75_86_0031"
    assert ov.map_zone("La Dive du Sud (ou Dive de Couhé)", z) == "75_86_0014"
    assert ov.map_zone("La Gartempe", z) is None
    assert ov.map_zone("Clain", z) is None


def _p1(order):
    """Page 1 as read: headings only (a row whose article is null on page 2 takes the last one)."""
    return ov.PageRead(order, 1, "png/p1.png", "read", {"page_kind": "articles", "headings": ["ARTICLE 1", "ARTICLE 2"],
                                                         "order": {}, "zone_levels": [], "rows": []})


def _built(orders):
    obj, _ = ov.first_json({"answers": [ANSWER]})
    pr = ov.PageRead(orders[1], 2, "png/x.png", "read", obj)
    return ov.build_order(orders[1], [_p1(orders[1]), pr])


def test_rows_checked_and_codes_from_mapping(orders):
    rows, levels, rejected, header, notes = _built(orders)
    assert len(rows) == 2
    r1 = rows[0]
    assert r1.zone_codes == ["75_86_0012"]  # the model's "75_86_0099" is ignored: codes come from the name mapping
    assert r1.source.extraction_method == "vision" and r1.source.doc_type == "arrete_restriction"
    assert r1.source.doc_id == "90002" and r1.source.page == 2 and r1.source.article == "ARTICLE 2"
    assert str(r1.start_date) == "2022-05-16"
    r2 = rows[1]  # the 11h-18h ban: all zones, no level printed -> the levels this order states, noted
    assert r2.applies_to_all_zones and [(t.start, t.end) for t in r2.time_slots_forbidden] == [("11:00", "18:00")]
    assert r2.source.article == "ARTICLE 2"  # null on the row: the last heading of the earlier pages
    assert {lv.value for lv in r2.levels} == {"alerte_renforcee", "crise"}
    assert r2.rule_id in notes
    # the third row has a 10h-20h slot that is not in its transcription: rejected with the reason
    bad = [r for r in rejected if r["what"] == "rule_row"]
    assert len(bad) == 1 and "hour 10:00 (forbidden slot) is not in the transcription" in bad[0]["reason"]
    assert header["numero"]["value"] == "2022_DDT_SEB_002"


def test_levels_checked(orders):
    rows, levels, rejected, header, notes = _built(orders)
    assert {(x["zone_code"], x["level"]) for x in levels} == {("75_86_0012", "alerte_renforcee"),
                                                             ("75_86_0031", "alerte_renforcee"),
                                                             ("75_86_0014", "crise")}
    gart = [r for r in rejected if r["what"] == "zone_level"]
    assert len(gart) == 1 and "not in the order's zone list" in gart[0]["reason"]


def test_level_validation_rejects():
    o = ov.Order("1", "n", "2022-05-01", "2022-05-02", "c", "p", Path("p"),
                 [{"code": "75_86_0012", "nom": "Bassin du Clain - sous bassin de la Vonne", "types": ["SUP"]}])
    base = {"zone_name_in_text": "La Vonne", "resource": "SUP", "level_label_in_text": "Crise", "level": "crise",
            "from_date": None, "excerpt": "La Vonne | Crise"}
    assert ov.check_level(base, o, 1)[0]["level"] == "crise"
    assert "unknown level 'rouge'" in ov.check_level(dict(base, level="rouge"), o, 1)[1]
    assert any("unknown level label" in e for e in ov.check_level(dict(base, level_label_in_text="Coupure",
                                                                       level=None, excerpt="La Vonne Coupure"),
                                                                  o, 1)[1])
    assert any("does not match the label" in e for e in ov.check_level(dict(base, level="alerte"), o, 1)[1])
    assert any("not written in the transcription" in e
               for e in ov.check_level(dict(base, from_date="2022-05-16"), o, 1)[1])
    assert any("not in the transcription" in e for e in ov.check_level(dict(base, excerpt="La Vonne"), o, 1)[1])


def test_row_rejects_unknown_zone_and_level(orders):
    raw = json.loads(ANSWER[ANSWER.index("{"):ANSWER.rindex("}") + 1])["rows"][0]
    lv = []
    _, errs, _ = ov.check_row(dict(raw, zones=["La Gartempe"]), orders[1], 1, ["ARTICLE 2"], None, lv)
    assert any("'La Gartempe' is not in the order's zone list" in e for e in errs)
    _, errs, _ = ov.check_row(dict(raw, levels=["rouge"]), orders[1], 1, ["ARTICLE 2"], None, lv)
    assert any("levels" in e for e in errs)
    _, errs, _ = ov.check_row(dict(raw, article="ARTICLE 7"), orders[1], 1, ["ARTICLE 2"], None, lv)
    assert any("ARTICLE 7" in e for e in errs)


def test_double_read_keeps_agreeing_rows(orders):
    obj, _ = ov.first_json({"answers": [ANSWER]})
    second = {"rows": [obj["rows"][1]]}  # the second read only confirms the 11h-18h row
    pr = ov.PageRead(orders[1], 2, "x.png", "read", obj, reread=second)
    rows, _, rejected, _, _ = ov.build_order(orders[1], [_p1(orders[1]), pr])
    assert len(rows) == 1 and rows[0].time_slots_forbidden
    assert any(r["reason"] == "not confirmed by the second read" for r in rejected)


def test_level_disagreements_reported(orders):
    _, levels, _, _, _ = _built(orders)
    comp = {(c["zone_code"], c["resource"]): c for c in ov.compare_levels(orders[1], levels)}
    assert comp[("75_86_0031", "SUP")]["status"] == "agree"
    d = comp[("75_86_0014", "SUP")]
    assert d["status"] == "DISAGREE" and d["csv_level"] == "alerte_renforcee" and d["order_levels"] == ["crise"]
    assert d["stated"][0]["page"] == 2
    assert comp[("75_86_0012", "SUP")]["status"] == "missing_in_csv"
    assert comp[("75_86_0012", "SOU")]["status"] == "not_read_in_order"


def test_header_dates_vs_csv(orders):
    h = ov.check_header(orders[1], {"numero": {"value": "2022_DDT_SEB_002", "page": 1},
                                    "start": {"value": "2022-05-20", "page": 1},
                                    "end": {"value": "2022-06-19", "page": 5}})
    assert h["numero"] == "agree" and h["start"] == "agree" and h["end"].startswith("DIFFER")


def test_changes_between_two_orders(orders):
    obj, _ = ov.first_json({"answers": [ANSWER]})
    rows2, levels2, _, _, _ = ov.build_order(orders[1], [_p1(orders[1]), ov.PageRead(orders[1], 2, "x", "read", obj)])
    obj1 = json.loads(json.dumps(obj))
    obj1["zone_levels"][0].update(level_label_in_text="Alerte de printemps", level="alerte",
                                  excerpt="La Vonne | Alerte de printemps | à compter du lundi 16 mai 2022")
    obj1["rows"][0].update(measure="restreint", volume_reduction_pct=30, levels=["alerte"],
                           source_excerpt="Prélèvements à usage agricole en RIVIERE | La Vonne | Alerte | "
                                          "VHR -30 % à compter du lundi 16 mai 2022")
    rows1, levels1, _, _, _ = ov.build_order(orders[0], [_p1(orders[0]), ov.PageRead(orders[0], 2, "x", "read", obj1)])
    items = ov.compute_changes(orders, {"90001": rows1, "90002": rows2}, {"90001": levels1, "90002": levels2})
    key = {(i["zone_code"], i["resource"], i["use"]): i for i in items}
    lv = key[("75_86_0012", "SUP", "level")]
    assert lv["before"] == ["alerte"] and lv["after"] == ["alerte_renforcee"] and lv["date"] == "2022-05-20"
    assert lv["from_order"]["arrete_id"] == "90001" and lv["to_order"]["arrete_id"] == "90002"
    irr = key[("75_86_0012", "SUP", "irrigation_agricole")]
    assert {s["measure"] for s in irr["before"]} >= {"restreint"} and any(s["measure"] == "interdit"
                                                                           for s in irr["after"])
    assert all(c in [r.rule_id for r in rows1 + rows2] for c in irr["cites"])
    # nothing changes between an order and itself
    assert ov.compute_changes([orders[1], orders[1]], {"90002": rows2}, {"90002": levels2}) == []


def test_cli_refuses_without_vision_model(monkeypatch, capsys):
    monkeypatch.delenv("NEBIUS_MODEL_VISION", raising=False)
    monkeypatch.setattr(ov, "_chat", lambda *a, **k: pytest.fail("model called"))
    monkeypatch.setattr(ov, "run", lambda *a, **k: pytest.fail("run started"))
    assert ov.main(["86", "--trial"]) == 2
    assert "NEBIUS_MODEL_VISION" in capsys.readouterr().err
