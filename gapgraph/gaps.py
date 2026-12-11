"""Gap detection on the Relate graph.

A *gap* is a pair of research concepts (A, C) that are each well studied, that are
never studied together, but that are linked through many shared neighbours B
(A-B and B-C are both studied). This is Swanson's ABC model of literature-based
discovery; the ranking is Adamic-Adar (shared neighbours, rare ones weigh more),
the classic link-prediction score.

Corpus gaps are then checked against all of OpenAlex so that a pair which is only
missing from our sample, not from science, is dropped.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from . import openalex, store

# score = adamic_adar x log(popularity) x momentum. Chosen by backtest (see evaluate.py):
# structure alone or popularity alone each predict later connections worse than the product.
GAP_QUERY = """
MATCH (a:Keyword)-[r1:CO_OCCURS]-(b:Keyword)-[r2:CO_OCCURS]-(c:Keyword)
WHERE a.papers >= $min_papers AND c.papers >= $min_papers AND a.id < c.id
  AND ($focus IS NULL OR a.id = $focus OR c.id = $focus)
  AND NOT (a)-[:CO_OCCURS]-(c)
WITH a, c, b, toFloat(r1.n * r2.n) / log(b.degree + 1) AS strength
ORDER BY strength DESC
WITH a, c, count(b) AS bridges, sum(1.0 / log(b.degree + 1)) AS adamic_adar,
     collect(b.name)[..5] AS via
WHERE bridges >= $min_bridges
WITH a, c, bridges, adamic_adar, via,
     (a.recent + 1.0) / (a.papers + 1) + (c.recent + 1.0) / (c.papers + 1) AS momentum
RETURN a.id AS a_id, a.name AS a, a.field AS a_field, a.papers AS a_papers,
       c.id AS c_id, c.name AS c, c.field AS c_field, c.papers AS c_papers,
       bridges, via, adamic_adar, momentum,
       adamic_adar * log(toFloat(a.papers) * c.papers) * momentum AS score
