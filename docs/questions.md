# Open questions and defaults picked during setup

## Decisions (2026-12-02)
- Département: **Vienne (86)**. User: **irrigation co-ops and their farmers**. Both written in CLAUDE.md.
- `h5py` added for the EDO data. OCR: count the scanned Vienne orders first (done, item 13); OCR tool not chosen yet.

Each item: the question, the default I picked to keep going, and whether it needs your decision.

## Setup
1. **CLAUDE.md file name.** It was saved as `CLAUDE (1).md`. Default: renamed to `CLAUDE.md` (the name agents load).
2. **`_pycache_/` in the .gitignore list.** Read as `__pycache__/` (markdown ate the underscores).
3. **Baseline base URL.** CLAUDE.md lists `BASELINE_API_KEY` and `BASELINE_MODEL` but no base URL. Default: added an optional
   `BASELINE_BASE_URL` to `.env.example`; empty = the OpenAI API (so the baseline uses the `openai` SDK too). Decide which baseline (e.g. a GPT model).
4. **Python version.** Machine has Python 3.13 (no 3.11). Default: `.venv` on 3.13, which satisfies "3.11+".
5. **Answer format.** CLAUDE.md gives rules (cite the article, give the data date, separate "in force today" from "forecast",
   forecast with uncertainty) but no JSON schema. Default: every stub returns `in_force_today` {level, order{title, reference,
   article, url}, data_date} apart from `forecast` {level, horizon_days, probability, uncertainty}, plus `sample: true`. Change it in `api/main.py`.
6. **Installed size.** `pymupdf` now pulls `onnxruntime` (~17 MB wheel) on Python 3.13. Not an added dependency, just FYI.

## Models
7. **No keys yet.** No `.env` exists and no key is in the environment, so `python -m src.check_models` skipped both calls
   (see `docs/model_check.md`). Fill `.env` and re-run it.
8. **Token prices.** CLAUDE.md gives no prices. Default: `eval/prices.json` with null values; cost is reported as "unknown"
   until you fill it from the Nebius Token Factory and baseline price pages. I did not invent any price.
9. **Which models?** Nebius model id and baseline (e.g. an OpenAI GPT model) are yours to pick.

## Data
10. **Third candidate département.** Added Charente-Maritime (17): same groundwater system, largest irrigation volumes, shares
    the Marais Poitevin with 79. See `docs/departement.md`. Decision is yours.
11. **"Continuous 2010-2022" definition.** Not given. Default: measurement on ≥ 90 % of days and no gap > 60 days.
12. **Unlisted dependency — EDO.** DECIDED: `h5py` added. CDI extracted for 86 (`data/edo/cdi_2022_86.csv`).
13. **Unlisted dependency — OCR.** Most 2022 restriction orders are scanned PDFs. Options: `ocrmypdf` + Tesseract (system
    install), or a vision model on Nebius Token Factory (also a "model advantage" story). Not installed. Your call.
    DECIDED: count first. Vienne: 85 of 86 restriction orders of 2022 are scanned (83 fully, 2 partly); the 74 in force
    at some point May-Oct 2022 have 895 scanned pages of 905 (median 12 pages per order, max 40). The 6 framework orders
    have text (at most 1 scanned page each, likely the signature). Details: `data/vigieau/scan_count_86.csv`.
14. **Marais Poitevin framework orders return HTTP 403** on VigiEau's storage (79 and 17). Fetch them from the prefectures if 79 is chosen.
15. **SIM2 soil moisture.** Only 2022 downloaded (136 MB/year). Training the forecast on 2010-2021 needs ≈ 1.6 GB more.
    Default: not downloaded; add years in `SIM_YEARS` in `src/collecte/meteofrance.py`.
16. **`restrictions.csv` is current (2026), not 2022.** The 2022 use-by-level rules must come from the 2022 order PDFs.
17. **Zone maps.** Only 2022-08-15 extracted. Zones barely change during a season, so one snapshot is the default; add days
    in `SNAPSHOT_DAYS` in `src/collecte/vigieau.py` if needed.

