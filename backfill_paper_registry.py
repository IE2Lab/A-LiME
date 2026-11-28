"""Build/refresh data/paper_registry.csv from everything already on disk.

Scans the provider output folders (``{elsevier,springer,wiley,openalex,local}_LMB_image``
and the matching manuscript folders), the supplementary manifests under
``data/supplementary/`` and, read-only, the run database ``data/alime.db``.
No network access and no model calls. Safe to re-run: rows recorded by a live
run only have blank columns filled in.

Usage:
    uv run python backfill_paper_registry.py            # write the CSV
    uv run python backfill_paper_registry.py --dry-run  # print what would be written
"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from libs import paper_registry


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--registry", type=Path, default=None,
                        help=f"CSV to write (default: $A_LIME_PAPER_REGISTRY or "
                             f"{paper_registry.DEFAULT_REGISTRY_PATH.relative_to(paper_registry.PROJECT_ROOT)})")
    parser.add_argument("--root", type=Path, default=paper_registry.PROJECT_ROOT,
                        help="Project root holding the *_LMB_* folders and data/")
    parser.add_argument("--db", type=Path, default=None, help="Run database to read (default: <root>/data/alime.db)")
    parser.add_argument("--dry-run", action="store_true", help="Print the rows as CSV instead of writing them")
    args = parser.parse_args(argv)

    rows = paper_registry.backfill(args.root, path=args.registry, db_path=args.db, dry_run=args.dry_run)
    if args.dry_run:
        writer = csv.DictWriter(sys.stdout, fieldnames=paper_registry.COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    else:
        print(f"{len(rows)} paper(s) in {args.registry or paper_registry.registry_path()}")
    for label, column in (("manuscript", "manuscript_source"), ("status", "status"),
                          ("SI extraction", "si_extraction")):
        counts = Counter(row[column] or "-" for row in rows)
        print(f"  {label:14}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
              file=sys.stderr if args.dry_run else sys.stdout)
    return rows


if __name__ == "__main__":
    main()
