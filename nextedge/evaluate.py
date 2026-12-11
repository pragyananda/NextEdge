"""Backtest: would NextEdge have predicted the connections science made later?

For a cutoff year Y we rebuild the graph from papers published up to Y in an
in-memory Relate store, rank the gaps exactly as `nextedge gaps` does, and check
which predicted pairs were first studied together in a paper published after Y.

Baselines over the same candidate pool (eligible concepts, not yet connected, not
near-synonyms):
  random      the base rate: share of all such pairs that got connected later
  popularity  pairs ranked by papers(A) x papers(C) (preferential attachment)
"""

from __future__ import annotations

from itertools import combinations

from . import gaps, store


def _pair(a: str, c: str) -> tuple[str, str]:
    return (a, c) if a < c else (c, a)


def _future_pairs(works: list[dict], cutoff: int) -> set[tuple[str, str]]:
    pairs = set()
    for w in works:
        if w["year"] > cutoff:
            ids = sorted({k["id"] for k in w["keywords"] if k["score"] >= store.MIN_KEYWORD_SCORE})
            pairs.update(combinations(ids, 2))
    return pairs


def backtest(works: list[dict], cutoff: int, k: int = 50, min_papers: int = 8) -> dict:
    past = [w for w in works if w["year"] <= cutoff]
    db = store.build(":memory:", f"backtest<={cutoff}", past, min(w["year"] for w in past), cutoff,
                     log=lambda *_: None)["db"]
    cur = db.cursor()
    future = _future_pairs(works, cutoff)

    predicted = gaps.candidate_gaps(cur, limit=k, min_papers=min_papers)
    hits = [g for g in predicted if _pair(g["a_id"], g["c_id"]) in future]

    eligible = store.query(cur, "MATCH (k:Keyword) WHERE k.papers >= $m "
                                "RETURN k.id AS id, k.name AS name, k.papers AS papers", {"m": min_papers})
    connected = {
        _pair(r["a"], r["c"])
        for r in store.query(cur, "MATCH (a:Keyword)-[:CO_OCCURS]->(c:Keyword) RETURN a.id AS a, c.id AS c")
    }
    pool = []
    for x, y in combinations(eligible, 2):
        p = _pair(x["id"], y["id"])
        if p in connected or gaps._near_synonyms(x["name"], y["name"]):
            continue
        pool.append((p, x["papers"] * y["papers"]))
    db.close()

    base_rate = sum(1 for p, _ in pool if p in future) / max(1, len(pool))
    popular = sorted(pool, key=lambda t: -t[1])[:k]
    pop_precision = sum(1 for p, _ in popular if p in future) / max(1, len(popular))
    precision = len(hits) / max(1, len(predicted))
    return {
        "cutoff": cutoff,
        "train_papers": len(past),
        "test_papers": len(works) - len(past),
        "k": len(predicted),
        "candidate_pool": len(pool),
        "precision_at_k": round(precision, 3),
        "random_precision": round(base_rate, 3),
        "popularity_precision": round(pop_precision, 3),
        "lift_vs_random": round(precision / base_rate, 2) if base_rate else None,
        "lift_vs_popularity": round(precision / pop_precision, 2) if pop_precision else None,
        "examples": [
            {"a": g["a"], "c": g["c"], "bridges": g["bridges"]} for g in hits[:5]
        ],
    }
