"""Repair SMILES lookup failures logged by a pipeline run.

    python -m libs.repair                      # latest run with failures, dry run
    python -m libs.repair --run 11 --no-llm    # deterministic stages only
    python -m libs.repair --all --write        # every logged failure; store verified results
    python -m libs.repair --doi 10.1002/batt.70496 --llm-model qwen3.8:27b
    python -m libs.repair --apply-report reports/smiles_repair/<run>.json   # store a reviewed dry run

Without ``--write`` or ``--apply-report`` nothing outside
``reports/smiles_repair/`` is changed. Only ``resolved`` and
``non_molecular`` results are stored; ``needs_review`` ones never are.
"""

from __future__ import annotations

import argparse
import os
import sys


def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="python -m libs.repair", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--run", type=int, action="append", help="run id (repeatable); default: latest")
    scope.add_argument("--all", action="store_true", help="every logged SMILES failure")
    parser.add_argument("--doi", action="append", help="limit to these DOIs (repeatable)")
    parser.add_argument("--no-llm", action="store_true", help="skip the model stage")
    parser.add_argument("--llm-model", help="override A_LIME_LLM_MODEL for this run")
    parser.add_argument("--max-steps", type=int, default=6, help="model steps per name (default 6)")
    parser.add_argument("--write", action="store_true",
                        help="store verified results in data/paper_name_resolutions.json")
    parser.add_argument("--db", help="monitor database (default data/alime.db)")
    parser.add_argument("--apply-report", metavar="JSON",
                        help="store the accepted results of a saved report and exit (no lookups)")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    # The lookups below must not log fresh issues into the run being repaired.
    os.environ["A_LIME_MONITOR"] = "off"

    if args.apply_report:
        from .runner import load_report, save_accepted
        results = load_report(args.apply_report)
        path = save_accepted(results)
        accepted = sum(r.accepted for r in results)
        print(f"Stored {accepted} accepted result(s) of {len(results)} in {path}" if path
              else "The report has no accepted results.")
        return 0

    from libs.monitor.store import Store
    from .runner import (collect_failures, latest_run_with_failures, repair_failures, save_accepted,
                         summarize, write_report)

    store = Store(args.db) if args.db else Store()
    # A DOI names the paper, whichever run (or none: download_and_extract.py
    # alone does not open one) logged its failures.
    run_ids = None if args.all or (args.doi and not args.run) else (args.run or [latest_run_with_failures(store)])
    failures, stats = collect_failures(store, run_ids=run_ids, dois=args.doi)
    print(f"{sum(map(len, failures.values()))} distinct name(s) in {len(failures)} paper(s) "
          f"from {stats.get('issues', 0)} issue(s); skipped {stats.get('no_doi', 0)} without a DOI")
    if not failures:
        return 0

    llm, model = None, None
    if not args.no_llm:
        if args.llm_model:
            os.environ["A_LIME_LLM_MODEL"] = args.llm_model
        from libs.llm import build_text_llm
        llm = build_text_llm()
        model = getattr(llm, "model", None) or getattr(llm, "model_name", None) or os.getenv("A_LIME_LLM_MODEL")

    results = repair_failures(failures, store=store, llm=llm, max_steps=args.max_steps)
    label = "all" if args.all else "run-" + "-".join(str(r) for r in run_ids)
    json_path, md_path = write_report(results, {"label": label, "model": model, "run_ids": run_ids,
                                                "dois": args.doi, "issue_stats": stats})
    summary = summarize(results)
    print(f"\nAccepted {summary['accepted']} of {summary['still_failing_before_repair']} still-failing "
          f"name(s); outcomes: {summary['by_outcome']}")
    print(f"Report: {md_path}\n        {json_path}")
    if args.write:
        path = save_accepted(results)
        print(f"Stored verified results in {path}" if path else "Nothing to store.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
