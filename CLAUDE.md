# Nivo - agents giude
#
## What this is
A hackathon project, built in about 6 hours. It is an assistant for businesses that depend on water: irrigating farms, golf courses, industrial sites, car washes. It does four things:
1. Warns them before a drought restriction hits their area, 1 to 3 weeks ahead.
2. Shows, per zone and per water use, what is allowed today and what will be allowed at the forecast date (water allocation view), with the withdrawal volumes concerned.
3. Answers their questions about what the restriction allows them to do, citing the exact article of the official order (arrêté).
4. Keeps them updated when a restriction or a forecast changes.

## Hackathon rules and judjing
Challenge rule: the product must use at least one open-weight model served through Nebius Token Factory, and show a measurable advantage (quality, speed, cost, control or adaptability) against a reasonable baseline. The user needs to be clearly defined, and I need to show the business aspects (market, how can I turn it into a real business).

Here is everything judges are waiting for and how much it count for: 
- **Product and user value (25%)**: works and solves a real problem for its user
- **Problem and company potential (20%)**: pain, market size, willingness to pay, could become a company
- **Measurable model advantage (20%)**: proven edge from open models / Token Factory vs a baseline (quality, cost, latency, control, adaptability)
- **Technical execution and Token Factory use (20%)**: solid, reliable architecture with real use of open models on Nebius Token Factory
- **Demo clarity (10%)**: short live demo that shows what it does and why it matters
- **Responsible design (5%)**: safety, privacy and misuse handled for the context

## Vision
Today, drought restrictions in France land the day before they apply. They come as legal PDFs, different for every département, zone, level, water use and time slot. The thresholds and the water-table levels are public, but nobody combines them day to day. We do: our own forecast, built from aggregated public data, plus an assistant that turns the order into a clear answer for one farm or one business.
I want to make it work in Europe, not necessarly for the hackathon (we can fake it). A universal data layer (Copernicus) plus local rule layers, one per country, read by the model in each language.

## Source of truth
- **Rules:** the official text of the restriction order (arrêté) and of the framework order (arrêté-cadre). Never paraphrase a rule without citing its article.
- **Numbers:** Hub'Eau (water tables, river flows, withdrawals), VigiEau (alert zones and current restrictions), Météo-France open data (rain, soil moisture), Copernicus (European Drought Observatory, Sentinel-2). Each number keeps its source and its date.
- **Expected answers:** `eval/questions.jsonl`.
- **Scope:** this file.

## Speed rules
- Working > clean. No refactors unless broken.
- Ask before adding a dependency.
- Tests only on core logic:
  - parcel → alert zone → order in force;
  - rule extraction from the order;
  - threshold-crossing forecast;
  - eval scoring.
- Cache every download in `data/`. Never download the same thing twice.

## Product rules (never break)
- Never invent a number, a threshold, a date or a rule. If the data is missing, say so.
- Every answer cites the article of the order and the date of the data it uses.
- Always separate "in force today" from "forecast". A forecast always comes with its uncertainty.
- The model never computes the forecast. It reads it and explains it.
- No API key in the code or in git. Keys live in `.env` only.

## Scope
**In:**
- one département: Vienne (86) (comparison in `docs/departement.md`);
- the 2022 summer replayed from a chosen "today" date;
- 2 or 3 demo farms or businesses with their parcels;
- the forecast and its 2022 validation score;
- The forecast is per framework-order reference station, not per historical alert zone, because the Vienne zones were redrawn in 2022 (`docs/questions.md` item 22). The API serves 2022 only: `/zones` and `/forecast` return 400 for any other year. Piezometer thresholds are mostly depths, so compare them with `-profondeur_nappe`.
- the Q&A assistant;
- the update feed;
- the eval against the baseline.

**Out:**
- the rest of France and Europe (pitch slide only);
- yearly satellite impact tracking;
- billing;
- real accounts.

