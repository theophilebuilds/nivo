"""Framework-order thresholds (Vienne 86): every value is in the text of the cited page, levels are ordered."""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.regles.seuils import PDF_DIR, PdfText, build, parse_value  # noqa: E402

PDFS = PDF_DIR / "86"
pytestmark = pytest.mark.skipif(not (PDFS / "cadre_29769.pdf").exists(), reason="framework-order PDFs not downloaded")

ORDER = {"vigilance": 0, "alerte": 1, "alerte_renforcee": 2, "crise": 3}
# Two levels sharing one value, exactly as written in the order (Clain, Annexe 2, p. 47: DSA 15 l/s, DSAR 15 l/s).
EQUAL_AS_WRITTEN = {("débit du lavoir des Roches Prémaries donnant naissance au ruisseau des Dames", "DSA", "DSAR")}


@pytest.fixture(scope="module")
def table():
    df, info = build("86")
    return df, info


@pytest.fixture(scope="module")
def docs():
    cache = {}

    def get(cadre_id):
        if cadre_id not in cache:
            cache[cadre_id] = PdfText(PDFS / f"cadre_{cadre_id}.pdf")
        return cache[cadre_id]
    return get


def test_decoder_reads_a_pdf_without_text_layer():
    # cadre_29769 has no ToUnicode map: pymupdf alone returns control codes. Title line of page 1, decoded:
    doc = PdfText(PDFS / "cadre_29769.pdf")
    assert "ARRÊTÉ CADRE INTERDÉPARTEMENTAL n°2022_DDT_163 en date du 30 mars 2022" in doc.lines(1)
    assert "\x01" not in doc.text(23)


def test_table_is_not_empty(table):
    df, _ = table
    assert len(df) > 100
    assert set(df.level) <= set(ORDER)
    assert set(df.indicator_kind) <= {"piezo", "flow", "other"}
    assert set(df.match_method) <= {"code_in_text", "name", "commune", "none"}


def test_every_threshold_is_verbatim_on_its_page(table, docs):
    df, info = table
    for r in df.itertuples():
        src = info["duplicates"].get(r.cadre_id, r.cadre_id)
        page_text = docs(src).text(int(r.page))
        assert r.threshold_text in page_text, (r.cadre_id, r.page, r.threshold_text)
        assert r.source_excerpt in page_text, (r.cadre_id, r.page, r.source_excerpt)
        assert r.threshold_text in r.source_excerpt
        assert "�" not in r.threshold_text
        assert parse_value(r.threshold_text) == r.threshold_value


def test_levels_are_ordered_per_station(table):
    """Low-water indicators: a more severe level has a lower threshold (flows, depths given as negative numbers and
    levels in m NGF all go down). Equal values only where the order writes them equal."""
    df, _ = table

    def season(r):
        p = r.period
        if p.startswith("printemps") or re.match(r"du \d\d/\d\d", p) or r.level_label_in_text.endswith("Printemps"):
            return "spring"
        if p.startswith("été") or p.startswith("étiage"):
            return "summer"
        return p
    rows = df.drop_duplicates(["cadre_id", "station_name_in_text", "role", "period", "unit", "level_label_in_text",
                               "threshold_text"])
    rows = rows.assign(season=[season(r) for r in rows.itertuples()])
    checked = 0
    for key, g in rows.groupby(["cadre_id", "station_name_in_text", "role", "season", "unit"]):
        for a in g.itertuples():
            for b in g.itertuples():
                if ORDER[a.level] >= ORDER[b.level]:
                    continue
                checked += 1
                if a.threshold_value == b.threshold_value:
                    assert (a.station_name_in_text, a.level_label_in_text, b.level_label_in_text) in EQUAL_AS_WRITTEN, \
                        (key, a.level_label_in_text, b.level_label_in_text)
                else:
                    assert a.threshold_value > b.threshold_value, (key, a.level_label_in_text, a.threshold_text,
                                                                   b.level_label_in_text, b.threshold_text)
    assert checked > 100


def test_identical_clain_pdfs_give_identical_rows(table):
    df, info = table
    assert info["duplicates"] == {30005: 29791}
    cols = ["zone_code", "station_name_in_text", "level", "threshold_text", "page"]
    a = df[df.cadre_id == 29791][cols].sort_values(cols).reset_index(drop=True)
    b = df[df.cadre_id == 30005][cols].sort_values(cols).reset_index(drop=True)
    assert len(a) and a.equals(b)


def test_known_values(table):
    """Spot checks read on the rendered pages."""
    df, _ = table

    def one(station, label, period_start=""):
        m = df[(df.cadre_id != 30005) & df.station_name_in_text.str.contains(station, regex=False)
               & (df.level_label_in_text == label) & df.period.str.startswith(period_start)]
        return sorted(set(m.threshold_text))
    assert one("Pouançay", "DCR Riv") == ["0,45 m³/s"]
    assert one("Cuhon 1", "PSAR P") == ["-19,60 m"]
    assert one("POITIERS sur le Clain", "DCR2") == ["1,9 m3 /s"]
    assert one("Sarzec", "PCR") == ["-17,50 m", "64,35 m"]
    assert one("Lussac", "DSAR", "été") == ["12,5 m³/s"]
    assert one("VINDELLE", "Alerte Printemps") == ["4,5 m3/s", "7 m3/s"]
    assert one("Bonnardelière", "Crise") == ["- 12,50 m"]
    assert set(df[df.station_name_in_text.str.contains("Sarzec") & df.threshold_text.eq("64,35 m")].unit) == {"m NGF"}


def test_zone_matching(table):
    df, info = table
    zones = info["zones"].drop_duplicates("zone_code")
    assert len(zones) == 27
    matched = set(df.zone_code) - {""}
    assert matched <= set(zones.zone_code)
    # Clain, Vienne aval, Creuse-Gartempe and Charente zones are named in their order; Dive du Nord sectors are not.
    dive = set(zones[zones.arrete_cadre_id == 29769].zone_code)
    assert matched == set(zones.zone_code) - dive
    gartempe = df[df.station_name_in_text.str.contains("Montmorillon")]
    assert set(gartempe.zone_code) == {"75_86_0006"}
