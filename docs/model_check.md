# Model check

Run on 2026-12-02T09:57:12+00:00 with `python -m src.check_models`.

| model | id | status | latency (s) | prompt tokens | completion tokens | cost (USD) |
|---|---|---|---|---|---|---|
| nebius | deepseek-ai/DeepSeek-V4.1-Flash-1017-fast | OK | 1.86 | 54 | 149 | unknown (fill eval/prices.json) |
| nebius_extraction | deepseek-ai/DeepSeek-V4.1-Flash-1017-fast | OK | 1.28 | 54 | 131 | unknown (fill eval/prices.json) |
| baseline | - | SKIPPED: missing BASELINE_API_KEY, BASELINE_MODEL in .env | - | - | - | - |
