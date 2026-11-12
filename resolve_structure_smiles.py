"""Backfill missing SMILES of already-extracted papers from their structure drawings.

New extractions run this step automatically (``libs.structure``). This script
applies it to papers extracted before it existed, reading each paper's
``extracted_data.json`` and ``Figure<N>.png`` files; nothing is downloaded or
re-extracted. Without ``--write`` it only reports what it would change.

Usage::

    python resolve_structure_smiles.py wiley_LMB_image/10.1002_ange.1576222 \
        --vlm-model openai/gpt-5-mini
    python resolve_structure_smiles.py 'wiley_LMB_image/*' --write

Each argument is a paper directory holding extracted_data.json (a file inside
one, such as a figure, stands for its directory).

Requires the mol2sm environment (see ``libs/structure/worker.py``).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from pathlib import Path

from dotenv import load_dotenv


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paper_dirs", nargs="+",
                        help="Paper image directories (globs allowed) holding extracted_data.json")
    parser.add_argument("--vlm-model", default=None,
                        help="Vision model that reads the structure labels "
                             "(default: A_LIME_VLM_MODEL or openai/gpt-4o)")
    parser.add_argument("--write", action="store_true",
                        help="Save the updated extracted_data.json and rebuild knowledge_graph.ttl")
    args = parser.parse_args(argv)
    load_dotenv()
    os.environ["A_LIME_STRUCTURE_SMILES"] = "1"

    from libs.structure import backfill_structure_smiles
    from libs.structure.worker import worker_available

    if not worker_available():
        parser.exit(2, "mol2sm environment not found; see libs/structure/worker.py\n")
    vlm_model = args.vlm_model or os.getenv("A_LIME_VLM_MODEL") or "openai/gpt-4o"

    from libs.structure import unresolved_names

    dirs = set()
    for pattern in args.paper_dirs:
        matches = glob.glob(pattern)
        if not matches:
            print(f"No such path: {pattern}")
        for match in map(Path, matches):
            # A figure (or any file) of a paper stands for its paper directory;
            # every figure of that paper is screened.
            dirs.add(match.parent if match.is_file() else match)
    for paper_dir in sorted(dirs):
        data_path = paper_dir / "extracted_data.json"
        print(f"\n=== {paper_dir}")
        if not data_path.is_file():
            print("-> skipped: no extracted_data.json (extract the paper first)")
            continue
        final_output = json.loads(data_path.read_text(encoding="utf-8"))
        if not unresolved_names(final_output):
            print("-> nothing to resolve: every solvent/salt/additive/filler entry in "
                  "graph_digitization, table_extraction and text_measurements already "
                  "has SMILES, or there are no such entries")
            continue
        summary = backfill_structure_smiles(final_output, paper_dir, vlm_model)
        if not summary:
            print("-> skipped (structure step unavailable)")
            continue
        if summary.get("skipped"):
            print(f"-> skipped: {summary['skipped']}")
            continue
        for name, evidence in summary["resolved"].items():
            print(f"   {name}: {evidence['SMILES']}  ({evidence['figure']}, box "
                  f"{evidence['structure']}, confidence "
                  f"{evidence['recognition_confidence']:.2f})")
        if args.write and summary["resolved"]:
            from download_and_extract import _write_knowledge_graph
            from libs.unit import annotate_molar_composition, annotate_solubility

            final_output["figure_structures"] = summary
            # New SMILES mean new molecular weights: refresh the mole fractions.
            annotate_molar_composition(final_output)
            annotate_solubility(final_output)
            data_path.write_text(json.dumps(final_output, indent=4, ensure_ascii=False),
                                 encoding="utf-8")
            print(f"-> updated {data_path}")
            if (paper_dir / "knowledge_graph.ttl").exists():
                _write_knowledge_graph(final_output, paper_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
