"""Threshold-crossing forecast, core logic: probability from quantiles, units, periods, zone aggregation."""

import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.forecast import model  # noqa: E402
from src.forecast import thresholds as T  # noqa: E402

QL = (0.05, 0.25, 0.5, 0.75, 0.95)
QV = (10.0, 20.0, 30.0, 40.0, 50.0)


# ---------- probability from quantiles ----------

@pytest.mark.parametrize("thr, expected", [
    (30.0, 0.5),     # at the median
    (20.0, 0.25),    # at q25
    (25.0, 0.375),   # halfway between q25 and q50
    (45.0, 0.85),    # halfway between q75 and q95
    (10.0, 0.05),    # exactly q05
    (5.0, 0.02),     # below q05 -> 0, clipped to 0.02
    (60.0, 0.98),    # above q95 -> 1, clipped to 0.98
])
def test_prob_below_known_cases(thr, expected):
    assert T.prob_below(thr, QL, QV) == pytest.approx(expected)


def test_prob_below_unsorted_and_tied_quantiles():
    assert T.prob_below(30.0, QL, (50, 40, 30, 20, 10)) == pytest.approx(0.5)  # sorted first
    p = T.prob_below(20.0, QL, (20, 20, 20, 20, 20))  # all tied: never NaN, stays in [0.02, 0.98]
    assert 0.02 <= p <= 0.98


def test_prob_below_missing():
    assert T.prob_below(np.nan, QL, QV) is None
    assert T.prob_below(30.0, QL, (10, np.nan, 30, 40, 50)) is None


def test_prob_below_vec_matches_scalar():
    rng = np.random.default_rng(0)
    q = np.sort(rng.normal(0, 1, (200, 5)), axis=1)
    thr = rng.normal(0, 1.5, 200)
    thr[3] = np.nan
    v = T.prob_below_vec(thr, QL, q)
    assert np.isnan(v[3])
    for i in range(200):
        if i != 3:
            assert v[i] == pytest.approx(T.prob_below(thr[i], QL, q[i]))


# ---------- units ----------

@pytest.mark.parametrize("unit", ["m3/s", "m³ /s", "m3 /s", "m3/", "M3/S"])
def test_unit_spellings(unit):
    assert T.normalize_unit(unit) == "m3/s"


def test_unknown_unit_raises():
    with pytest.raises(ValueError):
        T.normalize_unit("hm3")


def test_flow_conversions():
    assert T.flow_to_ls(1.9, "m3/s") == pytest.approx(1900.0)
    assert T.flow_to_ls(36, "m3/h") == pytest.approx(10.0)
    assert T.flow_to_ls(15, "l/s") == pytest.approx(15.0)
    assert T.ls_to(1900.0, "m3/s") == pytest.approx(1.9)
    assert T.ls_to(10.0, "m3/h") == pytest.approx(36.0)


def test_depth_ngf_round_trip():
    # Cuhon 1: offset 99.72 m NGF; spring alerte "-17,60 m" -> 82.12 m NGF
    assert T.depth_to_ngf(-17.60, 99.72) == pytest.approx(82.12)
    assert T.ngf_to_depth(82.12, 99.72) == pytest.approx(-17.60)
    # niveau_nappe_eau = offset - profondeur: 84.25 m NGF with profondeur 15.47 m -> -15.47 m
    assert T.ngf_to_depth(84.25, 99.72) == pytest.approx(-15.47)


def test_to_internal_by_kind():
    assert T.to_internal(0.30, "m3/s", "flow") == pytest.approx(300.0)
    assert T.to_internal(-17.6, "m", "piezo", 99.72) == pytest.approx(82.12)
    assert T.to_internal(53.57, "m NGF", "piezo") == pytest.approx(53.57)  # Doué: already m NGF
    assert T.to_internal(-17.6, "m", "piezo", None) is None  # no offset: never guessed
    assert T.from_internal(300.0, "m3/s", "flow") == pytest.approx(0.30)
    assert T.from_internal(82.12, "m", "piezo", 99.72) == pytest.approx(-17.6)


def test_piezo_offset_from_cached_series():
    off, spread = T.piezo_offset("05662X0024/S")
    if off is None:
        pytest.skip("Hub'Eau series not cached")
    assert off == pytest.approx(99.72, abs=0.01)


