"""The rules table: one row = what one order says about one water use, at given alert levels, in given zones.

Shared contract between the batch extraction (src/assistant/extract.py, the model reads the orders ONCE) and the answer
step (src/assistant/answer.py, code selects rows; the model only writes the answer from them). Validated with pydantic;
`python -m src.assistant.schema` writes the JSON Schema to docs/rules_schema.json.
"""

import json
from datetime import date
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parents[2]


class Level(str, Enum):
    vigilance = "vigilance"
    alerte = "alerte"
    alerte_renforcee = "alerte_renforcee"
    crise = "crise"


class WaterUse(str, Enum):
    irrigation_agricole = "irrigation_agricole"          # irrigation of crops, any method unless stated
    micro_irrigation = "micro_irrigation"                # goutte-à-goutte / micro-aspersion when the order singles it out
    abreuvement = "abreuvement"                          # watering animals
    prelevement_agricole_autre = "prelevement_agricole_autre"  # other farm withdrawals (washing equipment, etc.)
    arrosage_jardins_espaces_verts = "arrosage_jardins_espaces_verts"
    golfs_terrains_sport = "golfs_terrains_sport"
    lavage_vehicules = "lavage_vehicules"
    remplissage_piscines = "remplissage_piscines"
    nettoyage_voiries_facades = "nettoyage_voiries_facades"
    fontaines = "fontaines"
    industrie = "industrie"
    eau_potable = "eau_potable"
    tous_prelevements = "tous_prelevements"              # a measure on every withdrawal in the zone
    autre = "autre"


class UserType(str, Enum):
    exploitation_agricole = "exploitation_agricole"
    particulier = "particulier"
    entreprise = "entreprise"
    collectivite = "collectivite"


class Measure(str, Enum):
    interdit = "interdit"            # forbidden (possibly with exceptions)
    restreint = "restreint"          # allowed with limits (volume cut, time slots, days)
    autorise = "autorise"            # explicitly allowed / exempted
    sensibilisation = "sensibilisation"  # information, voluntary restraint only


class TimeSlot(BaseModel):
    start: str = Field(pattern=r"^\d{2}:\d{2}$", description="HH:MM, local time")
    end: str = Field(pattern=r"^\d{2}:\d{2}$", description="HH:MM, local time; may be before start (overnight)")


class Source(BaseModel):
    doc_type: str = Field(pattern=r"^(arrete_cadre|arrete_restriction)$")
    doc_id: str = Field(description="VigiEau id of the order, e.g. 29791")
    doc_numero: str = Field(description="number of the order as VigiEau lists it")
    pdf: str = Field(description="path under data/, e.g. data/vigieau/pdf/86/cadre_29791.pdf")
    page: int = Field(ge=1, description="1-based page of the PDF")
    article: str = Field(min_length=1, description="article / annex as written, e.g. 'Article 5', 'Annexe 2'")
    source_excerpt: str = Field(min_length=10, max_length=600, description="verbatim text of the page backing the row")
    extraction_method: str = Field(default="text", pattern=r"^(text|vision)$",
                                   description="'text': excerpt checked verbatim against the PDF text layer; 'vision': "
                                               "read by a vision model on a scanned page image (excerpt is the model's "
                                               "transcription, not verifiable against a text layer)")


class RuleRow(BaseModel):
    rule_id: str
    source: Source
    zone_codes: list[str] = Field(description="VigiEau 2022 zone codes (75_86_XXXX) the row applies to; empty only if "
                                              "applies_to_all_zones")
    applies_to_all_zones: bool = Field(description="true when the text applies to every zone of the order")
    zone_text: str | None = Field(default=None, description="zone / reference point as written")
    resource_types: list[str] = Field(default_factory=list,
                                      description="'SUP' (river / surface water withdrawals) and/or 'SOU' (groundwater "
                                                  "withdrawals) when the order distinguishes them; empty = both")
    levels: list[Level] = Field(min_length=1)
    water_use: WaterUse
    use_text: str = Field(min_length=1, description="the use as written in the order")
    user_types: list[UserType] = Field(default_factory=list, description="empty = every user")
    measure: Measure
    measure_text: str = Field(min_length=1, description="the measure as written (short)")
    volume_reduction_pct: int | None = Field(default=None, ge=0, le=100)
    time_slots_allowed: list[TimeSlot] = Field(default_factory=list)
    time_slots_forbidden: list[TimeSlot] = Field(default_factory=list)
    days_rule: str | None = Field(default=None, description="e.g. '3 jours/7', as written")
    period_text: str | None = Field(default=None, description="season the row applies to, as written")
    start_date: date | None = None
    end_date: date | None = None
    exceptions: str | None = None

    @field_validator("resource_types")
    @classmethod
    def _resources(cls, v):
        for r in v:
            if r not in ("SUP", "SOU"):
                raise ValueError(f"resource type must be SUP or SOU, not {r}")
        return v

    @field_validator("zone_codes")
    @classmethod
    def _codes(cls, v):
        for c in v:
            if not c.startswith("75_86_"):
                raise ValueError(f"not a Vienne 2022 zone code: {c}")
        return v


class RulesTable(BaseModel):
    rows: list[RuleRow]


def write_schema(path=ROOT / "docs" / "rules_schema.json"):
    Path(path).write_text(json.dumps(RulesTable.model_json_schema(), ensure_ascii=False, indent=2))
    return path


if __name__ == "__main__":
    print(write_schema())
