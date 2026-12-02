"""Nivo API. Every endpoint serves real data (flagged "sample": false where the response carries the flag):
- /zones and /forecast: VigiEau orders in force and our precomputed forecast (`python -m src.forecast.model 86`);
- /allocation: what each water use may do in force today and at the forecast date (src/assistant/allocation.py);
- /ask: the advisor (src/assistant/advisor.py): the model understands the question (or asks one follow-up), code finds
  the zone, the order, the forecast and the rule rows, the model reasons over them into a verdict and a plan, code
  verifies every citation and number;
- /feed: the update feed, computed by code (src/assistant/feed.py, docs/feed.md).
All follow the answer format from CLAUDE.md:
- "in_force_today" is kept apart from "forecast";
- every rule cites its order (arrêté) and article; every number keeps its source and its date;
- a forecast always carries its uncertainty.
"""

import json
import os
from datetime import date, timedelta
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator
from shapely.geometry import mapping, shape

from bot.whatsapp_bot import router as whatsapp_router
from src.collecte.common import DATA, data_file
from src.forecast import thresholds as T

app = FastAPI(title="Nivo API", version="0.0.1")
app.include_router(whatsapp_router)

# Vercel production and preview deployments. NIVO_DEV_CORS=1 (dev only, off by default) also allows any local port,
# for several dev servers side by side (e.g. a worktree's web app on :3100).
_CORS_REGEX = r"https://([a-z0-9-]+\.)*vercel\.app"
if os.getenv("NIVO_DEV_CORS") == "1":
    _CORS_REGEX += r"|http://(localhost|127\.0\.0\.1):\d+"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=_CORS_REGEX,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- /zones and /forecast: real data (forecast precomputed by `python -m src.forecast.model 86`) ----------

DEMO_TODAY = date(2022, 4, 29)
HORIZONS = (7, 14, 21)
FC_DIR = DATA / "forecast"
ZONES_GEOJSON = DATA / "vigieau" / "zones_2022" / "zones_86_2022-08-15.geojson"
FORECAST_SOURCE = ("Nivo forecast: LightGBM quantile regression on Hub'Eau series (piezometry, hydrometry), "
                   "Météo-France rain and EDO CDI, trained 2010-2021; computed by our code, never by the LLM.")
UNCOVERED_REASON = ("The Dive du Nord framework order (cadre 29769) does not name this VigiEau sector: its "
                    "indicators are attached by lists of communes (Annexe 2, p. 22), so no threshold is tied to "
                    "this zone (docs/seuils_86.md).")


def _f(x, nd=4):
    """JSON-safe float (None for NaN)."""
    if x is None or (isinstance(x, float) and np.isnan(x)) or x is pd.NA:
        return None
    return round(float(x), nd)


