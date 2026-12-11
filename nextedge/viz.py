"""Interactive HTML for one gap, drawn with neo4j-viz (the Neo4j Visualization Library)."""

from __future__ import annotations

import html
from pathlib import Path

from neo4j_viz import Node, Relationship, VisualizationGraph

GAP_A, GAP_C, BRIDGE, PAPER, PERSON, MISSING = "#F79767", "#C990C0", "#57C7E3", "#D9D9D9", "#8DCC93", "#E5484D"


def gap_graph(explanation: dict, verified: dict | None = None) -> VisualizationGraph:
    a, c = explanation["a"], explanation["c"]
    nodes = {
        a["id"]: Node(id=a["id"], caption=a["name"], color=GAP_A, size=40,
                      properties={"concept": a["name"], "papers_in_corpus": a["papers"], "field": a["field"]}),
        c["id"]: Node(id=c["id"], caption=c["name"], color=GAP_C, size=40,
                      properties={"concept": c["name"], "papers_in_corpus": c["papers"], "field": c["field"]}),
    }
    rels = []
    both = verified["papers_both"] if verified else explanation["studied_together_in_corpus"]
    where = "in all of OpenAlex" if verified else "in this corpus"
    rels.append(Relationship(source=a["id"], target=c["id"], color=MISSING, width=10, caption_size=2,
                             caption=f"GAP: {both} papers {where}",
                             properties={"type": "MISSING_LINK", "papers_both": both}))

    for b in explanation["bridges"]:
        nodes[b["id"]] = Node(id=b["id"], caption=b["name"], color=BRIDGE, size=26,
                              properties={"concept": b["name"], "role": "bridge"})
        rels.append(Relationship(source=a["id"], target=b["id"], caption=f"{b['a_b']} papers",
                                 width=1 + min(b["a_b"], 12) / 3, properties={"type": "CO_OCCURS", "n": b["a_b"]}))
        rels.append(Relationship(source=b["id"], target=c["id"], caption=f"{b['b_c']} papers",
                                 width=1 + min(b["b_c"], 12) / 3, properties={"type": "CO_OCCURS", "n": b["b_c"]}))
        for side, (x, y) in (("evidence_a_b", (a["id"], b["id"])), ("evidence_b_c", (b["id"], c["id"]))):
            for p in b[side][:1]:
                pid = "paper:" + p["id"]
                if pid not in nodes:
                    nodes[pid] = Node(id=pid, caption=f"{p['year']}: {p['title'][:48]}…", color=PAPER, size=10,
                                      properties={"title": p["title"], "year": p["year"],
                                                  "cited_by": p["cited_by"], "doi": p["doi"]})
                for kid in (x, y):
                    rels.append(Relationship(source=pid, target=kid, caption="HAS_KEYWORD", color="#BBBBBB",
                                             properties={"type": "HAS_KEYWORD"}))

    path = (explanation.get("collaborators") or {}).get("intro_path")
    if path:
        chain = path["chain"]
        for i, name in enumerate(chain):
            nid = "person:" + name
            nodes.setdefault(nid, Node(id=nid, caption=name, color=PERSON, size=16,
                                       properties={"author": name}))
            if i:
                rels.append(Relationship(source="person:" + chain[i - 1], target=nid, caption="CO_AUTHOR",
                                         color=PERSON, properties={"type": "CO_AUTHOR"}))
        rels.append(Relationship(source="person:" + chain[0], target=a["id"], caption="EXPERT_ON", color=PERSON))
        rels.append(Relationship(source="person:" + chain[-1], target=c["id"], caption="EXPERT_ON", color=PERSON))

    return VisualizationGraph(nodes=list(nodes.values()), relationships=rels)


def _panel(explanation: dict, verified: dict | None) -> str:
    a, c = html.escape(explanation["a"]["name"]), html.escape(explanation["c"]["name"])
    if verified:
        line = (f"{verified['papers_a']:,} papers on <b>{a}</b> · {verified['papers_c']:,} on <b>{c}</b> · "
                f"only <b style='color:{MISSING}'>{verified['papers_both']:,}</b> on both (all of OpenAlex)")
    else:
        line = f"studied together in this corpus: {explanation['studied_together_in_corpus']} papers"
    path = (explanation.get("collaborators") or {}).get("intro_path")
    intro = ("<div style='margin-top:6px'>Who could close it: " + " → ".join(html.escape(n) for n in path["chain"])
             + "</div>") if path else ""
    dot = "<span style='display:inline-block;width:10px;height:10px;border-radius:50%;background:{};margin:0 4px 0 10px'></span>{}"
    legend = "".join(dot.format(col, label) for col, label in (
        (GAP_A, "concept A"), (GAP_C, "concept C"), (BRIDGE, "bridge concept"), (PAPER, "evidence paper"),
        (PERSON, "researcher")))
    return (
        "<div style='position:fixed;top:12px;left:12px;z-index:10;max-width:620px;padding:12px 16px;"
        "background:rgba(255,255,255,.94);border:1px solid #ddd;border-radius:10px;"
        "font:14px/1.45 system-ui,sans-serif;color:#222;box-shadow:0 2px 10px rgba(0,0,0,.08)'>"
        f"<div style='font-size:18px;font-weight:600'>NextEdge · {a} × {c}</div>"
        f"<div>{line}</div>{intro}"
        f"<div style='margin-top:6px;font-size:12px;color:#555'>{legend}"
        f"<span style='display:inline-block;width:18px;height:3px;background:{MISSING};margin:0 4px 3px 10px'></span>"
        "the gap</div></div>"
    )


def write_html(explanation: dict, out: str | Path, verified: dict | None = None) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    page = gap_graph(explanation, verified).render(height="100vh", theme="light").data
    page = page.replace("<title>neo4j-viz</title>",
                        f"<title>NextEdge: {html.escape(explanation['a']['name'])} × "
                        f"{html.escape(explanation['c']['name'])}</title>", 1)
    page = page.replace("<body>", "<body style='margin:0'>" + _panel(explanation, verified), 1)
    out.write_text(page)
    return out