**Fake (and say so in the UI):**
- No auth: a single demo user, switchable between the demo profiles.
- Parcels are hardcoded for the demo profiles.
- notifications are shown in the app's feed, and sent on WhatsApp through the Twilio WhatsApp Sandbox to the demo phone only. No real customer messaging.
- "Today" is a date picker over 2022, not the real date.
- Baseline results may be precomputed by `eval/run.py`.

## User
Businesses that depend on water and draw it themselves (river or groundwater): irrigating farms, golf courses, industrial sites, car washes. Demo profiles (fictitious): one irrigating farm, one golf course, one industrial site. The user needs three things:
- to know early that a restriction is coming, and what it will allow for each of their water uses;
- to ask "can I do X on site Y on day Z?";
- to be told when something changes.

## Interface
Not decided yet. For the setup only: create the four pages (Map, Feed, Assistant, Benchmark) as empty shells with a plain layout and placeholder content, wired to the stub API. No design work, no styling choices beyond shadcn/ui defaults, until I write this section.
- **Look:** clean and sober, with one accent colour, readable on a laptop screen during the demo.

## Stack and exact commands
- **Backend:** Python 3.11+, FastAPI, pandas, LightGBM or scikit-learn, geopandas/shapely, pymupdf, openai SDK (Nebius Token Factory is OpenAI-compatible; base URL and model id come from the Nebius console).
- **Frontend:** Next.js (TypeScript), Tailwind, shadcn/ui, MapLibre or react-leaflet for the map.
- **Env (`.env`, never committed):**
  - `NEBIUS_API_KEY`, `NEBIUS_BASE_URL`, `NEBIUS_MODEL`
  - `BASELINE_API_KEY`, `BASELINE_MODEL`
  - TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM, DEMO_WHATSAPP_TO
- **Commands:**
  - `pip install -r requirements.txt`
  - `uvicorn api.main:app --reload --port 8000`
  - `cd web && npm install && npm run dev`
  - `python eval/run.py`
  - `pytest tests/`
  - `python -m src.forecast.features 86` → data/features/stations_86.csv; then `python -m src.regles.seuils 86` → data/regles/seuils_86.csv; then `python -m src.forecast.model 86` (~95 s) → data/forecast/. Run in this order; the model needs the other two.
  - `src.regles.seuils` decodes 4 of the 6 Vienne framework-order PDFs by matching glyph outlines against the macOS Arial fonts (`FONT_DIRS` in seuils.py). On a machine without those fonts, the thresholds come out wrong or contain U+FFFD.

## Tests
- Core logic only (see Speed rules).
- `eval/run.py` is the definition of done: 40 real questions with the right answer taken from the orders, written before running any model. It reports accuracy, cited-article rate, cost per 1,000 questions and mean latency, for Nebius and for the baseline.

## Agents and loops
- The main session is the orchestrator. It assigns tasks, merges and keeps this file up to date.
- Agents (from `~/agents-config`, installed in `.claude/agents/`, never edited here):
  - `builder` (Opus): builds ONE task from a full brief (Objective, Files, Forbidden, Done when, Return, Milestone), runs its own checks, reports. Loop limit: stops and reports after 2 real attempts at the same problem; refuses an incomplete brief.
  - `tester` (Sonnet): milestones only. Does it run? PASS / FAIL with evidence; writes test files only. Loop limit: round 1 only, never re-run after the critic's fixes.
  - `critic` (Opus): milestones only, after the tester. Is it what was asked? GOOD / NEEDS WORK; read-only. Loop limit: max 2 rounds, a fresh critic each round; no GOOD after round 2 = not approved, hand back to the person.
  - `context` (Sonnet): after a milestone is committed, checks CLAUDE.md / AGENTS.md; proposes a minimal diff. Loop limit: one proposal per milestone, applies only approved items when resumed.
- Max 2 loops per agent before it reports back (builder: 2 attempts; critic: 2 rounds; tester and context: 1 run). The main session stops a setup step after 3 failures. An agent that is stuck reports instead of looping.

@AGENTS.md
