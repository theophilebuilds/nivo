"""OpenAI-compatible clients for the Nebius model and the baseline. Keys, base URLs and model ids come from .env only."""

import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
PRICES_FILE = ROOT / "eval" / "prices.json"
USAGE_LOG = ROOT / "data" / "llm_usage.jsonl"
# Budget guard (the person: "stop and ask me before spending more than 20 USD of Nebius credits in total").
# The Nebius price page refuses automated reads, so the guard counts tokens: 5 M tokens = 20 USD even at 4 USD per
# million, far above a "Flash" model's price. Override with NEBIUS_TOKEN_BUDGET in .env once the real price is known.
NEBIUS_TOKEN_BUDGET = int(os.getenv("NEBIUS_TOKEN_BUDGET") or 5_000_000)


class BudgetExceeded(RuntimeError):
    pass


def usage_so_far(prefix="nebius"):
    """Total tokens (prompt + completion) logged for models whose name starts with `prefix`."""
    if not USAGE_LOG.exists():
        return 0
    total = 0
    for line in USAGE_LOG.read_text().splitlines():
        r = json.loads(line)
        if r["name"].startswith(prefix):
            total += (r.get("prompt_tokens") or 0) + (r.get("completion_tokens") or 0)
    return total

MODELS = {
    "nebius": {"key": "NEBIUS_API_KEY", "base_url": "NEBIUS_BASE_URL", "model": "NEBIUS_MODEL"},
    # batch rule extraction from the orders (same key and regional base URL, read from .env only)
    "nebius_extraction": {"key": "NEBIUS_API_KEY", "base_url": "NEBIUS_BASE_URL", "model": "NEBIUS_MODEL_EXTRACTION"},
    # BASELINE_BASE_URL is optional: empty = the OpenAI API (see docs/questions.md)
    "baseline": {"key": "BASELINE_API_KEY", "base_url": "BASELINE_BASE_URL", "model": "BASELINE_MODEL"},
}


def config(name):
    m = MODELS[name]
    return {"api_key": os.getenv(m["key"]), "base_url": os.getenv(m["base_url"]) or None, "model": os.getenv(m["model"])}


def missing(name):
    """Names of the env vars that must be set before calling `name`."""
    c, m = config(name), MODELS[name]
    out = [m["key"]] if not c["api_key"] else []
    out += [m["model"]] if not c["model"] else []
    if name.startswith("nebius") and not c["base_url"]:
        out.append(m["base_url"])
    return out


def prices(name):
    """USD per million tokens, from eval/prices.json (filled in by hand from the providers' price pages)."""
    if not PRICES_FILE.exists():
        return None, None
    data = json.loads(PRICES_FILE.read_text())
    p = data.get(name) or data.get(name.split("_")[0], {})
    return p.get("input_per_million_usd"), p.get("output_per_million_usd")


def chat(name, messages, **kwargs):
    """One chat completion. Returns text, latency (s), token usage and cost (None if prices are unknown)."""
    c = config(name)
    if name.startswith("nebius") and usage_so_far("nebius") >= NEBIUS_TOKEN_BUDGET:
        raise BudgetExceeded(f"Nebius token budget reached ({NEBIUS_TOKEN_BUDGET} tokens): ask the person before going on")
    client = OpenAI(api_key=c["api_key"], base_url=c["base_url"])
    t0 = time.perf_counter()
    resp = client.chat.completions.create(model=c["model"], messages=messages, **kwargs)
    latency = time.perf_counter() - t0
    u = resp.usage
    pin, pout = prices(name)
    cost = (u.prompt_tokens * pin + u.completion_tokens * pout) / 1e6 if (u and pin is not None and pout is not None) else None
    USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(USAGE_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "name": name, "model": c["model"],
                            "prompt_tokens": u.prompt_tokens if u else None,
                            "completion_tokens": u.completion_tokens if u else None, "cost_usd": cost}) + "\n")
    return {"model": c["model"], "text": resp.choices[0].message.content, "latency_s": latency,
            "prompt_tokens": u.prompt_tokens if u else None, "completion_tokens": u.completion_tokens if u else None,
            "cost_usd": cost}
