"""nextedge: find research gaps with a Relate graph.

  nextedge build "knowledge graph"          fetch papers from OpenAlex, build the store
  nextedge gaps                             verified gaps, best first
  nextedge explain "A" "C" --html out.html  why A and C are a gap, and who could close it
  nextedge rising                           concepts with the most momentum
  nextedge backtest                         would we have predicted what came next?
  nextedge report                           markdown report + HTML for the top gap
  nextedge cypher "MATCH ..."               run your own read-only Cypher
  nextedge mcp                              serve all of this to an AI agent over MCP
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import evaluate, gaps, openalex, store

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = os.environ.get("NEXTEDGE_STORE", str(ROOT / "stores" / "knowledge-graph.rl"))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _open(path: str, read_only: bool = True):
    if not Path(path).exists():
        sys.exit(f"No store at {path}. Build one first: nextedge build \"<topic>\"")
    db = store.connect(path, read_only=read_only)
    return db, db.cursor()


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def cmd_build(args) -> None:
    path = args.store or str(ROOT / "stores" / f"{slug(args.topic)}.rl")
    print(f"Fetching '{args.topic}' papers {args.year_from}-{args.year_to} from OpenAlex ({args.per_year}/year)")
    works = openalex.fetch_corpus(args.topic, args.year_from, args.year_to, args.per_year, offline=args.offline)
    if not works:
        sys.exit("No papers found (offline mode needs a cached corpus).")
    print(f"Building Relate store {path}")
    store.build(path, args.topic, works, args.year_from, args.year_to)
    print(f"Done. Next: nextedge gaps --store {path}")


def cmd_info(args) -> None:
    db, cur = _open(args.store)
    _print_json(gaps.corpus_info(cur))
    db.close()


def cmd_gaps(args) -> None:
    db, cur = _open(args.store)
    try:
        found = gaps.find_gaps(cur, limit=args.top, verify_global=not args.no_verify, keep_active=args.all,
                               offline=args.offline, max_checks=args.checks, focus=args.focus,
                               cross_field=args.cross_field, min_papers=args.min_papers)
    except ValueError as e:
        sys.exit(str(e))
    db.close()
    if args.json:
        return _print_json(found)
    if not found:
        return print("No gaps found with these settings.")
    for i, g in enumerate(found, 1):
        status = g.get("status", "corpus only").upper()
        print(f"\n{i:>2}. [{status}] {g['a']}  ×  {g['c']}")
        print(f"    {g['bridges']} bridge concepts, score {g['score']}"
              + ("  (cross-field)" if g["cross_field"] else ""))
        print(f"    via: {', '.join(g['via'])}")
        v = g.get("global")
        if v:
            print(f"    all of OpenAlex: {v['papers_a']:,} papers on A, {v['papers_c']:,} on C, "
                  f"only {v['papers_both']:,} on both ({100 * g['global_share']:.2f}% of the smaller)")
    print(f"\nExplain one: nextedge explain \"{found[0]['a']}\" \"{found[0]['c']}\" --html gap.html")


def cmd_explain(args) -> None:
    db, cur = _open(args.store)
    try:
        ex = gaps.explain(cur, args.a, args.c, max_bridges=args.bridges)
    except ValueError as e:
        sys.exit(str(e))
    db.close()
    verified = None
    if not args.offline_verify:
        try:
            verified = openalex.global_counts(ex["a"]["name"], ex["c"]["name"], offline=args.offline)
        except openalex.OpenAlexBudgetError as e:
            print(f"(global counts skipped: {e})", file=sys.stderr)
    ex["global"] = verified
    if args.html:
        from . import viz
        out = viz.write_html(ex, args.html, verified)
        print(f"Wrote {out}", file=sys.stderr)
    if args.json:
        return _print_json(ex)
    a, c = ex["a"], ex["c"]
    print(f"\n{a['name']}  ×  {c['name']}")
    print(f"Studied together in this corpus: {ex['studied_together_in_corpus']} papers")
    if verified:
        print(f"Studied together in all of OpenAlex: {verified['papers_both']:,} papers "
              f"(A alone {verified['papers_a']:,}, C alone {verified['papers_c']:,})")
    print("\nWhy they belong together (A – bridge – C):")
    for b in ex["bridges"]:
        print(f"  • {b['name']}: {b['a_b']} papers with A, {b['b_c']} papers with C")
        for side in ("evidence_a_b", "evidence_b_c"):
            for p in b[side][:1]:
                print(f"      {p['year']} · {p['title'][:90]}  ({p['doi'] or p['id']})")
    col = ex["collaborators"]
    print("\nWho could close it:")
    print("  Experts on A: " + ", ".join(f"{x['name']} ({x['papers']})" for x in col["experts_a"]))
    print("  Experts on C: " + ", ".join(f"{x['name']} ({x['papers']})" for x in col["experts_c"]))
    if col["intro_path"]:
        p = col["intro_path"]
        print("  Introduction path: " + " → ".join(p["chain"]))


def cmd_rising(args) -> None:
    db, cur = _open(args.store)
    rows = gaps.rising(cur, limit=args.top, min_papers=args.min_papers)
    db.close()
    if args.json:
        return _print_json(rows)
    for r in rows:
        print(f"  {r['name']:<45} {r['papers']:>4} papers, {int(100 * r['recent_share'])}% in the last 3 years "
              f"(since {r['first_year']})")


def _corpus_works(cur) -> tuple[dict, list[dict]]:
    info = gaps.corpus_info(cur)
    works = openalex.fetch_corpus(info["topic"], info["year_from"], info["year_to"], 200, offline=True,
                                  log=lambda *_: None)
    if not works:
        sys.exit("The cached corpus for this store is missing (data/cache/works).")
    return info, works


def cmd_backtest(args) -> None:
    db, cur = _open(args.store)
    info, works = _corpus_works(cur)
    db.close()
    results = []
    for cutoff in [int(x) for x in args.cutoffs.split(",")]:
        for k in [int(x) for x in args.k.split(",")]:
            results.append(evaluate.backtest(works, cutoff, k=k, min_papers=args.min_papers))
    if args.json:
        return _print_json(results)
    print(f"Backtest on '{info['topic']}': train on papers up to the cutoff, "
          f"check which predicted gaps were published afterwards\n")
    print(f"{'cutoff':>6} {'k':>4} {'NextEdge':>9} {'popularity':>11} {'random':>7} {'vs random':>10}")
    for r in results:
        print(f"{r['cutoff']:>6} {r['k']:>4} {r['precision_at_k']:>9.0%} {r['popularity_precision']:>11.0%} "
              f"{r['random_precision']:>7.1%} {str(r['lift_vs_random']) + 'x':>10}")
    for k in sorted({r["k"] for r in results}):
        rows = [r for r in results if r["k"] == k]
        mean = lambda key: sum(r[key] for r in rows) / len(rows)
        print(f"  mean precision@{k}: NextEdge {mean('precision_at_k'):.0%}, "
              f"popularity {mean('popularity_precision'):.0%}, random {mean('random_precision'):.1%}")


def cmd_cypher(args) -> None:
    db, cur = _open(args.store)
    try:
        _print_json(store.query(cur, args.query))
    finally:
        db.close()


def cmd_report(args) -> None:
    from . import report
    out = report.write(args.store, top=args.top, offline=args.offline)
    print(f"Wrote {out}")


def cmd_mcp(args) -> None:
    from . import mcp_server
    mcp_server.main(args.store)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="nextedge", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", default=DEFAULT_STORE, help="Relate store (.rl file or directory)")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="fetch a corpus from OpenAlex and build a store")
    b.add_argument("topic")
    b.add_argument("--from", dest="year_from", type=int, default=2015)
    b.add_argument("--to", dest="year_to", type=int, default=2026)
    b.add_argument("--per-year", type=int, default=200)
    b.add_argument("--offline", action="store_true", help="use only cached OpenAlex responses")
    b.add_argument("--store", dest="store", default=None, help="default: stores/<topic>.rl")
    b.set_defaults(func=cmd_build)

    sub.add_parser("info", help="what is in the store").set_defaults(func=cmd_info)

    g = sub.add_parser("gaps", help="verified research gaps, best first")
    g.add_argument("--top", type=int, default=10)
    g.add_argument("--focus", help="only gaps that involve this concept")
    g.add_argument("--cross-field", action="store_true", help="only gaps between different fields")
    g.add_argument("--min-papers", type=int, default=8)
    g.add_argument("--checks", type=int, default=30, help="candidates to verify against OpenAlex")
    g.add_argument("--no-verify", action="store_true", help="skip the global OpenAlex check")
    g.add_argument("--all", action="store_true", help="also show pairs already active elsewhere")
    g.add_argument("--offline", action="store_true", help="use only cached verification counts")
    g.add_argument("--json", action="store_true")
    g.set_defaults(func=cmd_gaps)

    e = sub.add_parser("explain", help="why two concepts are a gap")
    e.add_argument("a")
    e.add_argument("c")
    e.add_argument("--bridges", type=int, default=5)
    e.add_argument("--html", help="write an interactive graph to this file")
    e.add_argument("--offline", action="store_true")
    e.add_argument("--no-verify", dest="offline_verify", action="store_true")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=cmd_explain)

    r = sub.add_parser("rising", help="concepts with the most momentum")
    r.add_argument("--top", type=int, default=10)
    r.add_argument("--min-papers", type=int, default=8)
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_rising)

    t = sub.add_parser("backtest", help="evaluate predictions against what was published later")
    t.add_argument("--cutoffs", default="2019,2020,2021,2022")
    t.add_argument("--k", default="20,50")
    t.add_argument("--min-papers", type=int, default=8)
    t.add_argument("--json", action="store_true")
    t.set_defaults(func=cmd_backtest)

    c = sub.add_parser("cypher", help="run a read-only Cypher query")
    c.add_argument("query")
    c.set_defaults(func=cmd_cypher)

    rep = sub.add_parser("report", help="write a markdown report and an HTML view of the top gap")
    rep.add_argument("--top", type=int, default=10)
    rep.add_argument("--offline", action="store_true")
    rep.set_defaults(func=cmd_report)

    sub.add_parser("mcp", help="run the MCP server (stdio) for AI agents").set_defaults(func=cmd_mcp)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except openalex.OpenAlexBudgetError as e:
        sys.exit(f"\n{e}")


if __name__ == "__main__":
    main()
