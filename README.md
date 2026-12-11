# Nivo

**Nivo is an assistant for businesses that depend on water.** Its own model predicts drought restrictions up to
3 weeks before they are announced. The assistant warns the business, shows what each water use will be allowed, and
answers its questions by citing the exact article of the official order.

Built for a hackathon, on real public data from one French département (Vienne, 86), replaying the 2022 drought.

![Nivo home screen: one sentence for the week, the parcels on a map, a day-by-day forecast strip and today's rules](presentation/nivo-demo-en.png)

## The problem

In France, a drought restriction lands the day before it applies, as a legal PDF (an *arrêté*). The rules differ by
zone, level, water use and time of day. In Vienne in 2022 alone there were 86 restriction orders, and 85 of them were
scanned PDFs that a computer cannot read. The water-table levels and the official thresholds are public, but nobody
combines them day to day. So a farm, a golf course or a factory finds out about the rule when it already applies.

## A model that sees the drought coming

The core of Nivo is a forecasting model, separate from any LLM. It predicts when the rivers and groundwater that the
orders are based on will cross their official thresholds, 7, 14 and 21 days ahead.

**How it was tested:** the model was trained on 2010-2021 and then tested on 2022, a year it had never seen, against
the **66 real restriction orders** that raised a zone to "alerte" or worse in Vienne that summer.

| | Restrictions it warned about, the day before the order | Median warning time | Warned at least a week ahead |
|---|---|---|---|
| **Nivo model** | **51 of 66** | **11 days** | **44 of 66** |
| Naive trend (today's value + recent slope) | 52 of 66 | 8 days | |
| Persistence (assume nothing changes) | 34 of 66 | 1 day | |

The model warns about as often as a naive trend, but **earlier** (11 days vs 8) and with **far fewer false alarms**
(river flows, 21 days ahead: 15% of its alerts were false, against 52% for the trend). Over every station, horizon and
water type, it beats both baselines on the probability score (Brier) in every case.

**How it works:**
- **Data:** daily groundwater levels and river flows (Hub'Eau), rainfall (Météo-France), soil drought index
  (European Drought Observatory, Copernicus), and the official thresholds written in the framework orders.
- **Model:** LightGBM quantile regression, one per horizon (7/14/21 days) and per water type, trained on 70 stations.
  It predicts the lowest level over the coming days with an uncertainty band. The probability of crossing a threshold
  is read from that band. Its parameters were fixed in advance, with no tuning on 2022.
- **From stations to zones:** each restriction zone gets the probability that it will reach each restriction level,
  from the official reference stations that govern it.

**Honest limits:** about half of the brand-new threshold crossings are still missed. 2022 was an extreme year, so the
90% uncertainty band held the real value only 74-86% of the time, which means the probabilities are overconfident.
Full validation, every zone and every order: [`docs/forecast_validation.md`](docs/forecast_validation.md) (in French).

## What the assistant does

1. **Warns ahead:** a restriction is coming to your area, with how likely it is and when.
2. **Shows what each water use will be allowed** (irrigation, livestock, washing, industrial process...), today and at
   the forecast date, kept clearly apart: what is in force is never mixed with what is forecast.
3. **Answers questions on WhatsApp** in plain words ("Can I run the irrigation reel tomorrow morning?"). It asks a
   follow-up when it is unclear (borehole or river?), then replies with the rule, the exact article of the order and a
   short plan.
4. **Keeps you updated** when a restriction or the forecast changes.

**Where the LLMs are used** (open-weight models served on Nebius Token Factory), and only where a script cannot do the
job:
- **Reading the orders:** DeepSeek extracted 645 rules from 5 framework orders, each one checked word for word against
  the PDF. A vision model (Gemma 3) reads the scanned orders from page images.
- **Understanding the question and reasoning over the rules** into a verdict and a plan.

Code computes every number (forecast, volumes, hours) and checks every citation and every figure before an answer is
sent. On a first set of 40 test questions (expected answers still in draft), the assistant cited the right article 97%
of the time, against 37% for a keyword script.

## What is real and what is demo

- **Real:** the 2022 data, the restriction orders, the thresholds, the forecast and its validation, the use of the models.
- **Demo:** one département, the 2022 summer replayed from a chosen "today", fictitious businesses (a farm, a golf
  course, an industrial site) on real parcels, no real accounts. WhatsApp runs on the Twilio sandbox.

## Run it

Python 3.11+ and Node.js. Copy `.env.example` to `.env` and fill in your own keys (never commit `.env`).

```bash
pip install -r requirements.txt
```
```bash
uvicorn api.main:app --reload --port 8000
```
```bash
cd web && npm install && npm run dev
```

The API reads the small exported dataset in `demo_data/` (set `NIVO_DATA_DIR=demo_data`), so the map and the forecast
work without downloading anything. The assistant needs a Nebius Token Factory key.

<details>
<summary>Rebuild the data and the forecast from scratch</summary>

```bash
python -m src.collecte.hubeau_piezometrie 79 86 17
```
Same for `hubeau_hydrometrie`, `hubeau_prelevements`, `vigieau`, `meteofrance`, `edo` (no département argument). Then,
in this order:
```bash
python -m src.forecast.features 86
```
```bash
python -m src.regles.seuils 86
```
```bash
python -m src.forecast.model 86
```
Data sources and coverage: [`docs/sources.md`](docs/sources.md).
</details>

Tests and evaluation:
```bash
pytest tests/
```
```bash
python eval/run.py
```

## Repository map

| Path | What it holds |
|---|---|
| `src/forecast/` | The drought forecast: features, LightGBM model, threshold crossing |
| `src/regles/` | Thresholds decoded from the framework orders |
| `src/collecte/` | Collectors for the public data (Hub'Eau, VigiEau, Météo-France, EDO) |
| `src/assistant/` | The assistant: reading orders, allocation per water use, Q&A, update feed |
| `api/` | FastAPI backend serving zones, forecast, allocation, Q&A and feed |
| `bot/` | WhatsApp bot (Twilio) |
| `web/` | Next.js frontend |
| `eval/` | Test questions and the evaluation against a baseline |
| `demo_data/` | Small exported dataset the API runs on |
| `docs/` | Validation reports, data sources, design notes |

## License

[MIT](LICENSE)