## WhatsApp bot
18. **Public URL for the webhook.** Twilio must reach `POST /whatsapp/webhook`. Default: a tunnel such as `ngrok http 8000`
    (not installed, unlisted tool); set `TWILIO_WEBHOOK_URL` to the exact URL given to Twilio, or the signature check fails.
19. **No Twilio SDK.** TwiML replies and the REST call to send alerts are plain HTTP (`requests`), so no new dependency.
20. **Who gets answers.** Only `DEMO_WHATSAPP_TO`; any other number gets a "demo only" reply. Feed alerts already sent are
    remembered in `data/whatsapp_sent.json` so they are not sent twice.
21. **Alert trigger.** Feed alerts are sent on demand (`python -m bot.whatsapp_bot` or `POST /whatsapp/send-feed-alerts`), not
    on a schedule. For the demo you can trigger it live when "today" moves.

## Forecast (track A, 2026-12-02)
22. **Zones were redrawn in 2022.** None of the 2018-2021 Vienne zone codes or names exists in 2022 (old zones were named
    after their reference station, new ones after their basin). Default: the forecast predicts each **reference station's
    value** 7/14/21 days ahead (trend + uncertainty band) and compares it to the **2022 framework-order thresholds**;
    trained on station data 2010-2021, validated on 2022 against the real orders. Zone level = level implied by its stations.
23. **Sentinel-2 (Copernicus Data Space).** Not used in track A: needs an account (none available), and CLAUDE.md puts
    satellite tracking out of scope. The EDO Combined Drought Indicator already includes satellite vegetation (fAPAR).
24. **Nebius base URL and model id.** `.env` has the key but `NEBIUS_BASE_URL` and `NEBIUS_MODEL` are empty, and
    `BASELINE_MODEL` too. CLAUDE.md says they come from the Nebius console: please fill them. Track A does not need them;
    the advice comparison does.
25. **Keys moved.** The real keys were in `.env.example` (tracked by git, never committed): moved to `.env` (ignored),
    `.env.example` back to names only.
26. **Map colour.** DECIDED (2026-12-02): the fill is the forecast only (`dryness` = expected level within 21 days / 4,
    `null` when there is no forecast); the level in force is shown apart on each zone (outline thickness + short label
    V / A / AR / C), never mixed into the colour.

## Track B (2026-12-02)
27. **Claude baseline: new dependency `anthropic`.** The Claude docs say to call Claude with the official SDK, not an
    OpenAI-compatible shim, so `anthropic` is added to requirements.txt; `src/llm.py` routes a baseline model id
    starting with `claude-` to it. Default `BASELINE_MODEL=claude-opus-5-5` ("un gros modèle fermé"; $4 / $20 per
    million tokens). Opus 5.5 rejects `temperature`, thinking is always on, effort stays at its default unless
    `BASELINE_EFFORT` is set.
28. **`.env` lost three keys.** `BASELINE_API_KEY`, `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` are no longer in `.env`
    (the file was rewritten at 10:56). The Claude baseline and the WhatsApp alerts cannot run until they are back.
29. **Nebius price unknown.** The Token Factory price page refuses automated reads. Cost for Nebius is "unknown" until
    `eval/prices.json` is filled; meanwhile a token budget (5 M tokens for all Nebius calls, `NEBIUS_TOKEN_BUDGET`)
    stops spending well before 20 USD at any plausible "Flash" price.
30. **What the extraction reads.** 85 of 86 Vienne restriction orders are scans: the rules come from the 5 framework
    orders and the text pages of 2 restriction orders. Zone levels per day already come from VigiEau's CSV.
31. **Accounts.** DECIDED (2026-12-02): no Supabase for the hackathon (CLAUDE.md: real accounts out of scope). Two
    demos (golf, farmer; the dairy stays available) through a "se connecter en tant que…" screen over the fictitious
    demo profiles; Supabase (accounts, sites, subscriptions, alert history) is a pitch slide for after the hackathon.