# ---------- periods ----------

def test_third_sunday_of_june():
    assert T.third_sunday_of_june(2022) == date(2022, 6, 19)
    assert T.third_sunday_of_june(2023) == date(2023, 6, 18)
    assert T.third_sunday_of_june(2021) == date(2021, 6, 20)


SPRING = "printemps : du 1er avril au 3eme dimanche de juin inclus (minuit)"
SUMMER = "été : du 3eme dimanche de juin (minuit) au 31 octobre inclus"


def test_ddt86_periods_2022():
    assert T.period_bounds(SPRING, 2022) == (date(2022, 4, 1), date(2022, 6, 19))
    assert T.period_bounds(SUMMER, 2022) == (date(2022, 6, 20), date(2022, 10, 31))
    assert T.in_period(SPRING, date(2022, 6, 19)) and not T.in_period(SUMMER, date(2022, 6, 19))
    assert T.in_period(SUMMER, date(2022, 6, 20)) and not T.in_period(SPRING, date(2022, 6, 20))


def test_cogesteau_and_vindelle_periods():
    assert T.period_bounds("printemps : du 1er avril au 1er juin à 8H00", 2022)[1] == date(2022, 5, 31)
    assert T.period_bounds("étiage : du 1er juin à 8H00 au 31 octobre à 24H00", 2022)[0] == date(2022, 6, 1)
    assert T.period_bounds("du 01/04 au 15/05", 2022) == (date(2022, 4, 1), date(2022, 5, 15))
    assert T.period_bounds("du 16/05 au 01/06", 2022) == (date(2022, 5, 16), date(2022, 5, 31))


def test_unknown_period_raises():
    with pytest.raises(ValueError):
        T.period_bounds("du 1er mai au 30 septembre", 2022)


def _rows():
    return pd.DataFrame([
        {"level": "alerte", "threshold_value": 2.1, "unit": "m3/s", "indicator_kind": "flow", "period": SPRING},
        {"level": "alerte", "threshold_value": 1.7, "unit": "m3/s", "indicator_kind": "flow", "period": SUMMER},
        {"level": "crise", "threshold_value": 2.0, "unit": "m3/s", "indicator_kind": "flow", "period": SUMMER},
        {"level": "crise", "threshold_value": 1.9, "unit": "m3/s", "indicator_kind": "flow", "period": SUMMER},
    ])


def test_level_thresholds_by_date():
    rows = _rows()
    assert T.level_thresholds(rows, date(2022, 4, 29)) == {"alerte": pytest.approx(2100.0)}  # spring: no crise
    summer = T.level_thresholds(rows, date(2022, 7, 1))
    assert summer["alerte"] == pytest.approx(1700.0)
    assert summer["crise"] == pytest.approx(2000.0)  # DCR1 / DCR2: the highest (first crossed) is kept
    assert T.level_thresholds(rows, date(2022, 3, 15)) == {}  # out of every period: no threshold
    assert T.level_thresholds(rows, date(2022, 11, 2)) == {}


def test_reference_table_loads_and_drops_duplicate_cadre():
    thr = T.load_reference_thresholds()
    assert not thr.empty
    assert "30005" not in set(thr["cadre_id"])
    assert set(thr["role"]) == {"reference"}
    assert thr["station_code"].notna().all()


def test_window_threshold_is_highest_in_window():
    days = pd.date_range("2022-06-01", "2022-07-31")
    thr = pd.DataFrame([
        {"zone_code": "Z", "station_code": "S", "level": "alerte", "threshold_value": 2.1, "unit": "m3/s",
         "indicator_kind": "flow", "period": SPRING},
        {"zone_code": "Z", "station_code": "S", "level": "alerte", "threshold_value": 1.7, "unit": "m3/s",
         "indicator_kind": "flow", "period": SUMMER},
    ])
    d = model.daily_thresholds(thr, {}, days).set_index("date")
    assert d.loc["2022-06-19", "thr_day"] == pytest.approx(2100.0)
    assert d.loc["2022-06-20", "thr_day"] == pytest.approx(1700.0)
    assert d.loc["2022-06-18", "thr_eff7"] == pytest.approx(2100.0)  # window still touches spring
    assert d.loc["2022-06-19", "thr_eff7"] == pytest.approx(1700.0)  # window (t, t+7] is all summer


