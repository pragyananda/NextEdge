"""MCP server: lets any AI agent (Claude Code, Claude Desktop, Cursor, ...) use NextEdge.

Every tool opens the Relate store, answers, and closes it again, so the agent always
reads the current file and nothing holds the single-file lock between calls.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import evaluate, gaps, openalex, store

ROOT = Path(__file__).resolve().parent.parent
STORES = ROOT / "stores"
MAX_ROWS = 100
_default_store = os.environ.get("NEXTEDGE_STORE", str(STORES / "knowledge-graph.rl"))

INSTRUCTIONS = """NextEdge finds research gaps: pairs of concepts that are each well studied, that are
almost never studied together, and that many shared neighbour concepts connect.

Workflow:
1. corpus_info (or list_stores) to see what field is loaded. build_corpus loads a new field.
2. find_gaps for verified gaps. 'open gap' = almost no paper in all of OpenAlex covers both.
3. explain_gap for the bridge concepts, the papers behind every hop, and who could close it.
4. When you write about a gap, cite the evidence papers (DOI) and say how many papers cover
   both concepts. Do not invent papers. Present gaps as hypotheses to check, not as facts.
run_cypher answers anything else; call graph_schema first."""

server = MCPServer("nextedge", instructions=INSTRUCTIONS)


def _store_path(name: str | None) -> str:
    if not name:
        return _default_store
    candidate = (STORES / Path(name).name)
    if candidate.suffix != ".rl":
        candidate = candidate.with_suffix(".rl")
    if not candidate.exists():
        raise ValueError(f"No store named {name!r}. Use list_stores, or build_corpus to create it.")
    return str(candidate)


def _with_cursor(name: str | None, fn):
    db = store.connect(_store_path(name), read_only=True)
    try:
        return fn(db.cursor())
    finally:
        db.close()


@server.tool()
def list_stores() -> list[dict]:
    """List the research fields that have a graph store, with paper counts."""
    out = []
    for p in sorted(STORES.glob("*.rl")):
        db = store.connect(str(p), read_only=True)
        try:
            out.append({"store": p.stem, **gaps.corpus_info(db.cursor())})
        finally:
            db.close()
    return out


@server.tool()
def corpus_info(store_name: str | None = None) -> dict:
    """What the graph contains: topic, years, number of papers, concepts, authors and studied pairs."""
    return _with_cursor(store_name, gaps.corpus_info)


@server.tool()
def find_gaps(top: int = 10, focus: str | None = None, cross_field: bool = False,
              verify: bool = True, store_name: str | None = None) -> list[dict]:
    """Research gaps, best first.

    focus: only gaps involving this concept (name or OpenAlex keyword id).
    cross_field: only gaps that join two different scientific fields.
    verify: check each candidate against all of OpenAlex and drop pairs that are
            already well studied elsewhere (costs one OpenAlex search per new pair).
    """
    return _with_cursor(store_name, lambda cur: gaps.find_gaps(
        cur, limit=min(top, 25), verify_global=verify, focus=focus, cross_field=cross_field))


@server.tool()
def explain_gap(concept_a: str, concept_c: str, store_name: str | None = None) -> dict:
    """Why two concepts form a gap: bridge concepts with the papers behind each hop,
    global paper counts, the top experts on each side and the shortest co-author
    chain that connects them."""
    ex = _with_cursor(store_name, lambda cur: gaps.explain(cur, concept_a, concept_c))
    try:
        ex["global"] = openalex.global_counts(ex["a"]["name"], ex["c"]["name"])
    except openalex.OpenAlexBudgetError as e:
        ex["global"] = openalex.global_counts(ex["a"]["name"], ex["c"]["name"], offline=True)
        ex["note"] = str(e)
    return ex


@server.tool()
def rising_concepts(top: int = 10, store_name: str | None = None) -> list[dict]:
    """Concepts with the most momentum: largest share of their papers in the last three years."""
    return _with_cursor(store_name, lambda cur: gaps.rising(cur, limit=top))


@server.tool()
def backtest(cutoff: int = 2020, k: int = 20, store_name: str | None = None) -> dict:
    """How trustworthy the ranking is: rebuild the graph from papers up to `cutoff`, predict
    the top-k gaps, and measure how many were published after the cutoff, against random
    and popularity baselines."""
    def run(cur):
        info = gaps.corpus_info(cur)
        works = openalex.fetch_corpus(info["topic"], info["year_from"], info["year_to"], 200,
                                      offline=True, log=lambda *_: None)
        return evaluate.backtest(works, cutoff, k=k)
    return _with_cursor(store_name, run)


@server.tool()
def graph_schema(store_name: str | None = None) -> dict:
    """Node labels, relationship types and their properties, for writing run_cypher queries."""
    def run(cur):
        labels = store.query(cur, "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS count")
        rels = store.query(cur, "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS count")
        props = {}
        for row in labels:
            sample = store.query(cur, f"MATCH (n:`{row['label']}`) RETURN keys(n) AS k LIMIT 1")
            props[row["label"]] = sample[0]["k"] if sample else []
        return {"labels": labels, "relationships": rels, "properties": props,
                "notes": "CO_OCCURS(n, years, first_year) links keywords studied in the same paper."}
    return _with_cursor(store_name, run)


@server.tool()
def run_cypher(query: str, store_name: str | None = None) -> dict:
    """Run a read-only Cypher query on the graph (at most 100 rows are returned)."""
    if re.search(r"\b(CREATE|MERGE|DELETE|SET|REMOVE|DROP|LOAD)\b", query, re.I):
        return {"error": "Only read queries are allowed here."}

    def run(cur):
        rows = store.query(cur, query)
        return {"rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS, "row_count": len(rows)}
    try:
        return _with_cursor(store_name, run)
    except Exception as e:  # Relate's errors explain how to fix the query; pass them on
        return {"error": str(e)}


@server.tool()
def build_corpus(topic: str, year_from: int = 2015, year_to: int = 2026, per_year: int = 200) -> dict:
    """Fetch the most-cited papers on `topic` per year from OpenAlex and build a new store.
    Takes about a minute; the result is cached so later builds are offline."""
    name = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
    path = STORES / f"{name}.rl"
    try:
        works = openalex.fetch_corpus(topic, year_from, year_to, min(per_year, 200), log=lambda *_: None)
    except openalex.OpenAlexBudgetError as e:
        return {"error": str(e)}
    if not works:
        return {"error": f"No papers found for {topic!r}."}
    store.build(path, topic, works, year_from, year_to, log=lambda *_: None)
    return {"store": name, "papers": len(works), "next": f"find_gaps(store_name='{name}')"}


@server.prompt()
def research_proposal(concept_a: str, concept_c: str) -> str:
    """Draft a short research proposal for one gap, grounded in the graph's evidence."""
    return (f"Call explain_gap with '{concept_a}' and '{concept_c}'. Using only that evidence, write a "
            "one-page research proposal: the gap in one sentence (with the global paper counts), why the "
            "bridge concepts suggest the two areas should connect (cite the evidence papers by DOI), two "
            "concrete research questions, a first experiment, and which experts could collaborate "
            "(use the introduction path). Mark anything that is your inference rather than evidence.")


def main(store_path: str | None = None) -> None:
    global _default_store
    if store_path:
        _default_store = store_path
    server.run("stdio")


if __name__ == "__main__":
    main()