class _Store:
    """Everything /zones and /forecast need, loaded once."""

    def __init__(self):
        need = ["stations.csv", "station_values.csv", "station_predictions_2022.csv", "station_probs_2022.csv",
                "zone_forecast_2022.csv", "zone_levels_2022_daily.csv", "metrics.json"]
        missing = [n for n in need if not data_file(FC_DIR / n).exists()]
        if missing:
            raise FileNotFoundError(f"missing {missing} in {FC_DIR}: run `python -m src.forecast.model 86`")
        self.stations = pd.read_csv(data_file(FC_DIR / "stations.csv"), dtype={"station_id": str, "zones": str})
        self.stations["zones"] = self.stations["zones"].fillna("")
        self.st = self.stations.set_index("station_id")
        vals = pd.read_csv(data_file(FC_DIR / "station_values.csv"), dtype={"station_id": str}, parse_dates=["date"])
        self.values = {k: g.set_index("date") for k, g in vals.groupby("station_id")}
        pred = pd.read_csv(data_file(FC_DIR / "station_predictions_2022.csv"), dtype={"station_id": str}, parse_dates=["date"])
        self.pred = pred.set_index(["station_id", "date"]).sort_index()
        sp = pd.read_csv(data_file(FC_DIR / "station_probs_2022.csv"), dtype={"station_id": str, "zone_code": str},
                         parse_dates=["date"])
        sp["zone_code"] = sp["zone_code"].fillna("")
        self.sprobs = {k: g for k, g in sp[sp["zone_code"] != ""].groupby(["zone_code", "date"])}
        zf = pd.read_csv(data_file(FC_DIR / "zone_forecast_2022.csv"), parse_dates=["date"])
        self.zf = zf.set_index(["zone_code", "date", "h"]).sort_index()
        zl = pd.read_csv(data_file(FC_DIR / "zone_levels_2022_daily.csv"), dtype=str, parse_dates=["date"])
        self.zl = {k: g for k, g in zl.groupby(["zone_code", "date"])}
        self.metrics = json.loads((FC_DIR / "metrics.json").read_text())
        thr = T.load_reference_thresholds()
        self.thr = thr[thr["zone_code"].notna()]
        self.covered = set(self.thr["zone_code"])
        gj = json.loads(ZONES_GEOJSON.read_text())
        self.zones = {}
        for f in gj["features"]:  # SUP and SOU features of a zone share the same polygon: keep one
            code = f["properties"]["code"]
            if code not in self.zones:
                geom = shape(f["geometry"]).simplify(0.0005, preserve_topology=True)
                self.zones[code] = {"name": f["properties"]["nom"], "geometry": mapping(geom)}
        cov = [r["coverage90"] for r in self.metrics["value_metrics"]]
        self.coverage_note = (f"90 % band measured on 2022: it contained the real value {min(cov):.0%} to "
                              f"{max(cov):.0%} of the time (too narrow in an extreme year); probabilities are "
                              f"clipped to [0.02, 0.98].")

    # ----- in force today (VigiEau orders) -----
    def in_force(self, code, d):
        g = self.zl.get((code, pd.Timestamp(d)))
        if g is None or g.empty:
            return {"level": "aucune", "order": None, "by_type": [], "data_date": None,
                    "source": "VigiEau, arrêtés de restriction 2022 (data/vigieau/zone_levels_2022_86.csv)",
                    "note": "No restriction order in force on this date for this zone according to VigiEau 2022."}
        by_type = []
        for r in g.sort_values("zone_type").itertuples():
            by_type.append({"zone_type": r.zone_type,
                            "zone_type_label": "eaux superficielles" if r.zone_type == "SUP" else "eaux souterraines",
                            "level": r.niveau,
                            "order": {"title": f"Arrêté de restriction {r.numero}", "reference": r.numero,
                                      "arrete_id": r.arrete_id, "start": r.date_debut, "end": r.date_fin,
                                      "url": r.pdf, "article": None}})
        top = max(by_type, key=lambda x: T.LEVEL_RANK[x["level"]])
        return {"level": top["level"], "order": top["order"], "by_type": by_type, "data_date": top["order"]["start"],
                "source": "VigiEau, arrêtés de restriction 2022",
                "note": "Level = the higher of the surface (SUP) and groundwater (SOU) levels; when orders overlap the "
                        "latest start date wins. The order's level comes from VigiEau; the article is not stored."}

    # ----- zone forecast -----
    def zone_forecast(self, code, d):
        if code not in self.covered:
            return None
        rows = []
        for h in HORIZONS:
            key = (code, pd.Timestamp(d), h)
            if key not in self.zf.index:
                rows.append({"horizon_days": h, "level": None, "probability": None, "p_ge": None,
                             "uncertainty": "no forecast: no measurement or no threshold period covers this window"})
                continue
            r = self.zf.loc[key]
            p_ge = {l: _f(r[f"p_model_ge_{l}"], 3) for l in T.LEVELS}
            if all(v is None for v in p_ge.values()):
                rows.append({"horizon_days": h, "level": None, "probability": None, "p_ge": p_ge,
                             "uncertainty": "no threshold applies in this window (outside 1 April - 31 October)"})
                continue
            lvl, exact = T.most_likely_level(p_ge)
            na = [l for l, v in p_ge.items() if v is None]
            rows.append({
                "horizon_days": h, "date": str(d + timedelta(days=h)), "level": lvl, "probability": exact[lvl],
                "p_level": exact, "p_ge": p_ge, "p_ge_alerte": p_ge["alerte"], "p_ge_crise": p_ge["crise"],
                "not_applicable": na,
                "baselines": {"persistence": {l: _f(r[f"p_pers_ge_{l}"], 3) for l in T.LEVELS},
                              "trend": {l: _f(r[f"p_trend_ge_{l}"], 3) for l in T.LEVELS}},
                "uncertainty": (f"P(>= alerte within {h} d) = {p_ge['alerte']}"
                                + ("" if p_ge["crise"] is not None else "; no crise threshold in this period")
                                + ". " + self.coverage_note)})
        return rows

    def data_date(self, code, d):
        dates = []
        for sid in self.thr[self.thr["zone_code"] == code]["station_code"].unique():
            v = self.values.get(sid)
            if v is None:
                continue
            x = v[(v.index <= pd.Timestamp(d)) & (v["value_age_days"] == 0)]
            if len(x):
                dates.append(x.index.max())
        return str(min(dates).date()) if dates else None

    def zone_props(self, code, d):
        inf = self.in_force(code, d)
        fc = self.zone_forecast(code, d)
        covered = fc is not None
        head = next((x for x in (fc or []) if x["horizon_days"] == 21), None)
        # Dryness is the FORECAST only (decision 2026-12-02): the level in force is shown apart (outline/label),
        # never mixed into the map colour. No forecast -> None, never the level in force.
        if head and head.get("p_ge"):
            p = [head["p_ge"][l] or 0.0 for l in T.LEVELS]
            dryness = sum(p) / 4
            basis = "forecast only: expected level within 21 days / 4 = %.2f" % dryness
        else:
            dryness, basis = None, "no forecast for this zone or date (level in force shown apart)"
        return {
            "zone_id": code, "name": self.zones.get(code, {}).get("name"),
            "today": str(d),
            "in_force_today": inf,
            "has_thresholds": covered,
            "thresholds_reason": None if covered else UNCOVERED_REASON,
            "forecast": {
                "level": head["level"] if head else None, "horizon_days": 21,
                "probability": head["probability"] if head else None,
                "p_ge_alerte": head.get("p_ge_alerte") if head else None,
                "p_ge_crise": head.get("p_ge_crise") if head else None,
                "uncertainty": (head["uncertainty"] if head else
                                ("no forecast: " + UNCOVERED_REASON) if not covered else "no forecast"),
                "horizons": fc or [],
                "data_date": self.data_date(code, d) if covered else None,
                "rule": "P(zone >= level) = max over the zone's reference stations of P(crossing that level's "
                        "threshold or a worse one); the orders' two-consecutive-days rule is ignored.",
                "source": FORECAST_SOURCE,
            },
            "dryness": round(dryness, 3) if dryness is not None else None, "dryness_basis": basis,
            "source": "VigiEau (zones and orders 2022); framework-order thresholds (data/regles/seuils_86.csv)",
        }

    # ----- one station -----
    def station_block(self, code, sid, d):
        s = self.st.loc[sid]
        kind, unit = s["kind"], s["display_unit"]
        off = None if pd.isna(s["offset_m"]) else float(s["offset_m"])
        conv = lambda v: T.from_internal(v, unit, kind, off)  # noqa: E731
        ts = pd.Timestamp(d)
        v = self.values.get(sid)
        hist, data_date, today_val = [], None, None
        if v is not None:
            w = v[(v.index > ts - pd.Timedelta(days=120)) & (v.index <= ts)]
            hist = [{"date": str(i.date()), "value": _f(conv(r.value)), "measured": bool(r.value_age_days == 0)}
                    for i, r in w.iterrows() if pd.notna(r.value)]
            real = v[(v.index <= ts) & (v["value_age_days"] == 0)]
            data_date = str(real.index.max().date()) if len(real) else None
        trend, fcast = None, []
        if (sid, ts) in self.pred.index:
            r = self.pred.loc[(sid, ts)]
            today_val = _f(conv(r["value"]))
            k = 1000.0 if kind == "flow" else 1.0  # slopes: l/s per day -> m3/s per day; metres unchanged
            trend = {"slope_7d": _f(r["slope_7d"] / k, 5), "slope_14d": _f(r["slope_14d"] / k, 5),
                     "unit": f"{unit} per day"}
            for h in HORIZONS:
                fcast.append({"horizon_days": h, "date": str(d + timedelta(days=h)),
                              "value": {q: _f(conv(r[f"end{h}_{q}"])) for q in ("q05", "q25", "q50", "q75", "q95")},
                              "minimum": {q: _f(conv(r[f"min{h}_{q}"])) for q in ("q05", "q25", "q50", "q75", "q95")}})
        rows = self.thr[(self.thr["zone_code"] == code) & (self.thr["station_code"] == sid)]
        thresholds = []
        for r in rows.itertuples():
            a, b = T.period_bounds(r.period, d.year)
            internal = T.to_internal(r.threshold_value, r.unit, r.indicator_kind, off)
            thresholds.append({
                "level": r.level, "level_label_in_text": r.level_label_in_text,
                "value": _f(conv(internal)) if internal is not None else None, "unit": unit,
                "threshold_text": r.threshold_text, "unit_in_text": r.unit,
                "period": r.period, "period_start": str(a), "period_end": str(b),
                "applies_today": a <= d <= b, "later_this_season": d < a,
                "cadre_numero": r.cadre_numero, "cadre_id": r.cadre_id, "article": r.article, "page": r.page,
                "persistence": r.persistence})
        thresholds.sort(key=lambda x: (x["period_start"], T.LEVEL_RANK[x["level"]]))
        probs = []
        g = self.sprobs.get((code, ts))
        for h in HORIZONS:
            per = {}
            if g is not None:
                for r in g[(g["station_id"] == sid) & (g["h"] == h)].itertuples():
                    if pd.isna(r.thr):
                        continue
                    per[r.level] = {"probability": _f(r.p_model, 3), "threshold": _f(conv(r.thr)),
                                    "persistence": _f(r.p_pers, 0), "trend": _f(r.p_trend, 0)}
            probs.append({"horizon_days": h, "levels": per})
        name = s["hubeau_name"] if isinstance(s["hubeau_name"], str) else s["name"]
        return {"code": sid, "name": name, "name_in_order": s["name"], "kind": kind, "unit": unit,
                "unit_note": ("depth below the measuring point, negative (= -profondeur_nappe), as the order writes "
                              f"it; offset {off} m NGF from Hub'Eau" if kind == "piezo" and unit == "m" else None),
                "data_date": data_date, "value_today": today_val, "history": hist, "trend": trend,
                "forecast": fcast, "thresholds": thresholds, "crossing_probabilities": probs,
                "source": ("Hub'Eau hydrométrie QmnJ" if kind == "flow" else "Hub'Eau piézométrie")}


