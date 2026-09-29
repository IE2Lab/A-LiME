"""Backfill missing SMILES of already-extracted papers from their structure drawings.

New extractions run this step automatically (``libs.structure``). This script
applies it to papers extracted before it existed, reading each paper's
``extracted_data.json`` and ``Figure<N>.png`` files; nothing is downloaded or
re-extracted. Without ``--write`` it only reports what it would change.

Usage::

    python resolve_structure_smiles.py wiley_LMB_image/10.1002_ange.1576222 \
        --vlm-model openai/gpt-5-mini
    python resolve_structure_smiles.py 'wiley_LMB_image/*' --write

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

    dirs = sorted({Path(p) for pattern in args.paper_dirs for p in glob.glob(pattern)})
    for paper_dir in dirs:
        data_path = paper_dir / "extracted_data.json"
        if not data_path.is_file():
            continue
        final_output = json.loads(data_path.read_text(encoding="utf-8"))
        print(f"\n=== {paper_dir}")
        summary = backfill_structure_smiles(final_output, paper_dir, vlm_model)
        if not summary:
            print("-> nothing to resolve")
            continue
        for name, evidence in summary["resolved"].items():
            print(f"   {name}: {evidence['SMILES']}  ({evidence['figure']}, box "
                  f"{evidence['structure']}, confidence "
                  f"{evidence['recognition_confidence']:.2f})")
        if args.write and summary["resolved"]:
            from download_and_extract import _write_knowledge_graph

            final_output["figure_structures"] = summary
            data_path.write_text(json.dumps(final_output, indent=4, ensure_ascii=False),
                                 encoding="utf-8")
            print(f"-> updated {data_path}")
            if (paper_dir / "knowledge_graph.ttl").exists():
                _write_knowledge_graph(final_output, paper_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
