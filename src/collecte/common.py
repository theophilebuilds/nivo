"""Shared download helpers for the collectors. Every download is cached in data/ and never fetched twice."""

import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DEFAULT_DEPTS = ["79", "86", "17"]

session = requests.Session()
session.headers["User-Agent"] = "nivo-hackathon-collector/0.1"


def get(url, params=None, timeout=120, tries=4, stream=False):
    """GET with retries. Raises the last error after `tries` failures."""
    last = None
    for i in range(tries):
        try:
            r = session.get(url, params=params, timeout=timeout, stream=stream)
            if r.status_code in (200, 206):
                return r
            if r.status_code == 429 or r.status_code >= 500:
                last = RuntimeError(f"HTTP {r.status_code} on {r.url}")
                time.sleep(2 * (i + 1))
                continue
            raise RuntimeError(f"HTTP {r.status_code} on {r.url}: {r.text[:300]}")
        except requests.RequestException as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last


def download(url, path: Path, timeout=(30, 120)):
    """Download `url` to `path` unless it is already there. Returns the path."""
    path = Path(path)
    if path.exists() and path.stat().st_size > 0:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    with get(url, timeout=timeout, stream=True) as r:
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    tmp.rename(path)
    return path


def hubeau_all(url, params, path: Path, max_pages=200):
    """Fetch every page of a Hub'Eau endpoint (follows `next`), cache the list of records as JSON."""
    path = Path(path)
    if path.exists():
        return json.loads(path.read_text())
    records, next_url, next_params, pages = [], url, dict(params), 0
    count = None
    while next_url and pages < max_pages:
        body = get(next_url, params=next_params).json()
        count = body.get("count", count)
        records.extend(body.get("data", []))
        next_url, next_params, pages = body.get("next"), None, pages + 1
    if next_url:
        print(f"  WARNING: stopped after {max_pages} pages, {len(records)}/{count} records: {url}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False))
    return records


def depts_from_argv():
    return sys.argv[1:] or DEFAULT_DEPTS