# ---------- zone aggregation ----------

def test_zone_rule_is_max_over_stations_and_worse_levels():
    a = {"alerte": 0.3, "alerte_renforcee": 0.1}
    b = {"vigilance": 0.6, "alerte": 0.2, "crise": 0.4}
    z = T.zone_level_probs([a, b])
    assert z["vigilance"] == pytest.approx(0.6)
    assert z["alerte"] == pytest.approx(0.4)  # crossing crise at b implies reaching >= alerte
    assert z["alerte_renforcee"] == pytest.approx(0.4)
    assert z["crise"] == pytest.approx(0.4)
    assert T.zone_level_probs([{"alerte": 0.3}])["crise"] is None  # no crise threshold: not applicable


def test_zone_probs_pipeline_matches_rule():
    sp = pd.DataFrame([
        {"zone_code": "Z", "station_id": "A", "date": "2022-05-01", "h": 7, "level": "alerte",
         "p_model": 0.3, "p_trend": 0.0, "p_pers": 0.0},
        {"zone_code": "Z", "station_id": "B", "date": "2022-05-01", "h": 7, "level": "alerte_renforcee",
         "p_model": 0.6, "p_trend": 1.0, "p_pers": 0.0},
    ])
    z = model.zone_probs(sp).iloc[0]
    assert z["p_model_ge_alerte"] == pytest.approx(0.6)
    assert z["p_model_ge_alerte_renforcee"] == pytest.approx(0.6)
    assert np.isnan(z["p_model_ge_crise"])
    assert z["p_trend_ge_alerte"] == pytest.approx(1.0)


def test_most_likely_level():
    lvl, exact = T.most_likely_level({"vigilance": 0.9, "alerte": 0.7, "alerte_renforcee": 0.2, "crise": None})
    assert lvl == "alerte"
    assert exact["alerte"] == pytest.approx(0.5)
    assert sum(exact.values()) == pytest.approx(1.0)
    assert T.most_likely_level({"vigilance": 0.1, "alerte": 0.05, "alerte_renforcee": 0.02, "crise": 0.02})[0] == "aucune"


# ---------- baselines ----------

def test_trend_baseline_min_and_floor():
    t = pd.DataFrame({"kind": ["flow", "piezo"], "value": [100.0, 50.0], "slope_14d": [-10.0, 0.5]})
    t = model.baselines(t)
    assert t.loc[0, "trend_end21"] == 0.0  # 100 - 210 floored at 0 l/s
    assert t.loc[0, "trend_min7"] == pytest.approx(30.0)
    assert t.loc[1, "trend_min7"] == pytest.approx(50.5)  # rising: min of the line over (t, t+7] is at t+1
    assert t.loc[1, "pers_min14"] == 50.0


def test_piezo_depth_sign_on_real_threshold_row():
    """One real piezometer row: Saint-Romain (06381X0040/S), spring alerte "-17,20" m (a depth, written negative).
    A water table 15.85 m deep is ABOVE that threshold (not crossed); 17.50 m deep is BELOW it (crossed).
    Guards against comparing the depth with the wrong sign or mixing depth and m NGF."""
    from datetime import date
    rows = T.load_reference_thresholds()
    rows = rows[rows["station_code"] == "06381X0040/S"]
    assert not rows.empty
    offset, _ = T.piezo_offset("06381X0040/S")
    assert offset == pytest.approx(137.55, abs=0.05)
    spring = T.level_thresholds(rows, date(2022, 4, 29), offset)
    alerte = spring["alerte"]
    assert alerte == pytest.approx(offset - 17.20)            # threshold in m NGF
    shallow = offset - 15.85                                     # niveau_nappe_eau when profondeur_nappe = 15.85
    deep = offset - 17.50
    assert shallow > alerte                                      # not crossed
    assert deep < alerte                                         # crossed
    assert T.ngf_to_depth(shallow, offset) == pytest.approx(-15.85)
    # summer: crise (-19 m) is deeper, so lower in m NGF, than alerte
    summer = T.level_thresholds(rows, date(2022, 8, 10), offset)
    assert summer["crise"] < summer["alerte"]