_STORE = None


def store():
    global _STORE
    if _STORE is None:
        _STORE = _Store()
    return _STORE


@app.on_event("startup")
def _load_forecast():
    try:
        store()
    except FileNotFoundError as e:  # the API still serves /health, /ask, /feed
        print(f"[nivo] forecast data not loaded: {e}")


def _check_day(today):
    d = today or DEMO_TODAY
    if d.year != 2022:
        raise HTTPException(400, f"today={d} is outside 2022: the demo replays 2022 only (forecasts and orders "
                                 "exist for 2022-01-01 .. 2022-12-31).")
    try:
        return d, store()
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


@app.get("/zones")
def zones(today: date):
    """The 27 alert zones of Vienne: level in force on `today` (VigiEau) apart from our forecast. GeoJSON."""
    d, st = _check_day(today)
    feats = [{"type": "Feature", "properties": st.zone_props(code, d), "geometry": z["geometry"]}
             for code, z in sorted(st.zones.items())]
    return {"sample": False, "today": str(d), "type": "FeatureCollection", "features": feats,
            "dryness_definition": "forecast only: expected forecast level within 21 days / 4 = mean of "
                                  "P(>= vigilance), P(>= alerte), P(>= alerte_renforcee), P(>= crise); null when "
                                  "there is no forecast. The level in force is never part of it: see in_force_today.",
            "geometry_note": "VigiEau 2022-08-15 polygons, simplified to 0.0005 degrees.",
            "validation": "docs/forecast_validation.md"}


