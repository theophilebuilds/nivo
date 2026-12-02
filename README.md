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
