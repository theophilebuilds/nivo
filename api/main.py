"""Nivo API skeleton.

Every endpoint except /health returns SAMPLE data (flagged "sample": true) in the answer format from CLAUDE.md:
- "in_force_today" is kept apart from "forecast";
- every rule cites its order (arrêté) and article; every number keeps its source and its date;
- a forecast always carries its uncertainty.
Nothing here is real data yet: values are placeholders until the collectors and the model are wired in.
"""

from datetime import date

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from bot.whatsapp_bot import router as whatsapp_router

app = FastAPI(title="Nivo API", version="0.0.1")
app.include_router(whatsapp_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SAMPLE_NOTE = "SAMPLE placeholder, not real data. Replace with collector / model output."

# Placeholder citation, shared by the stubs. Not a real order.
SAMPLE_ORDER = {
    "title": "Arrêté préfectoral de restriction (SAMPLE)",
    "reference": "SAMPLE-0000",
    "article": "Article 0 (SAMPLE)",
    "url": None,
    "signed_on": None,
}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/zones")
def zones(today: date | None = None):
    """Alert zones with their restriction level in force on `today`. GeoJSON FeatureCollection."""
    return {
        "sample": True,
        "note": SAMPLE_NOTE,
        "today": str(today) if today else None,
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "zone_id": "SAMPLE-ZONE-1",
                    "name": "Zone d'alerte SAMPLE 1",
                    "in_force_today": {"level": "alerte", "order": SAMPLE_ORDER, "data_date": None},
                    "forecast": {
                        "level": "alerte_renforcee",
                        "horizon_days": 14,
                        "probability": None,
                        "uncertainty": "SAMPLE: no model yet",
                        "data_date": None,
                    },
                    "source": "VigiEau (SAMPLE)",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-0.6, 46.2], [-0.2, 46.2], [-0.2, 46.5], [-0.6, 46.5], [-0.6, 46.2]]],
                },
            },
            {
                "type": "Feature",
                "properties": {
                    "zone_id": "SAMPLE-ZONE-2",
                    "name": "Zone d'alerte SAMPLE 2",
                    "in_force_today": {"level": "vigilance", "order": SAMPLE_ORDER, "data_date": None},
                    "forecast": {
                        "level": "alerte",
                        "horizon_days": 21,
                        "probability": None,
                        "uncertainty": "SAMPLE: no model yet",
                        "data_date": None,
                    },
                    "source": "VigiEau (SAMPLE)",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-0.2, 46.2], [0.2, 46.2], [0.2, 46.5], [-0.2, 46.5], [-0.2, 46.2]]],
                },
            },
        ],
    }


@app.get("/forecast")
def forecast(zone_id: str = "SAMPLE-ZONE-1", today: date | None = None):
    """Threshold-crossing forecast for one zone, 1 to 3 weeks ahead. Computed by our model, never by the LLM."""
    return {
        "sample": True,
        "note": SAMPLE_NOTE,
        "zone_id": zone_id,
        "today": str(today) if today else None,
        "in_force_today": {"level": "alerte", "order": SAMPLE_ORDER, "data_date": None},
        "forecast": [
            {"horizon_days": h, "level": None, "probability": None, "interval": None,
             "uncertainty": "SAMPLE: no model yet"}
            for h in (7, 14, 21)
        ],
        "inputs": [
            {"name": "piezometric level", "value": None, "unit": "m NGF", "source": "Hub'Eau piézométrie", "data_date": None},
            {"name": "river flow", "value": None, "unit": "m3/s", "source": "Hub'Eau hydrométrie", "data_date": None},
        ],
        "validation_2022": {"score": None, "metric": None, "note": "SAMPLE: not computed yet"},
    }


class AskRequest(BaseModel):
    question: str
    profile_id: str | None = None
    parcel_id: str | None = None
    day: date | None = None


@app.post("/ask")
def ask(req: AskRequest):
    """Q&A about what the order allows. The real version calls the Nebius model on the order text."""
    return {
        "sample": True,
        "note": SAMPLE_NOTE,
        "question": req.question,
        "answer": "SAMPLE answer: the assistant is not wired yet. No rule is stated here.",
        "allowed": None,
        "in_force_today": {"level": "alerte", "order": SAMPLE_ORDER, "data_date": None},
        "forecast": {"level": None, "horizon_days": None, "uncertainty": "SAMPLE: no model yet"},
        "citations": [SAMPLE_ORDER],
        "model": None,
        "latency_ms": None,
    }


@app.get("/feed")
def feed(profile_id: str | None = None, today: date | None = None):
    """Update feed: restriction changes and forecast changes, newest first."""
    return {
        "sample": True,
        "note": SAMPLE_NOTE,
        "profile_id": profile_id,
        "items": [
            {
                "id": "sample-1",
                "kind": "restriction_change",
                "zone_id": "SAMPLE-ZONE-1",
                "title": "SAMPLE: zone moves from vigilance to alerte",
                "in_force_from": None,
                "order": SAMPLE_ORDER,
                "data_date": None,
            },
            {
                "id": "sample-2",
                "kind": "forecast_change",
                "zone_id": "SAMPLE-ZONE-2",
                "title": "SAMPLE: alerte likely within 3 weeks",
                "forecast": {"level": "alerte", "horizon_days": 21, "probability": None,
                             "uncertainty": "SAMPLE: no model yet"},
                "data_date": None,
            },
        ],
    }