@app.get("/forecast")
def forecast(zone_id: str, today: date):
    """Threshold-crossing forecast for one zone, 7 / 14 / 21 days ahead. Computed by our model, never by the LLM."""
    d, st = _check_day(today)
    if zone_id not in st.zones:
        raise HTTPException(404, f"unknown zone {zone_id!r}; known: {sorted(st.zones)}")
    props = st.zone_props(zone_id, d)
    sids = sorted(st.thr[st.thr["zone_code"] == zone_id]["station_code"].unique())
    stations = [st.station_block(zone_id, sid, d) for sid in sids if sid in st.st.index]
    return {"sample": False, **props, "stations": stations,
            "validation_2022": {"verdict": st.metrics["verdict"], "lead_times": st.metrics["lead_summary"],
                                "doc": "docs/forecast_validation.md"}}


_ALLOCATION_CACHE = {}


def _allocation_cached(d, h):
    """The allocation view for one (today, h), cached per rules-table and BNPE-file version (both small)."""
    from src.assistant import allocation as AL  # loaded on first use: keeps API start-up light
    from src.assistant import answer as assistant

    def mtime(p):
        return p.stat().st_mtime if p.exists() else None
    key = (d, h, mtime(assistant.rules_path()), mtime(AL.BNPE_FILE))
    if key not in _ALLOCATION_CACHE:
        if len(_ALLOCATION_CACHE) > 64:
            _ALLOCATION_CACHE.clear()
        _ALLOCATION_CACHE[key] = AL.allocation(d, h)
    return _ALLOCATION_CACHE[key]