ORDER BY score DESC
LIMIT $limit
"""


def _tokens(name: str) -> set[str]:
    return {re.sub(r"s$", "", t) for t in re.findall(r"[a-z0-9]+", name.lower())}


def _near_synonyms(a: str, c: str) -> bool:
    """'knowledge graphs' vs 'medical knowledge graph': one is a refinement of the other."""
    ta, tc = _tokens(a), _tokens(c)
    return ta <= tc or tc <= ta


def resolve(cur, name_or_id: str) -> dict | None:
    """Find a keyword by OpenAlex id or (case-insensitive) name."""
    rows = store.query(
        cur,
        "MATCH (k:Keyword) WHERE k.id = $q OR toLower(k.name) = toLower($q) "
        "RETURN k.id AS id, k.name AS name, k.papers AS papers, k.field AS field LIMIT 1",
        {"q": name_or_id},
    )
    if rows:
        return rows[0]
    rows = store.query(
        cur,
        "MATCH (k:Keyword) WHERE toLower(k.name) CONTAINS toLower($q) "
        "RETURN k.id AS id, k.name AS name, k.papers AS papers, k.field AS field "
        "ORDER BY k.papers DESC LIMIT 1",
        {"q": name_or_id},
    )
    return rows[0] if rows else None


def candidate_gaps(cur, limit: int = 50, min_papers: int = 8, min_bridges: int = 2,
                   focus: str | None = None, cross_field: bool = False) -> list[dict]:
    """Structural gaps inside the corpus graph, best first."""
    focus_id = None
    if focus:
        k = resolve(cur, focus)
        if not k:
            raise ValueError(f"No keyword matching {focus!r} in this graph")
        focus_id = k["id"]
    rows = store.query(cur, GAP_QUERY, {
        "min_papers": min_papers, "min_bridges": min_bridges,
        "focus": focus_id, "limit": limit * 3,
    })
    out = []
    for r in rows:
        if _near_synonyms(r["a"], r["c"]):
            continue
        if cross_field and r["a_field"] == r["c_field"]:
            continue
        for key in ("score", "adamic_adar", "momentum"):
            r[key] = round(r[key], 3)
        r["cross_field"] = r["a_field"] != r["c_field"]
        out.append(r)
        if len(out) >= limit:
            break
    return out


def classify(g: dict) -> str:
    """Label a gap from its global OpenAlex counts."""
    v = g.get("global")
    if not v:
        return "unverified"
    share = g["global_share"]
    if v["papers_both"] == 0 or share < 0.005:
        return "open gap"
    if share < 0.02:
        return "under-explored"
    return "active elsewhere"


def verify(gaps: list[dict], offline: bool = False, workers: int = 6) -> list[dict]:
    """Attach global counts. share = papers on both / papers on the smaller concept."""

    def one(g):
        try:
            v = openalex.global_counts(g["a"], g["c"], offline=offline)
        except openalex.OpenAlexBudgetError:
            v = openalex.global_counts(g["a"], g["c"], offline=True)  # cached counts only
        g["global"] = v
        g["global_share"] = round(v["papers_both"] / max(1, min(v["papers_a"], v["papers_c"])), 4) if v else None
        g["status"] = classify(g)
        return g

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, gaps))


def find_gaps(cur, limit: int = 10, verify_global: bool = True, keep_active: bool = False,
              offline: bool = False, max_checks: int = 30, **kw) -> list[dict]:
    """Corpus gaps, verified globally; 'active elsewhere' pairs are dropped unless keep_active.

    At most `max_checks` candidates are verified (each new pair costs one OpenAlex search).
    """
    cands = candidate_gaps(cur, limit=max(limit, max_checks) if verify_global else limit, **kw)
    if not verify_global:
        return cands[:limit]
    verified = verify(cands[:max_checks], offline=offline)
    out = [g for g in verified if keep_active or g["status"] != "active elsewhere"]
    rank = {"open gap": 0, "under-explored": 1, "unverified": 2, "active elsewhere": 3}
    out.sort(key=lambda g: (rank[g["status"]], -g["score"]))
    return out[:limit]


def explain(cur, a: str, c: str, max_bridges: int = 5) -> dict:
    """Why (A, C) is a gap: the bridge concepts, the papers behind each hop, and who could close it."""
    ka, kc = resolve(cur, a), resolve(cur, c)
    if not ka or not kc:
        raise ValueError(f"Unknown keyword: {a if not ka else c!r}")
    direct = store.query(
        cur,
        "MATCH (a:Keyword {id: $a})-[r:CO_OCCURS]-(c:Keyword {id: $c}) RETURN r.n AS n",
        {"a": ka["id"], "c": kc["id"]},
    )
    bridges = store.query(
        cur,
        "MATCH (a:Keyword {id: $a})-[r1:CO_OCCURS]-(b:Keyword)-[r2:CO_OCCURS]-(c:Keyword {id: $c}) "
        "RETURN b.id AS id, b.name AS name, r1.n AS a_b, r2.n AS b_c "
        "ORDER BY toFloat(r1.n * r2.n) / log(b.degree + 1) DESC LIMIT $k",
        {"a": ka["id"], "c": kc["id"], "k": max_bridges},
    )
    paper_q = (
        "MATCH (x:Keyword {id: $x})<-[:HAS_KEYWORD]-(p:Paper)-[:HAS_KEYWORD]->(y:Keyword {id: $y}) "
        "RETURN p.id AS id, p.title AS title, p.year AS year, p.cited_by AS cited_by, p.doi AS doi "
        "ORDER BY p.cited_by DESC LIMIT 2"
    )
    for b in bridges:
        b["evidence_a_b"] = store.query(cur, paper_q, {"x": ka["id"], "y": b["id"]})
        b["evidence_b_c"] = store.query(cur, paper_q, {"x": b["id"], "y": kc["id"]})
    return {
        "a": ka, "c": kc,
        "studied_together_in_corpus": direct[0]["n"] if direct else 0,
        "bridges": bridges,
        "collaborators": collaborators(cur, ka["id"], kc["id"]),
    }


def experts(cur, kid: str, k: int = 3) -> list[dict]:
    return store.query(
        cur,
        "MATCH (:Keyword {id: $k})<-[:HAS_KEYWORD]-(p:Paper)<-[:WROTE]-(x:Author) "
        "WITH x, count(p) AS papers, sum(p.cited_by) AS citations "
        "RETURN x.id AS id, x.name AS name, papers, citations "
        "ORDER BY papers DESC, citations DESC LIMIT $n",
        {"k": kid, "n": k},
    )


def collaborators(cur, a_id: str, c_id: str) -> dict:
    """Top experts on each side, and the shortest co-author chain that connects them."""
    ea, ec = experts(cur, a_id), experts(cur, c_id)
    best = None
    for x in ea:
        for y in ec:
            if x["id"] == y["id"]:
                continue
            rows = store.query(
                cur,
                "MATCH p = shortestPath((x:Author {id: $x})-[:WROTE*..6]-(y:Author {id: $y})) "
                "RETURN length(p) AS hops, [n IN nodes(p) WHERE n:Author | n.name] AS chain",
                {"x": x["id"], "y": y["id"]},
            )
            if rows and (best is None or rows[0]["hops"] < best["hops"]):
                best = {"from": x["name"], "to": y["name"], **rows[0]}
    return {"experts_a": ea, "experts_c": ec, "intro_path": best}


def rising(cur, limit: int = 10, min_papers: int = 8) -> list[dict]:
    """Concepts whose share of the last three years' papers is highest (momentum)."""
    return store.query(
        cur,
        "MATCH (k:Keyword) WHERE k.papers >= $m "
        "RETURN k.id AS id, k.name AS name, k.papers AS papers, k.recent AS recent, "
        "       round(100.0 * k.recent / k.papers) / 100 AS recent_share, k.first_year AS first_year "
        "ORDER BY recent_share DESC, papers DESC LIMIT $n",
        {"m": min_papers, "n": limit},
    )


def corpus_info(cur) -> dict:
    info = store.query(cur, "MATCH (c:Corpus) RETURN c.topic AS topic, c.year_from AS year_from, "
                            "c.year_to AS year_to, c.papers AS papers, c.built_at AS built_at")
    counts = store.query(
        cur,
        "MATCH (k:Keyword) WITH count(k) AS keywords "
        "MATCH (a:Author) WITH keywords, count(a) AS authors "
        "MATCH ()-[r:CO_OCCURS]->() RETURN keywords, authors, count(r) AS studied_pairs",
    )
    return {**(info[0] if info else {}), **(counts[0] if counts else {})}
