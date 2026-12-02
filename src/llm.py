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
    client = OpenAI(api_key=c["api_key"], base_url=c["base_url"])
    t0 = time.perf_counter()
    resp = client.chat.completions.create(model=c["model"], messages=messages, **kwargs)
    latency = time.perf_counter() - t0
    u = resp.usage
    pin, pout = prices(name)
    cost = (u.prompt_tokens * pin + u.completion_tokens * pout) / 1e6 if (u and pin is not None and pout is not None) else None
    return {"model": c["model"], "text": resp.choices[0].message.content, "latency_s": latency,
            "prompt_tokens": u.prompt_tokens if u else None, "completion_tokens": u.completion_tokens if u else None,
            "cost_usd": cost}