@app.get("/allocation")
def allocation(today: date, h: int = 21):
    """Water allocation view: per alert zone (and type) and per water use of the rules table, what is allowed in force
    TODAY (VigiEau order) and at the FORECAST date today + h (our most likely level), kept apart, with the articles,
    plus the 2022 BNPE withdrawal volume per use and the part subject to the forecast restriction. Code only, no model
    (src/assistant/allocation.py, docs/allocation.md)."""
    if today.year != 2022:
        raise HTTPException(400, f"today={today} is outside 2022: the demo replays 2022 only (orders and forecasts "
                                 "exist for 2022-01-01 .. 2022-12-31).")
    if h not in HORIZONS:
        raise HTTPException(400, f"h={h}: must be one of {list(HORIZONS)} days.")
    try:
        return _allocation_cached(today, h)
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class AskRequest(BaseModel):
    question: str
    profile_id: str | None = None
    parcel_id: str | None = None  # kept for older clients; the advisor understands the site from the question
    day: date | None = None
    model: Literal["nebius", "baseline"] = "nebius"
    conversation_id: str | None = None
    lang: Literal["fr", "en"] = "fr"  # "en": the verified French answer is translated, same numbers checked by code

    @field_validator("question")
    @classmethod
    def _non_empty(cls, v):
        if not v or not v.strip():
            raise ValueError("question is empty")
        return v.strip()


@app.post("/ask")
def ask(req: AskRequest):
    """One message to the advisor (src/assistant/advisor.py, docs/advisor.md). The model (a) understands the situation
    from the free text, the profile and the conversation, or asks one clarifying question; code (b) gathers the facts
    (zone, level in force, order, forecast 7/14/21 days, rule rows of each side); the model (c) reasons over them into
    a verdict and a short plan; code verifies citations and numbers. Pass back `conversation_id` for the follow-up.
    Response keeps question, answer, allowed, in_force_today, forecast, citations, model, latency_ms and adds
    understanding, clarification_question, plan, verification, conversation_id. Defaults: first demo profile, day
    2022-04-29."""
    from src.assistant import advisor  # loaded on first use: keeps API start-up light
    from src.assistant import answer as legacy

    try:
        try:
            out = advisor.advise(req.question, profile_id=req.profile_id, day=req.day,
                                 conversation_id=req.conversation_id, model=req.model)
            if req.lang == "en":
                from src.assistant.translate import to_english
                out = to_english(out)
            return out
        except advisor.ModelBusy as e:  # provider overloaded: no silent switch to another pipeline
            raise HTTPException(503, f"Le modèle ne répond pas pour le moment ({e}). Réessayez dans un instant.")
        except advisor.ModelUnavailable as e:
            # No model configured (or over budget): the earlier rule pipeline still gives its deterministic answers
            # (no order in force, no rule); anything that needs a model is a 503. Flagged in `verification`.
            try:
                out = legacy.answer(req.question, profile_id=req.profile_id, parcel_id=req.parcel_id, day=req.day,
                                    model=req.model)
            except legacy.ModelUnavailable:
                raise HTTPException(503, str(e))
            out.update(conversation_id=req.conversation_id, understanding=None, clarification_question=None,
                       plan=[], verification={"path": "keyword_pipeline_without_model", "reason": str(e)})
            return out
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/feed")
def feed(profile_id: str | None = None, today: date | None = None, days: int = 30):
    """Update feed of one demo profile, newest first: restriction level changes in force (VigiEau 2022 orders, each
    citing its order) and changes of our forecast (with its uncertainty), for the zones of the profile's sites, over
    the `days` days up to `today`. Computed by code, no model (src/assistant/feed.py, docs/feed.md).
    Defaults: first demo profile; today = demo day 2022-04-29 (the WhatsApp bot calls without `today`); days = 30."""
    from src.assistant import feed as F  # loaded on first use: keeps API start-up light

    try:
        return F.build_feed(profile_id, today, days)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


