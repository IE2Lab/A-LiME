"""Record and inspect human review decisions.

A decision is about a whole paper (target = its DOI) or one result (target =
the IRI of a DataSeries or Measurement node in the knowledge graph). The
decision in force replaces that node's automatic ``alime:reviewStatus`` the
next time the corpus is merged (``build_knowledge_graph.py --merge``).

    python -m libs.monitor.review queue                 # flagged results, with their warnings
    python -m libs.monitor.review set 10.1002/aenm.71422 rejected --note "review article"
    python -m libs.monitor.review set https://.../series/3 accepted
    python -m libs.monitor.review list                  # every decision in force
    python -m libs.monitor.review show 10.1002/aenm.71422   # its full history
"""

from __future__ import annotations

import argparse

from .store import REVIEW_STATUSES, Store

QUEUE_QUERY = """
SELECT ?node ?kind ?doi ?label ?warning WHERE {
  ?node alime:reviewStatus "flagged" ; alime:warning ?warning .
  OPTIONAL { ?node rdfs:label ?label }
  { ?node a alime:DataSeries . BIND("series" AS ?kind)
    ?fig alime:hasSeries ?node . ?paper alime:hasFigure ?fig }
  UNION
  { ?node a alime:Measurement . BIND("measurement" AS ?kind)
    ?cell alime:hasMeasurement ?node . ?paper alime:hasCell ?cell }
  ?paper dcterms:identifier ?doi .
  FILTER NOT EXISTS { ?paper alime:reviewStatus "rejected" }
} ORDER BY ?doi ?node
"""


def _queue(limit: int) -> str:
    from libs.kg import format_table, open_corpus, query

    rows = query(open_corpus(), QUEUE_QUERY)
    if not rows:
        return "Nothing is flagged in the merged corpus (rebuild it with --merge first if in doubt)."
    shown = rows[:limit]
    more = f"\n... {len(rows) - limit} more (use --limit)" if len(rows) > limit else ""
    return format_table(shown) + more


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    setter = sub.add_parser("set", help="Record a decision for a DOI or a node IRI")
    setter.add_argument("target")
    setter.add_argument("status", choices=REVIEW_STATUSES)
    setter.add_argument("--note")
    setter.add_argument("--reviewer")
    sub.add_parser("list", help="Every decision in force")
    show = sub.add_parser("show", help="The full history of one target")
    show.add_argument("target")
    queue = sub.add_parser("queue", help="Results the knowledge graph flagged, with their warnings")
    queue.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)

    store = Store()
    if args.command == "set":
        store.add_review(args.target, args.status, note=args.note, reviewer=args.reviewer)
        print(f"{args.target}: {args.status}. Rebuild the corpus "
              "(python build_knowledge_graph.py --merge) to apply it.")
    elif args.command == "list":
        reviews = store.current_reviews()
        if not reviews:
            print("No review decisions recorded.")
        for target, decision in sorted(reviews.items()):
            note = f" — {decision['note']}" if decision.get("note") else ""
            print(f"{decision['status']:10s} {target}{note}  ({decision['created_at']})")
    elif args.command == "show":
        history = store.review_history(args.target)
        if not history:
            print(f"No decisions recorded for {args.target}.")
        for entry in history:
            note = f" — {entry['note']}" if entry.get("note") else ""
            print(f"{entry['created_at']}  {entry['status']}{note}")
    elif args.command == "queue":
        print(_queue(args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
