# Nivo

Drought-restriction early warning and Q&A assistant for water-dependent farms and businesses (hackathon project).
Scope, rules and stack: see [CLAUDE.md](CLAUDE.md).

## Setup
Copy `.env.example` to `.env` and fill in the keys (never commit `.env`).

```bash
pip install -r requirements.txt
```

## Run
```bash
uvicorn api.main:app --reload --port 8000
```
```bash
cd web && npm install && npm run dev
```

## Data collectors (cached in `data/`)
```bash
python -m src.collecte.hubeau_piezometrie 79 86 17
```
Same for `hubeau_hydrometrie`, `hubeau_prelevements`, `vigieau`, `meteofrance`, `edo` (no département argument), then
`python -m src.collecte.compare_departements 79 86 17`. See `docs/sources.md`.

## Model check
```bash
python -m src.check_models
```

## WhatsApp demo bot (Twilio Sandbox)
The webhook is served by the API at `POST /whatsapp/webhook`; point the Sandbox's "When a message comes in" URL at it
through a tunnel, and set `TWILIO_WEBHOOK_URL` to that exact public URL. Send new feed items to the demo phone:
```bash
python -m bot.whatsapp_bot
```

## Eval and tests
```bash
python eval/run.py
```
```bash
pytest tests/
```

## Docs
- `docs/sources.md` — data sources, parameters, coverage, problems
- `docs/departement.md` — département comparison and recommendation
- `docs/questions.md` — open questions and defaults picked during setup