# ---------- /profiles and /situation: the main screen (src/assistant/situation.py, code only, no model) ----------

@app.get("/profiles")
def profiles():
    """The demo profiles (FICTITIOUS) and their sites, each site with its alert zone(s) (code, type SUP/SOU, name)
    and the water use it maps to. For the "Se connecter en tant que…" screen and the profile switcher."""
    from src.assistant import situation as S  # loaded on first use: keeps API start-up light

    try:
        return S.profiles()
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


@app.get("/situation")
def situation(profile_id: str | None = None, today: date | None = None, h: int = 0,
              lang: Literal["fr", "en"] = "fr"):
    """The top sentence of the main screen for one demo profile, a demo `today` (2022) and the moment `h` chosen on
    the timeline (-14..0 = a past day, in force only; 0 = today with the 21-day outlook; 7/14/21 = forecast horizon),
    with its grey line (date, 80 % range, in force today, data dates), the uncertainty, and per site the level in force
    today, the level at the moment and the forecast per horizon, kept apart. Template in code, no model call
    (src/assistant/situation.py, docs/interface_impl.md). Defaults: first demo profile, today 2022-04-29, h = 0.
    lang=en (the home screen, docs/home.md): sentence, grey line and uncertainty in English, plus the status pill."""
    from src.assistant import situation as S

    try:
        return S.situation(profile_id, today or DEMO_TODAY, h, lang=lang)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


# ---------- /demo/clock and /demo/advance: the demo "today" and the Advance button (src/assistant/demo_clock.py) ----------

class ClockRequest(BaseModel):
    profile_id: str
    today: date | None = None  # None = back to the profile's start day


class AdvanceRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    profile_id: str
    to: date | None = None
    days: int | None = None
    next_alert: bool = False
    from_: date | None = Field(None, alias="from")  # the page's own day, trusted over the stored clock


@app.get("/demo/clock")
def demo_clock_get(profile_id: str):
    """The demo "today" of one demo profile (FAKE clock over summer 2022; start 2022-05-05 for the farm, 2022-04-29
    for the golf). Kept in memory, mirrored to data/demo_clock.json."""
    from src.assistant import demo_clock as DC

    try:
        return DC.get_clock(profile_id)
    except LookupError as e:
        raise HTTPException(404, str(e))


@app.post("/demo/clock")
def demo_clock_set(req: ClockRequest):
    """Set (or reset, without `today`) the demo day of one profile. Nothing is sent."""
    from src.assistant import demo_clock as DC

    try:
        return DC.set_clock(req.profile_id, req.today)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/demo/advance")
def demo_advance(req: AdvanceRequest):
    """Move the demo day (`to`, `days` or `next_alert`: exactly one) and deliver the alerts this creates: the /feed
    items dated after the old day up to the new one, sent on WhatsApp to the profile's demo phone only (never twice),
    or returned as "would send" when Twilio is not configured. Going back sends nothing."""
    from src.assistant import demo_clock as DC

    try:
        return DC.advance(req.profile_id, to=req.to, days=req.days, next_alert=req.next_alert or None,
                          from_=req.from_)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))
