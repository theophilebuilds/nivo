# Open questions and defaults picked during setup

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
