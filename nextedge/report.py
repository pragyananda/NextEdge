"""Markdown report for a store: verified gaps, the top gap explained, momentum, backtest."""

from __future__ import annotations

import re
from pathlib import Path

from . import evaluate, gaps, openalex, store

ROOT = Path(__file__).resolve().parent.parent


def _md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def write(store_path: str, top: int = 10, offline: bool = False) -> Path:
    db = store.connect(store_path, read_only=True)
    cur = db.cursor()
    info = gaps.corpus_info(cur)
    found = gaps.find_gaps(cur, limit=top, offline=offline)
    best = found[0] if found else None
    ex = gaps.explain(cur, best["a_id"], best["c_id"]) if best else None
    hot = gaps.rising(cur, limit=8)
    db.close()

    works = openalex.fetch_corpus(info["topic"], info["year_from"], info["year_to"], 200, offline=True,
                                  log=lambda *_: None)
    bt = [evaluate.backtest(works, y, k=20) for y in (2019, 2020, 2021, 2022)]

    name = re.sub(r"[^a-z0-9]+", "-", info["topic"].lower()).strip("-")
    out = ROOT / "reports" / f"{name}.md"
    html = ROOT / "reports" / f"{name}-top-gap.html"
    lines = [
        f"# Research gaps in “{info['topic']}”",
        "",
        f"Built {info['built_at']} from {info['papers']:,} papers ({info['year_from']}–{info['year_to']}, "
        f"the 200 most cited per year in OpenAlex): {info['keywords']:,} concepts, {info['authors']:,} authors, "
        f"{info['studied_pairs']:,} studied-together concept pairs.",
        "",
        "## Verified gaps",
        "",
        "Each pair is linked by many bridge concepts in the graph but almost never studied together. "
        "*Global* counts are papers in all of OpenAlex whose title or abstract mentions the concept.",
        "",
        "| # | Status | Concept A | Concept C | Bridges | Global A | Global C | Global both |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, g in enumerate(found, 1):
        v = g.get("global") or {}
        lines.append(f"| {i} | {g['status']} | {_md_escape(g['a'])} | {_md_escape(g['c'])} | {g['bridges']} | "
                     f"{v.get('papers_a', '–'):,} | {v.get('papers_c', '–'):,} | {v.get('papers_both', '–'):,} |")
    if ex:
        v = best["global"]
        lines += [
            "",
            f"## Top gap: {ex['a']['name']} × {ex['c']['name']}",
            "",
            f"{v['papers_a']:,} papers mention *{ex['a']['name']}* and {v['papers_c']:,} mention "
            f"*{ex['c']['name']}*, but only **{v['papers_both']:,}** mention both. "
            f"Interactive view: [`{html.name}`]({html.name})",
            "",
            "Bridges (A – B – C), with the most cited paper behind each hop:",
            "",
        ]
        for b in ex["bridges"]:
            lines.append(f"- **{b['name']}**: {b['a_b']} papers with A, {b['b_c']} with C")
            for side in ("evidence_a_b", "evidence_b_c"):
                for p in b[side][:1]:
                    link = p["doi"] or f"https://openalex.org/{p['id']}"
                    lines.append(f"  - {p['year']} · [{_md_escape(p['title'])}]({link})")
        col = ex["collaborators"]
        lines += ["", "Who could close it:", "",
                  "- Experts on A: " + ", ".join(x["name"] for x in col["experts_a"]),
                  "- Experts on C: " + ", ".join(x["name"] for x in col["experts_c"])]
        if col["intro_path"]:
            lines.append("- Shortest co-author chain: " + " → ".join(col["intro_path"]["chain"]))
        from . import viz
        viz.write_html(ex, html, v)
    lines += ["", "## Momentum", "", "| Concept | Papers | In last 3 years | Since |", "|---|---|---|---|"]
    for r in hot:
        lines.append(f"| {_md_escape(r['name'])} | {r['papers']} | {int(100 * r['recent_share'])}% | {r['first_year']} |")
    lines += [
        "",
        "## Backtest: would NextEdge have seen it coming?",
        "",
        "Graph rebuilt from papers up to the cutoff; precision@20 = share of the top 20 predicted gaps "
        "that were first studied together after the cutoff.",
        "",
        "| Cutoff | NextEdge | Popularity baseline | Random |",
        "|---|---|---|---|",
    ]
    for r in bt:
        lines.append(f"| {r['cutoff']} | {r['precision_at_k']:.0%} | {r['popularity_precision']:.0%} | "
                     f"{r['random_precision']:.1%} |")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    return out
