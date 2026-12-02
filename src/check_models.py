"""Call the Nebius model and the baseline once each; record latency, tokens and cost in docs/model_check.md.

Run: python -m src.check_models
A model whose env vars are missing is skipped and reported as such (nothing is faked).
"""

from datetime import datetime, timezone

from src.llm import ROOT, chat, config, missing

PROMPT = [
    {"role": "system", "content": "Tu réponds en une phrase, en français."},
    {"role": "user", "content": "Qu'est-ce qu'un arrêté sécheresse en France ?"},
]


def run():
    lines = [f"# Model check\n\nRun on {datetime.now(timezone.utc).isoformat(timespec='seconds')} with `python -m src.check_models`.\n",
             "| model | id | status | latency (s) | prompt tokens | completion tokens | cost (USD) |",
             "|---|---|---|---|---|---|---|"]
    for name in ("nebius", "nebius_extraction", "baseline"):
        miss = missing(name)
        if miss:
            lines.append(f"| {name} | {config(name)['model'] or '-'} | SKIPPED: missing {', '.join(miss)} in .env | - | - | - | - |")
            print(f"{name}: skipped, missing {miss}")
            continue
        try:
            r = chat(name, PROMPT, max_tokens=300)
            cost = f"{r['cost_usd']:.6f}" if r["cost_usd"] is not None else "unknown (fill eval/prices.json)"
            lines.append(f"| {name} | {r['model']} | OK | {r['latency_s']:.2f} | {r['prompt_tokens']} | "
                         f"{r['completion_tokens']} | {cost} |")
            print(f"{name}: OK {r['latency_s']:.2f}s, answer: {(r['text'] or '(empty content)')[:120]!r}")
        except Exception as e:  # noqa: BLE001 - report the failure as is
            lines.append(f"| {name} | {config(name)['model']} | FAILED: {type(e).__name__}: {str(e)[:120]} | - | - | - | - |")
            print(f"{name}: FAILED {e}")
    (ROOT / "docs" / "model_check.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    run()
