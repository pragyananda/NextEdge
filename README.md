# NextEdge

**Predict the next edge in science.** Find the research questions nobody has asked yet: concepts that science keeps connecting through everything around them, but never to each other.

NextEdge turns a research field into a Relate graph of papers, concepts, authors and citations. It then finds pairs of concepts that are each well studied and linked by dozens of shared neighbour concepts, yet almost never studied together. Every gap is checked against all ~250M works in OpenAlex, explained with the papers behind each hop, paired with the researchers who could close it, and served to AI agents over MCP.

```text
$ nextedge explain "hallucination mitigation" "knowledge graph completion"

hallucination mitigation  ×  knowledge graph completion
Studied together in all of OpenAlex: 0 papers (A alone 821, C alone 2,224)

Why they belong together (A – bridge – C):
  • knowledge graphs: 31 papers with A, 19 papers with C
      2024 · Reasoning on Graphs: Faithful and Interpretable Large Language Model Reasoning
      2021 · A Survey on Knowledge Graphs: Representation, Acquisition, and Applications
  • question answering: 6 papers with A, 5 papers with C
  ...
Who could close it:
  Experts on A: Bryan Hooi (2), Shirui Pan (2), Yuan-Fang Li (2)
  Experts on C: Zhiyuan Liu (9), Huajun Chen (8), Maosong Sun (6)
  Introduction path: Bryan Hooi → Shumin Deng → Huajun Chen
```

## Use case

A literature review takes PhD students, researchers and R&D teams weeks, and its most valuable output is the gap: what has not been done. Existing tools show the neighbourhood of one paper (Connected Papers, ResearchRabbit) or summarise papers with an LLM (Elicit). None of them answers "which two ideas in my field should meet but haven't?" from the structure of the field itself, with evidence you can check.

The relationships that matter:

- **Paper → concept** (`HAS_KEYWORD`): what each paper is about.
- **Concept ↔ concept** (`CO_OCCURS`): which ideas have been studied together, how often and since when. This is the field's map.
- **The missing edge**: concepts A and C with no `CO_OCCURS` between them but many two-hop paths A → B → C. This is Swanson's ABC model of literature-based discovery, and finding it is a graph traversal, not a text search.
- **Author → paper** (`WROTE`): the experts on each side of a gap and the shortest co-author chain between them, so a gap comes with the people who could close it.

## How it uses Relate

- **Mode: single file** (`stores/knowledge-graph.rl`), plus **in memory** (`:memory:`) for backtests.
- **Why this mode:** a field's graph is a portable research artifact. One 27 MB `.rl` file sits in this repo, opens with no server, can be shared like a dataset, and is what the CLI, the MCP server and your own Python read. The backtest rebuilds a time-sliced graph (papers up to a cutoff year) for every run; that graph is throwaway, so it lives in `:memory:` and costs nothing to clean up.
- **What the graph models:**

```text
(:Paper {id, title, year, cited_by, doi})
(:Keyword {id, name, papers, first_year, recent, degree, field})
(:Author {id, name})-[:WROTE]->(:Paper)
(:Paper)-[:HAS_KEYWORD {score}]->(:Keyword)
(:Paper)-[:IN_TOPIC]->(:Topic {name, subfield})-[:IN_FIELD]->(:Field {name, domain})
(:Paper)-[:CITES]->(:Paper)
(:Keyword)-[:CO_OCCURS {n, years, first_year}]->(:Keyword)      derived in Cypher
(:Corpus {topic, year_from, year_to, papers, built_at})
```

The heart of NextEdge is one Cypher query run in-process by Relate ([nextedge/gaps.py](nextedge/gaps.py)):

```cypher
MATCH (a:Keyword)-[r1:CO_OCCURS]-(b:Keyword)-[r2:CO_OCCURS]-(c:Keyword)
WHERE a.papers >= $min_papers AND c.papers >= $min_papers AND a.id < c.id
  AND NOT (a)-[:CO_OCCURS]-(c)                         // never studied together
WITH a, c, b, toFloat(r1.n * r2.n) / log(b.degree + 1) AS strength
ORDER BY strength DESC
WITH a, c, count(b) AS bridges, sum(1.0 / log(b.degree + 1)) AS adamic_adar,
     collect(b.name)[..5] AS via
WITH a, c, bridges, adamic_adar, via,
     (a.recent + 1.0) / (a.papers + 1) + (c.recent + 1.0) / (c.papers + 1) AS momentum
RETURN a.name, c.name, bridges, via,
       adamic_adar * log(toFloat(a.papers) * c.papers) * momentum AS score
ORDER BY score DESC
```

Relate also does the rest of the graph work: the `CO_OCCURS` layer is derived with one aggregation query, the co-author introduction path is a `shortestPath` over `WROTE`, and the MCP server exposes read-only Cypher whose errors (with a caret under the mistake) let an agent fix its own query.

## Does it work? A backtest

A gap finder is only useful if its gaps are real. To test that, NextEdge rebuilds the graph from papers published up to a cutoff year, predicts the top gaps, and checks how many were first studied together in a paper published **after** the cutoff. Two baselines get the same candidate pool: random pairs, and popularity (pairs of the most-published concepts).

| Cutoff | NextEdge precision@20 | Popularity | Random |
|---|---|---|---|
| 2019 | 45% | 45% | 7.7% |
| 2020 | 60% | 35% | 5.4% |
| 2021 | 55% | 35% | 4.5% |
| 2022 | 40% | 30% | 3.1% |
| **Mean** | **50%** | **36%** | **5.2%** |

At k = 50 the mean is 36% against 30% (popularity) and 5.2% (random). Graph structure alone (Adamic-Adar over the bridges) was roughly level with popularity, at 39% mean precision@20. Multiplying structure by popularity and momentum is what pulls clearly ahead. Reproduce with `nextedge backtest`.

