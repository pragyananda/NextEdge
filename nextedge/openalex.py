"""OpenAlex client with an on-disk cache.

Every response is trimmed to the fields NextEdge uses and written under
data/cache/, so a corpus can be rebuilt offline and judges never need an API key.
Set OPENALEX_API_KEY to use your own free key instead of the shared daily budget.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

import requests

API = "https://api.openalex.org"
FIELDS = "id,title,publication_year,cited_by_count,doi,topics,keywords,referenced_works,authorships"
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"
MAX_AUTHORS = 12


def _short(openalex_id: str | None) -> str | None:
    """'https://openalex.org/keywords/graph-neural-networks' -> 'graph-neural-networks'."""
    return openalex_id.rstrip("/").rsplit("/", 1)[-1] if openalex_id else None


def trim(work: dict) -> dict:
    """Keep only what the graph needs; cuts a 200-paper page from ~3 MB to ~300 KB."""
    topic = (work.get("topics") or [None])[0]
    return {
        "id": _short(work["id"]),
        "title": (work.get("title") or "").strip(),
        "year": work.get("publication_year"),
        "cited_by": work.get("cited_by_count") or 0,
        "doi": work.get("doi"),
        "keywords": [
            {"id": _short(k["id"]), "name": k["display_name"], "score": round(k.get("score") or 0, 3)}
            for k in work.get("keywords") or []
        ],
        "topic": None
        if not topic
        else {
            "id": _short(topic["id"]),
            "name": topic["display_name"],
            "subfield": topic["subfield"]["display_name"],
            "field": topic["field"]["display_name"],
            "domain": topic["domain"]["display_name"],
        },
        "refs": [_short(r) for r in work.get("referenced_works") or []],
        "authors": [
            {"id": _short(a["author"]["id"]), "name": a["author"].get("display_name") or ""}
            for a in (work.get("authorships") or [])[:MAX_AUTHORS]
            if a.get("author") and a["author"].get("id")
        ],
    }


class OpenAlexBudgetError(RuntimeError):
    pass


BUDGET_HELP = (
    "OpenAlex's free daily budget for your network is used up (it resets at midnight UTC). "
    "Get a free key at https://openalex.org/settings/api and run `export OPENALEX_API_KEY=...`, "
    "or add --offline to work from the cached data in this repo."
)


def _get(path: str, params: dict, retries: int = 4) -> dict:
    headers = {}
    key = os.environ.get("OPENALEX_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    for attempt in range(retries):
        resp = requests.get(f"{API}{path}", params=params, headers=headers, timeout=60)
        if resp.status_code in (402, 429) and "budget" in resp.text.lower():
            raise OpenAlexBudgetError(BUDGET_HELP)
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        resp.raise_for_status()
        return resp.json()
    resp.raise_for_status()
    return resp.json()


def _cache_path(kind: str, params: dict) -> Path:
    digest = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]
    return CACHE / kind / f"{digest}.json"


def fetch_year(topic: str, year: int, per_year: int = 200, offline: bool = False) -> list[dict]:
    """Most-cited papers on `topic` (title/abstract match) published in `year`."""
    params = {
        "filter": f"title_and_abstract.search:{topic},publication_year:{year}",
        "sort": "cited_by_count:desc",
        "per_page": min(per_year, 200),
        "select": FIELDS,
    }
    path = _cache_path("works", params)
    if path.exists():
        return json.loads(path.read_text())["results"]
    if offline:
        return []
    data = _get("/works", params)
    results = [trim(w) for w in data.get("results", [])]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"params": params, "count": data["meta"]["count"], "results": results}))
    return results


def fetch_corpus(topic: str, year_from: int, year_to: int, per_year: int = 200,
                 offline: bool = False, log=print) -> list[dict]:
    """Year-sliced corpus so every year is represented (needed for honest backtests)."""
    seen: dict[str, dict] = {}
    for year in range(year_from, year_to + 1):
        works = fetch_year(topic, year, per_year, offline=offline)
        for w in works:
            if w["id"] and w["year"]:
                seen.setdefault(w["id"], w)
        log(f"  {year}: {len(works)} papers")
    return list(seen.values())


# --- global verification: is a gap a real gap across ALL of science? ---------
# Phrase search over the title and abstract of every OpenAlex work. Keyword tags are
# too sparse for this (about 7 per paper), so they undercount how often two ideas meet.

_VERIFY_FILE = CACHE / "verify.json"
_lock = threading.Lock()


def _verify_cache() -> dict:
    return json.loads(_VERIFY_FILE.read_text()) if _VERIFY_FILE.exists() else {}


def _phrase(name: str) -> str:
    """'ontology (information science)' -> '"ontology"': the qualifier is not in paper text."""
    clean = re.sub(r"\s*\([^)]*\)", "", name).replace('"', "").strip()
    return '"' + clean + '"'


def count_search(expr: str, offline: bool = False) -> int | None:
    """Number of works whose title or abstract matches `expr` (cached forever)."""
    with _lock:
        cache = _verify_cache()
    if expr in cache:
        return cache[expr]
    if offline:
        return None
    data = _get("/works", {"filter": f"title_and_abstract.search:{expr}", "per_page": 1, "select": "id"})
    n = data["meta"]["count"]
    with _lock:
        cache = _verify_cache()
        cache[expr] = n
        _VERIFY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _VERIFY_FILE.write_text(json.dumps(cache, indent=0, sort_keys=True))
    return n


def global_counts(name_a: str, name_c: str, offline: bool = False) -> dict | None:
    """Papers across all of OpenAlex that mention A, mention C, and mention both."""
    a = count_search(_phrase(name_a), offline)
    c = count_search(_phrase(name_c), offline)
    both = count_search(f"{_phrase(name_a)} AND {_phrase(name_c)}", offline)
    if None in (a, c, both):
        return None
    return {"papers_a": a, "papers_c": c, "papers_both": both}
