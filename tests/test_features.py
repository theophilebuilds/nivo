"""Feature table: no future data in features, targets look exactly h days ahead, forward-fill stops at its limit."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.forecast import features  # noqa: E402
from src.forecast.features import (CDI_DELAY_DAYS, COLUMNS, HORIZONS, cdi_daily, cdi_source_dekad, days,  # noqa: E402
                                   dekad_end, dekad_start, make_features, nearest_rain)

FEATURES = [c for c in COLUMNS if c not in ("station_id", "kind", "date") and not c.startswith("target")]


def synthetic(seed=0):
    """Random-walk series 2010-2022 with gaps of various lengths, plus daily rain and a CDI class."""
    rng = np.random.default_rng(seed)
    idx = days()
    raw = pd.Series(100 + np.cumsum(rng.normal(0, 0.1, len(idx))), index=idx)
    raw[rng.random(len(idx)) < 0.05] = np.nan  # scattered missing days
    raw["2016-03-01":"2016-03-20"] = np.nan  # a long gap
    rain = pd.Series(rng.gamma(0.5, 4, len(idx)), index=idx)
    rain[rng.random(len(idx)) < 0.01] = np.nan
    cdi = pd.Series(rng.integers(0, 7, len(idx)).astype(float), index=idx)
    return raw, rain, cdi


@pytest.mark.parametrize("kind", ["piezo", "flow"])
def test_features_at_t_ignore_data_after_t(kind):
    raw, rain, cdi = synthetic()
    t = pd.Timestamp("2022-04-29")  # demo "today"
    before = make_features(raw, kind, rain, cdi)
    raw2, rain2, cdi2 = raw.copy(), rain.copy(), cdi.copy()
    after = raw.index > t
    raw2[after] = raw2[after] - 50  # a big drop right after t
    raw2[t + pd.Timedelta(days=1)] = 0.0
    rain2[after] = 999.0
    cdi2[after] = 3.0
    changed = make_features(raw2, kind, rain2, cdi2)
    pd.testing.assert_frame_equal(before.loc[:t, FEATURES], changed.loc[:t, FEATURES])
    assert not before.loc[t:, "target_7"].equals(changed.loc[t:, "target_7"])  # the change is visible in targets


def test_features_before_2022_ignore_future_except_climatology():
    # The anomaly climatology is fixed on 2010-2021 (by spec), so only it may move when 2010-2021 data changes.
    raw, rain, cdi = synthetic(1)
    t = pd.Timestamp("2015-06-15")
    before = make_features(raw, "piezo", rain, cdi)
    raw2 = raw.copy()
    raw2[raw.index > t] += 10
    changed = make_features(raw2, "piezo", rain, cdi)
    cols = [c for c in FEATURES if c != "anomaly"]
    pd.testing.assert_frame_equal(before.loc[:t, cols], changed.loc[:t, cols])


def test_climatology_ignores_2022():
    raw, rain, cdi = synthetic(2)
    before = make_features(raw, "piezo", rain, cdi)
    raw2 = raw.copy()
    raw2["2022"] = raw2["2022"] + 30
    changed = make_features(raw2, "piezo", rain, cdi)
    clim_before = (before["value"] - before["anomaly"]).loc[:"2021"]
    clim_after = (changed["value"] - changed["anomaly"]).loc[:"2021"]
    pd.testing.assert_series_equal(clim_before, clim_after)


@pytest.mark.parametrize("h", HORIZONS)
def test_target_is_real_value_at_t_plus_h(h):
    raw, rain, cdi = synthetic(3)
    f = make_features(raw, "flow", rain, cdi)
    for t in pd.to_datetime(["2012-02-10", "2016-02-25", "2022-04-29", "2022-12-20"]):
        expected = raw.get(t + pd.Timedelta(days=h), np.nan)
        got = f.loc[t, f"target_{h}"]
        assert (np.isnan(expected) and np.isnan(got)) or got == expected
    # whole series: target_h[t] == raw[t+h] (NaN on both sides where missing), never forward-filled
    expected = raw.reindex(raw.index + pd.Timedelta(days=h)).values
    np.testing.assert_array_equal(f[f"target_{h}"].values, expected)


@pytest.mark.parametrize("h", HORIZONS)
def test_target_min_is_min_over_next_h_days(h):
    raw, rain, cdi = synthetic(4)
    f = make_features(raw, "piezo", rain, cdi)
    end = raw.index[-1]
    rng = np.random.default_rng(0)
    sample = list(raw.index[rng.integers(0, len(raw), 300)]) + [pd.Timestamp("2016-02-28"), end - pd.Timedelta(days=h)]
    for t in sample:
        window = raw[(raw.index > t) & (raw.index <= t + pd.Timedelta(days=h))]
        got = f.loc[t, f"target_min_{h}"]
        if t + pd.Timedelta(days=h) > end or window.notna().sum() == 0:
            assert np.isnan(got), t
        else:
            assert got == window.min(), t
    # a window fully inside the 2016 gap has no real value -> NaN, not a carried-forward value
    assert np.isnan(f.loc["2016-03-01", "target_min_7"])
    # past the end of the data the window is incomplete -> NaN
    assert f.loc[end - pd.Timedelta(days=h - 1):, f"target_min_{h}"].isna().all()


@pytest.mark.parametrize("kind,limit", [("piezo", 7), ("flow", 3)])
def test_forward_fill_stops_at_limit(kind, limit):
    idx = days()
    raw = pd.Series(np.arange(len(idx), dtype=float), index=idx)
    last = pd.Timestamp("2018-05-10")
    raw["2018-05-11":"2018-05-30"] = np.nan  # 20 missing days after a real value on 2018-05-10
    f = make_features(raw, kind)
    gap = f.loc["2018-05-11":"2018-05-30"]
    filled = gap.iloc[:limit]
    assert (filled["value"] == raw[last]).all()
    assert gap.iloc[limit:]["value"].isna().all()
    assert list(gap["value_age_days"]) == list(range(1, 21))
    assert f.loc["2018-05-31", "value_age_days"] == 0 and f.loc["2018-05-31", "value"] == raw["2018-05-31"]
    # nothing before the first measurement is invented
    raw2 = raw.copy()
    raw2[:"2010-03-01"] = np.nan
    f2 = make_features(raw2, kind)
    assert f2.loc[:"2010-03-01", ["value", "value_age_days", "slope_7d"]].isna().all().all()


def test_slopes_and_rain_windows():
    idx = days()
    raw = pd.Series(2.0 * np.arange(len(idx)), index=idx)  # +2 per day
    rain = pd.Series(1.0, index=idx)
    rain["2020-06-10"] = np.nan
    f = make_features(raw, "piezo", rain)
    assert np.allclose(f.loc["2011":, ["slope_7d", "slope_14d", "slope_30d"]].values, 2.0)
    assert f.loc["2020-06-01", "rain_7d"] == 7 and f.loc["2020-05-01", "rain_60d"] == 60
    assert np.isnan(f.loc["2020-06-12", "rain_7d"])  # a missing rain day is not counted as 0
    assert f.loc["2020-06-17", "rain_7d"] == 7


def test_dekad_start():
    d = pd.DatetimeIndex(["2022-04-01", "2022-04-10", "2022-04-11", "2022-04-20", "2022-04-21", "2022-04-30",
                          "2020-02-29"])
    assert list(dekad_start(d).strftime("%m-%d")) == ["04-01", "04-01", "04-11", "04-11", "04-21", "04-21", "02-21"]


def rain_station(num, lon, lat, d):
    return pd.DataFrame({"NUM_POSTE": num, "NOM_USUEL": num, "LAT": lat, "LON": lon, "date": d, "RR": 1.0})


def test_nearest_rain_requires_coverage_in_each_year():
    idx = days()
    rng = np.random.default_rng(0)
    rows = [
        rain_station("A", 0.30, 46.50, idx[idx.year <= 2021]),  # closest, 92 % overall but no 2022 at all
        rain_station("B", 0.35, 46.50, idx[(idx.year != 2015) | (idx.month <= 10)]),  # 2015 only 83 % covered
        rain_station("C", 0.45, 46.50, idx[rng.random(len(idx)) < 0.95]),  # ~95 % every year: passes
        rain_station("D", 1.50, 47.00, idx),
    ]
    num, km, rr = nearest_rain(0.30, 46.50, pd.concat(rows))
    assert num == "C" and 11 < km < 12
    assert rr.loc["2022"].notna().mean() > 0.9 and len(rr) == len(idx)
    assert rr.isna().sum() > 0  # its missing days stay missing, not filled


def test_nearest_rain_none_when_no_station_passes():
    idx = days()
    num, km, rr = nearest_rain(0.3, 46.5, rain_station("A", 0.3, 46.5, idx[idx.year <= 2021]))
    assert num is None and km is None and rr.isna().all()


def test_cdi_source_dekad_ended_at_least_delay_before_t():
    d = days()
    src = cdi_source_dekad(d)
    assert (dekad_start(src) == src).all()  # always a real dekad start
    ends = dekad_end(src)
    assert ((d - ends).days >= CDI_DELAY_DAYS).all()  # complete, and ended >= 10 days before t
    assert (src < dekad_start(d)).all()  # never the dekad containing t
    nxt = dekad_end(dekad_start(ends + pd.Timedelta(days=1)))
    assert ((d - nxt).days < CDI_DELAY_DAYS).all()  # and the latest such dekad
    t = pd.DatetimeIndex(["2022-04-29", "2022-04-30", "2022-05-01", "2022-03-10", "2022-03-11", "2022-01-05"])
    assert list(cdi_source_dekad(t).strftime("%Y-%m-%d")) == [
        "2022-04-01", "2022-04-11", "2022-04-11", "2022-02-21", "2022-02-21", "2021-12-11"]
    # demo day 2022-04-29: dekad 04-11..20 ends 04-20, usable only from 04-30, so 04-01..10 is used;
    # 2022-04-21..30 ends 04-30, usable from 05-10
    assert cdi_source_dekad(pd.DatetimeIndex(["2022-05-10"]))[0] == pd.Timestamp("2022-04-21")


def test_cdi_daily_uses_only_published_dekads(monkeypatch):
    starts = pd.DatetimeIndex(sorted({s for s in dekad_start(days()) if s.year >= 2012}))
    fake = pd.DataFrame({"dekad_start": starts, "cdi_class": np.arange(len(starts)) % 7})
    monkeypatch.setattr(features.edo, "cdi_at", lambda lon, lat: fake)
    daily = cdi_daily(0.3, 46.5)
    lookup = fake.set_index("dekad_start")["cdi_class"]
    t = pd.Timestamp("2022-04-29")
    assert daily[t] == lookup[pd.Timestamp("2022-04-01")]
    assert daily[t] not in (lookup[pd.Timestamp("2022-04-11")], lookup[pd.Timestamp("2022-04-21")])
    assert daily[:"2012-01-19"].isna().all()  # the first 2012 dekad ends 2012-01-10, usable from 2012-01-20
    assert daily["2012-01-20"] == lookup[pd.Timestamp("2012-01-01")]
