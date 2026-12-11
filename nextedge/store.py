"""Load an OpenAlex corpus into a Relate graph.

Graph model
-----------
(:Paper {id, title, year, cited_by, doi})
(:Keyword {id, name, papers, first_year, recent, degree, field})
(:Topic {id, name, subfield})-[:IN_FIELD]->(:Field {name})
(:Author {id, name})-[:WROTE]->(:Paper)
(:Paper)-[:HAS_KEYWORD {score}]->(:Keyword)
(:Paper)-[:IN_TOPIC]->(:Topic)
(:Paper)-[:CITES]->(:Paper)                       only when both papers are in the corpus
(:Keyword)-[:CO_OCCURS {n, years, first_year}]->(:Keyword)   derived: studied together
(:Corpus {topic, year_from, year_to, papers, built_at})
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import relate

BATCH = 500
MIN_KEYWORD_SCORE = 0.3  # OpenAlex keyword confidence; below this the tags are noisy


def connect(path: str | Path, read_only: bool = False):
    return relate.connect(str(path), read_only=read_only)


def query(cur, cypher: str, params: dict | None = None) -> list[dict]:
    cur.execute(cypher, params or {})
    return [dict(r) for r in cur.fetchall()]


def _batched(rows: list, size: int = BATCH):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


SCHEMA = [
    "CREATE INDEX IF NOT EXISTS FOR (p:Paper) ON (p.id)",
    "CREATE INDEX IF NOT EXISTS FOR (k:Keyword) ON (k.id)",
    "CREATE INDEX IF NOT EXISTS FOR (k:Keyword) ON (k.name)",
    "CREATE INDEX IF NOT EXISTS FOR (a:Author) ON (a.id)",
    "CREATE INDEX IF NOT EXISTS FOR (t:Topic) ON (t.id)",
    "CREATE INDEX IF NOT EXISTS FOR (f:Field) ON (f.name)",
]


def ingest(cur, works: list[dict], log=print) -> None:
    """Write papers and their relationships, then derive the keyword co-occurrence graph."""
    for stmt in SCHEMA:
        cur.execute(stmt)

    papers = [
        {"id": w["id"], "title": w["title"], "year": w["year"], "cited_by": w["cited_by"], "doi": w["doi"]}
        for w in works
    ]
    for chunk in _batched(papers):
        cur.execute(
            "UNWIND $rows AS r MERGE (p:Paper {id: r.id}) "
            "SET p.title = r.title, p.year = r.year, p.cited_by = r.cited_by, p.doi = r.doi",
            {"rows": chunk},
        )

    kw_links, keywords = [], {}
    for w in works:
        for k in w["keywords"]:
            if k["score"] >= MIN_KEYWORD_SCORE:
                keywords[k["id"]] = k["name"]
                kw_links.append({"pid": w["id"], "kid": k["id"], "score": k["score"]})
    for chunk in _batched([{"id": i, "name": n} for i, n in keywords.items()]):
        cur.execute("UNWIND $rows AS r MERGE (k:Keyword {id: r.id}) SET k.name = r.name", {"rows": chunk})
    for chunk in _batched(kw_links):
        cur.execute(
            "UNWIND $rows AS r MATCH (p:Paper {id: r.pid}), (k:Keyword {id: r.kid}) "
            "MERGE (p)-[h:HAS_KEYWORD]->(k) SET h.score = r.score",
            {"rows": chunk},
        )
    log(f"  {len(papers)} papers, {len(keywords)} keywords, {len(kw_links)} keyword links")

    topics = [dict(pid=w["id"], **w["topic"]) for w in works if w.get("topic")]
    for chunk in _batched(topics):
        cur.execute(
            "UNWIND $rows AS r "
            "MERGE (t:Topic {id: r.id}) SET t.name = r.name, t.subfield = r.subfield "
            "MERGE (f:Field {name: r.field}) SET f.domain = r.domain "
            "MERGE (t)-[:IN_FIELD]->(f) "
            "WITH r, t MATCH (p:Paper {id: r.pid}) MERGE (p)-[:IN_TOPIC]->(t)",
            {"rows": chunk},
        )

    authorship = [{"pid": w["id"], "aid": a["id"], "name": a["name"]} for w in works for a in w["authors"]]
    for chunk in _batched(authorship):
        cur.execute(
            "UNWIND $rows AS r MERGE (a:Author {id: r.aid}) SET a.name = r.name "
            "WITH r, a MATCH (p:Paper {id: r.pid}) MERGE (a)-[:WROTE]->(p)",
            {"rows": chunk},
        )

    ids = {w["id"] for w in works}
    cites = [{"src": w["id"], "dst": ref} for w in works for ref in w["refs"] if ref in ids]
    for chunk in _batched(cites):
        cur.execute(
            "UNWIND $rows AS r MATCH (s:Paper {id: r.src}), (d:Paper {id: r.dst}) MERGE (s)-[:CITES]->(d)",
            {"rows": chunk},
        )
    log(f"  {len(authorship)} authorships, {len(cites)} in-corpus citations")

    derive(cur, log=log)


def derive(cur, log=print) -> None:
    """Keyword-level graph: what has been studied together, and how much."""
    cur.execute("MATCH ()-[r:CO_OCCURS]->() DELETE r")
    cur.execute(
        "MATCH (a:Keyword)<-[:HAS_KEYWORD]-(p:Paper)-[:HAS_KEYWORD]->(b:Keyword) "
        "WHERE a.id < b.id "
        "WITH a, b, collect(p.year) AS years, min(p.year) AS first_year "
        "CREATE (a)-[:CO_OCCURS {n: size(years), years: years, first_year: first_year}]->(b)"
    )
    max_year = query(cur, "MATCH (p:Paper) RETURN max(p.year) AS y")[0]["y"]
    cur.execute(
        "MATCH (k:Keyword)<-[:HAS_KEYWORD]-(p:Paper) "
        "WITH k, count(p) AS n, min(p.year) AS first_year, "
        "     sum(CASE WHEN p.year >= $recent_from THEN 1 ELSE 0 END) AS recent "
        "SET k.papers = n, k.first_year = first_year, k.recent = recent",
        {"recent_from": max_year - 2},
    )
    cur.execute(
        "MATCH (k:Keyword) OPTIONAL MATCH (k)-[r:CO_OCCURS]-() WITH k, count(r) AS d SET k.degree = d"
    )
    cur.execute(
        "MATCH (k:Keyword)<-[:HAS_KEYWORD]-(:Paper)-[:IN_TOPIC]->(:Topic)-[:IN_FIELD]->(f:Field) "
        "WITH k, f.name AS field, count(*) AS n ORDER BY n DESC "
        "WITH k, collect(field)[0] AS field SET k.field = field"
    )
    stats = query(cur, "MATCH ()-[r:CO_OCCURS]->() RETURN count(r) AS pairs")[0]
    log(f"  {stats['pairs']} studied-together keyword pairs (CO_OCCURS)")


def build(path: str | Path, topic: str, works: list[dict], year_from: int, year_to: int, log=print) -> dict:
    """Build a fresh store at `path` (a .rl single file, a directory, or ':memory:')."""
    path = str(path)
    if path != ":memory:":
        p = Path(path)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
        p.parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    cur = db.cursor()
    t0 = time.time()
    ingest(cur, works, log=log)
    cur.execute(
        "MERGE (c:Corpus {topic: $topic}) "
        "SET c.year_from = $year_from, c.year_to = $year_to, c.papers = $papers, c.built_at = $built_at",
        {"topic": topic, "year_from": year_from, "year_to": year_to, "papers": len(works),
         "built_at": time.strftime("%Y-%m-%d")},
    )
    db.commit()
    log(f"  built in {time.time() - t0:.1f}s")
    if path == ":memory:":
        return {"db": db}
    db.close()
    return {}
