"""The repair step inside the extraction pipeline (and its command-line switch).

Every entry point (``download_and_extract.py``, ``run_search_and_extract.py``
and the Prefect flow in ``flows/alime_flow.py``) runs the same per-paper
pipeline, which calls ``repair_extracted_output`` after the structure
backfill and before the mole-fraction step and the save. So the repaired
SMILES reach the unit conversion, the saved JSON and the knowledge graph in
the same run.

The step is chosen with ``A_LIME_REPAIR``, which each entry point's
``--repair`` option (or the flow's ``repair`` parameter) sets:

* ``off`` (default): nothing runs.
* ``rules``: the deterministic stages only (definitions in the paper, full
  names, mixtures, material rules); no model calls.
* ``llm``: as ``rules``, then the bounded model loop for what is left, using
  the text LLM the pipeline is configured with, or ``A_LIME_REPAIR_MODEL``.

Accepted results are stamped on the paper's electrolyte entries
(``smiles_source: "repair"`` with the quote that supports them), stored in
``data/paper_name_resolutions.json`` for that paper, and listed under
``smiles_repair`` in the output. ``needs_review`` results change nothing and
are reported as issues.
"""

from __future__ import annotations

import os
from collections import Counter

MODES = ("off", "rules", "llm")
DEFAULT_MODE = "off"


def repair_mode() -> str:
    mode = (os.getenv("A_LIME_REPAIR") or DEFAULT_MODE).strip().lower()
    return mode if mode in MODES else DEFAULT_MODE


# ── Command line ─────────────────────────────────────────────────────────

def add_arguments(parser) -> None:
    group = parser.add_argument_group("SMILES repair")
    group.add_argument(
        "--repair", choices=MODES, default=None,
        help="Repair chemical names that did not resolve to SMILES, after each paper is "
             "extracted: 'rules' uses only definitions stated in the paper (no model calls), "
             "'llm' also lets the text LLM search the paper for them; every answer is "
             "checked against the paper text before it is accepted. Default: A_LIME_REPAIR "
             "or 'off'.")
    group.add_argument(
        "--repair-model", default=None,
        help="Model for --repair llm (default: the text LLM, A_LIME_LLM_MODEL). "
             "Sets A_LIME_REPAIR_MODEL.")


def apply_options(mode: str | None = None, model: str | None = None) -> str:
    """Set the environment from ``--repair``/``--repair-model``; return the mode in force."""
    if mode is not None:
        if mode not in MODES:
            raise ValueError(f"repair must be one of {', '.join(MODES)}, not {mode!r}")
        os.environ["A_LIME_REPAIR"] = mode
    if model:
        os.environ["A_LIME_REPAIR_MODEL"] = model
    return repair_mode()


# ── Pipeline step ────────────────────────────────────────────────────────

def _repair_llm():
    """The configured text LLM, switched to ``A_LIME_REPAIR_MODEL`` when set."""
    from libs.llm import build_text_llm
    llm = build_text_llm()
    override = os.getenv("A_LIME_REPAIR_MODEL")
    if override:
        for attr in ("model", "model_name"):
            if hasattr(llm, attr):
                setattr(llm, attr, override)
                break
    return llm


def paper_resolutions_lookup(doi, name):
    from libs.SMILES import paper_resolutions
    return paper_resolutions.lookup(doi, name)


def _summary(result) -> dict:
    keep = ("name", "outcome", "method", "smiles", "full_name", "resolver", "pubchem_cid", "kind",
            "components", "evidence", "notes")
    return {k: v for k, v in result.as_dict().items() if k in keep}


