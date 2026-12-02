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
    # reading scanned orders (page images): a vision-language model; same key; NEBIUS_BASE_URL_VISION only if it is
    # served from another region than NEBIUS_BASE_URL
    "nebius_vision": {"key": "NEBIUS_API_KEY", "base_url": "NEBIUS_BASE_URL_VISION", "model": "NEBIUS_MODEL_VISION",
                      "base_url_fallback": "NEBIUS_BASE_URL"},
    # Baseline: a model id starting with "claude-" is called with the official anthropic SDK (BASELINE_BASE_URL unused);
    # any other id goes through the openai SDK (BASELINE_BASE_URL empty = the OpenAI API). See docs/questions.md.
    "baseline": {"key": "BASELINE_API_KEY", "base_url": "BASELINE_BASE_URL", "model": "BASELINE_MODEL"},
}


def config(name):
    m = MODELS[name]
    base = os.getenv(m["base_url"]) or (os.getenv(m["base_url_fallback"]) if m.get("base_url_fallback") else None)
    return {"api_key": os.getenv(m["key"]), "base_url": base or None, "model": os.getenv(m["model"])}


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
    if c["model"].startswith("claude-"):
        text, latency, ptok, ctok = _chat_anthropic(c, messages, **kwargs)
    else:
        client = OpenAI(api_key=c["api_key"], base_url=c["base_url"])
        t0 = time.perf_counter()
        resp = client.chat.completions.create(model=c["model"], messages=messages, **kwargs)
        latency = time.perf_counter() - t0
        text = resp.choices[0].message.content
        ptok = resp.usage.prompt_tokens if resp.usage else None
        ctok = resp.usage.completion_tokens if resp.usage else None
    pin, pout = prices(name)
    cost = (ptok * pin + ctok * pout) / 1e6 if (ptok is not None and ctok is not None and pin is not None
                                                and pout is not None) else None
    USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(USAGE_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "name": name, "model": c["model"],
                            "prompt_tokens": ptok, "completion_tokens": ctok, "cost_usd": cost}) + "\n")
    return {"model": c["model"], "text": text, "latency_s": latency,
            "prompt_tokens": ptok, "completion_tokens": ctok, "cost_usd": cost}


def _chat_anthropic(c, messages, **kwargs):
    """Claude baseline through the official anthropic SDK. OpenAI-style messages: 'system' entries become the system
    parameter. temperature and response_format are dropped (Claude Opus 5.5 rejects sampling parameters; JSON is asked
    for in the prompt, as for Nebius). Thinking is always on for Opus 5.5; effort stays at its default unless
    BASELINE_EFFORT is set. max_tokens leaves room for thinking (completion tokens include it and are billed)."""
    import anthropic

    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    msgs = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
    params = {"model": c["model"], "max_tokens": max(int(kwargs.get("max_tokens") or 0), 16000), "messages": msgs}
    if system:
        params["system"] = system
    if os.getenv("BASELINE_EFFORT"):
        params["output_config"] = {"effort": os.getenv("BASELINE_EFFORT")}
    client = anthropic.Anthropic(api_key=c["api_key"])
    t0 = time.perf_counter()
    resp = client.messages.create(**params)
    latency = time.perf_counter() - t0
    if resp.stop_reason == "refusal":
        text = None
    else:
        text = "".join(b.text for b in resp.content if b.type == "text")
    return text, latency, resp.usage.input_tokens, resp.usage.output_tokens