## Setup and run

Prerequisites: Python 3.10+. No database server, no API key, no network needed for the commands below: the store and the OpenAlex responses it was built from are in the repo.

```bash
git clone https://github.com/pragyananda/NextEdge && cd NextEdge
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

nextedge info                       # what is in the graph
nextedge gaps --offline             # verified gaps, best first
nextedge explain "hallucination mitigation" "knowledge graph completion" --html gap.html
nextedge rising                     # concepts with the most momentum
nextedge backtest                   # the evaluation above
nextedge report --offline           # reports/knowledge-graph.md + an interactive HTML view
nextedge cypher "MATCH (k:Keyword {name: 'GraphRAG'})-[r:CO_OCCURS]-(o)
                 RETURN o.name AS concept, r.n AS papers ORDER BY papers DESC LIMIT 5"
```

`--html` writes an interactive graph drawn with [neo4j-viz](https://neo4j.com/docs/python-graph-visualization/current/): the two concepts, the bridges, the evidence papers, the researchers, and the missing edge in red.

**A new field** (needs network; about a minute):

```bash
nextedge build "microplastics"      # writes stores/microplastics.rl
nextedge --store stores/microplastics.rl gaps
```

OpenAlex gives every IP address a small free daily budget. For more, get a free key at [openalex.org/settings/api](https://openalex.org/settings/api) and `export OPENALEX_API_KEY=...`.

### Use it from an AI agent (MCP)

```bash
claude mcp add nextedge -- "$(pwd)/.venv/bin/nextedge" mcp     # Claude Code
```

or in Claude Desktop / Cursor:

```json
{ "mcpServers": { "nextedge": { "command": "/absolute/path/to/NextEdge/.venv/bin/nextedge", "args": ["mcp"] } } }
```

Tools: `list_stores`, `corpus_info`, `find_gaps`, `explain_gap`, `rising_concepts`, `backtest`, `graph_schema`, `run_cypher` (read-only, max 100 rows), `build_corpus`. Prompt: `research_proposal(concept_a, concept_c)`, which drafts a one-page proposal for a gap using only the graph's evidence. Then ask your agent: *"What are the open gaps in knowledge graph research, and who could work on the top one?"*

## Where the data lives

| Path | What |
|---|---|
| `stores/knowledge-graph.rl` | The Relate store: 2,400 papers, 8,622 concepts, 9,204 authors, 56,858 studied-together pairs, 11,367 citations |
| `data/cache/works/*.json` | The OpenAlex responses it was built from (trimmed), so `nextedge build ... --offline` reproduces the store exactly |
| `data/cache/verify.json` | Global paper counts used to verify gaps |
| `reports/knowledge-graph.md` | Generated report: verified gaps, the top gap explained, momentum, backtest |
| `reports/knowledge-graph-top-gap.html` | Interactive view of the top gap |

Open the store yourself:

```python
import relate
db = relate.connect("stores/knowledge-graph.rl", read_only=True)
print(db.execute("MATCH (p:Paper)-[:HAS_KEYWORD]->(k:Keyword {name: 'GraphRAG'}) RETURN p.title, p.year").fetchall())
```

## How it works

```mermaid
flowchart LR
  OA[OpenAlex API] -->|200 most-cited papers per year| C[(data/cache)]
  C --> B[nextedge build]
  B -->|UNWIND ... MERGE| R[(Relate store .rl)]
  R -->|Cypher: A–B–C with no A–C| G[candidate gaps]
  G -->|phrase search, all of OpenAlex| V[verified gaps]
  R -->|shortestPath over WROTE| P[who could close it]
  V --> CLI[CLI / report / neo4j-viz HTML]
  V --> MCP[MCP server → AI agents]
  C -->|papers ≤ cutoff, :memory:| BT[backtest]
```

1. **Build.** For each year, fetch the 200 most-cited papers whose title or abstract matches the topic. Load papers, keywords (OpenAlex confidence ≥ 0.3), topics, fields, authors and in-corpus citations with batched `UNWIND … MERGE`. Derive `CO_OCCURS` in Cypher.
2. **Find.** Run the gap query above. Drop near-synonym pairs ("knowledge graphs" vs "medical knowledge graph").
3. **Verify.** For each candidate, count papers in all of OpenAlex whose title or abstract mentions A, C, and both. A pair is an **open gap** when fewer than 0.5% of the smaller concept's papers mention the other, **under-explored** below 2%, and is dropped as **active elsewhere** above that. This removes pairs that are only missing from the sample.
4. **Explain.** Bridges ranked by strength with a penalty for hub concepts, the most-cited paper behind each hop, the top experts on each side, and the shortest co-author chain between them.

## Limitations

- Concepts are OpenAlex's machine-assigned keywords, so some names are noisy or overlap.
- The corpus is the most-cited work per year, which favours influential papers over the long tail.
- Verification uses exact phrases, so synonyms ("RAG" for "retrieval-augmented generation") are missed and global counts are lower bounds. Treat a gap as a hypothesis to check, which is how the MCP server tells agents to present it.
- The score was chosen on this field's backtest. Validating it on other fields is the next step.

## Roadmap

- Validate the score on fields outside computer science (biomedicine, climate, social science).
- Synonym-aware verification using OpenAlex keyword ids together with phrase search.
- An in-browser explorer on Relate's WebAssembly build: share a field's `.rl` file and explore it with nothing installed.
- Alerts when a gap you track gets its first paper.

## License

Apache-2.0. Paper metadata comes from [OpenAlex](https://openalex.org) (CC0). Built with [Relate by Neo4j](https://relatedb.ai).
