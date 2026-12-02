# Open questions and defaults picked during setup

Each item: the question, the default I picked to keep going, and whether it needs your decision.

## Setup
1. **CLAUDE.md file name.** It was saved as `CLAUDE (1).md`. Default: renamed to `CLAUDE.md` (the name agents load).
2. **`_pycache_/` in the .gitignore list.** Read as `__pycache__/` (markdown ate the underscores).
3. **Baseline base URL.** CLAUDE.md lists `BASELINE_API_KEY` and `BASELINE_MODEL` but no base URL. Default: added an optional
   `BASELINE_BASE_URL` to `.env.example`; empty = the OpenAI API (so the baseline uses the `openai` SDK too). Decide which baseline (e.g. a GPT model).
4. **Python version.** Machine has Python 3.13 (no 3.11). Default: `.venv` on 3.13, which satisfies "3.11+".