def stamp_results(final_output: dict, results) -> int:
    """Write accepted results onto the electrolyte entries they repair; return how many."""
    from libs.structure.backfill import RECORD_KEYS, electrolyte_items
    accepted = {r.name: r for r in results if r.accepted}
    stamped = 0
    for key in RECORD_KEYS:
        for item in electrolyte_items(final_output.get(key)):
            result = accepted.get(item["name"].strip())
            if result is None or item.get("SMILES"):
                continue
            if result.outcome == "resolved":
                item["SMILES"] = result.smiles
                if result.pubchem_cid:
                    item["pubchem_cid"] = result.pubchem_cid
            else:
                item["non_molecular"] = result.kind
            item["smiles_source"] = "repair"
            if result.full_name and not item.get("full_name"):
                item["full_name"] = result.full_name
            if result.evidence:
                item["smiles_evidence"] = result.evidence
            stamped += 1
    # The older parallel-array layout (``Li_salt``/``solvent``) only has room
    # for a structure; the evidence stays in ``smiles_repair`` and the paper's
    # stored resolutions. Without this the role check quarantines names that
    # repair already resolved.
    from libs.structure.backfill import (LEGACY_RECORD_KEYS, legacy_components, legacy_smiles,
                                         set_legacy_field)
    for key in (*RECORD_KEYS, *LEGACY_RECORD_KEYS):
        for block, index, name in legacy_components(final_output.get(key)):
            result = accepted.get(name.strip())
            if result is None or result.outcome != "resolved" or legacy_smiles(block, index):
                continue
            # SMILES only: the role check rebuilds these blocks from a fixed set
            # of parallel lists, so an extra list could fall out of step.
            set_legacy_field(block, "SMILES", index, result.smiles)
            stamped += 1
    return stamped


def repair_extracted_output(final_output: dict, *, doi: str, content_path=None, paper_dir=None,
                            mode: str | None = None, llm=None) -> Counter | None:
    """Repair the unresolved names of one paper in place; ``Counter`` of outcomes.

    ``None`` when the step is off or every name already has a SMILES.
    """
    mode = mode or repair_mode()
    if mode == "off" or not doi:
        return None
    from libs.monitor import report_issue
    from libs.structure.backfill import unresolved_names

    from .agent import repair_name
    from .corpus import PaperCorpus
    from .runner import save_accepted

    names = unresolved_names(final_output, legacy=True)
    if not names:
        return None
    corpus = PaperCorpus.from_pipeline(doi, final_output, content_path=content_path, paper_dir=paper_dir)
    if mode == "llm" and llm is None and not all(
            (paper_resolutions_lookup(doi, n) or {}).get("status") in ("resolved", "non_molecular")
            for n in names):
        try:
            llm = _repair_llm()
        except Exception as exc:  # no model: the deterministic stages still run
            print(f"   Warning: repair model unavailable ({exc}); using rules only.")
    else:
        llm = llm if mode == "llm" else None

    from libs.SMILES import paper_resolutions

    from .agent import RepairResult
    results, fresh = [], []
    for name in names:
        stored = paper_resolutions.lookup(doi, name)
        if stored and stored.get("status") in ("resolved", "non_molecular"):
            # Repaired on an earlier extraction of this paper: reuse, do not redo.
            fields = {k: stored.get(k) for k in ("method", "smiles", "full_name", "resolver",
                                                 "pubchem_cid", "kind", "evidence")}
            results.append(RepairResult(doi=doi, name=name, outcome=stored["status"],
                                        components=stored.get("components") or [], **fields))
            continue
        try:
            result = repair_name(name, corpus, llm=llm)
            results.append(result)
            fresh.append(result)
        except Exception as exc:  # one bad name must not cost the paper its output
            print(f"   Warning: repair of {name!r} failed: {exc}")
    save_accepted(fresh)
    stamp_results(final_output, results)
    final_output["smiles_repair"] = {"mode": mode, "results": [_summary(r) for r in results]}

    for result in fresh:
        if result.accepted:
            shown = result.smiles or result.kind
            report_issue("smiles_repaired", f"Repaired '{result.name}' ({result.method}): {shown}",
                         doi=doi, details={"name": result.name, "outcome": result.outcome,
                                           "method": result.method, "smiles": result.smiles,
                                           "kind": result.kind, "evidence": result.evidence})
        elif result.outcome == "needs_review":
            report_issue("smiles_repair_needs_review",
                         f"Repair of '{result.name}' needs a person: {'; '.join(result.notes[-1:])}",
                         doi=doi, details={"name": result.name, "smiles": result.smiles,
                                           "full_name": result.full_name, "notes": result.notes,
                                           "evidence": result.evidence})
    return Counter(r.outcome for r in results)


__all__ = ["MODES", "add_arguments", "apply_options", "repair_extracted_output", "repair_mode",
           "stamp_results"]
