"""Fill in SMILES that name lookup missed from structures drawn in the paper.

Runs once per paper, after every extractor has had its PubChem/local-table
lookup, so only the names that are still missing a SMILES are looked for, and
nothing is loaded when there are none:

1. collect electrolyte items without SMILES from the figure, table and text
   records;
2. pre-screen every ``Figure<N>.png`` of the paper for structure drawings
   (caption keywords or CLIP; ``classifier``); not only the figures
   CaptionMiner picked, since structures usually sit in Figure 1 or a scheme;
3. detect and recognize the drawings with mol2sm (MolDetv2 + DECIMER) in its
   own process (``worker``); results are cached per figure under
   ``<paper>/structures/``;
4. identify which unresolved name each drawing depicts with the VLM and
   deterministic checks (``matching``);
5. stamp ``SMILES`` onto the matching items, marked
   ``"smiles_source": "figure_structure"`` with the evidence, so they can be
   told apart from, and reviewed separately to, looked-up SMILES.

``A_LIME_STRUCTURE_SMILES=0`` switches the step off. It is skipped quietly when
the mol2sm environment is not installed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
from pathlib import Path

from . import matching
from .classifier import may_contain_structures

logger = logging.getLogger(__name__)

ELECTROLYTE_CATEGORIES = ("solvents", "salts", "additives", "fillers")
RECORD_KEYS = ("graph_digitization", "table_extraction", "text_measurements")
_NOT_A_NAME = re.compile(r"^\W*(not specified|none|null|n/?a|unknown)\W*$", re.I)


def structure_step_enabled() -> bool:
    return os.getenv("A_LIME_STRUCTURE_SMILES", "1").strip().lower() not in {
        "0", "false", "no", "off"}


def electrolyte_items(obj):
    """Every solvent/salt/additive/filler entry anywhere in ``obj``."""
    if isinstance(obj, dict):
        block = obj.get("electrolyte")
        if isinstance(block, dict):
            for category in ELECTROLYTE_CATEGORIES:
                for item in block.get(category) or []:
                    if isinstance(item, dict) and isinstance(item.get("name"), str):
                        yield item
        for key, value in obj.items():
            if key not in ("electrolyte", "unresolved_sample_metadata"):
                yield from electrolyte_items(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from electrolyte_items(value)


# The experimental miner's older layout: parallel arrays per component block,
# ``{"Li_salt": {"material": [...], "SMILES": [...]}, "solvent": {...}}``.
LEGACY_RECORD_KEYS = ("text_extraction",)
_LEGACY_BLOCKS = ("Li_salt", "solvent")


def legacy_components(obj):
    """``(block, index, name)`` for every component in the older parallel-array layout.

    Audit copies (``electrolyte_validation``, ``original_electrolyte``...) are
    skipped: they record what was extracted and must not be changed.
    """
    from libs.unit.repair_state import AUDIT_KEYS
    if isinstance(obj, dict):
        if "Li_salt" in obj:
            for key in _LEGACY_BLOCKS:
                block = obj.get(key)
                if not isinstance(block, dict):
                    continue
                names = block.get("material") or []
                for index, name in enumerate([names] if isinstance(names, str) else names):
                    if isinstance(name, str):
                        yield block, index, name
        for key, value in obj.items():
            if key not in AUDIT_KEYS:
                yield from legacy_components(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from legacy_components(value)


def legacy_smiles(block: dict, index: int) -> str | None:
    values = block.get("SMILES")
    if isinstance(values, str):
        values = [values]
    return values[index] if isinstance(values, list) and index < len(values) else None


def set_legacy_field(block: dict, field: str, index: int, value) -> None:
    """Set one entry of a parallel array, padding it to the component count."""
    names = block.get("material") or []
    count = 1 if isinstance(names, str) else len(names)
    values = block.get(field)
    values = [values] if isinstance(values, str) else list(values) if isinstance(values, list) else []
    values += [None] * (count - len(values))
    values[index] = value
    block[field] = values


def unresolved_names(final_output: dict, *, legacy: bool = False) -> list[str]:
    """Names without SMILES; with ``legacy``, also those in the older parallel-array layout.

    ``legacy`` is opt-in because callers that start model work for every name
    (the SI structure search) were written for the category layout only.
    """
    found = [(item["name"], item.get("SMILES"))
             for key in RECORD_KEYS for item in electrolyte_items(final_output.get(key))]
    if legacy:
        found += [(name, legacy_smiles(block, index))
                  for key in (*RECORD_KEYS, *LEGACY_RECORD_KEYS)
                  for block, index, name in legacy_components(final_output.get(key))]
    names = []
    for raw, smiles in found:
        name = raw.strip()
        if smiles or not name or _NOT_A_NAME.match(name):
            continue
        if not re.search(r"[A-Za-z]", name) or name in names:
            continue
        names.append(name)
    return names


def _load_captions(paper_image_dir: Path) -> dict[str, str]:
    """``{"3": caption}`` from ``captions.json``."""
    path = paper_image_dir / "captions.json"
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    captions = {}
    for entry in entries if isinstance(entries, list) else []:
        numbers = re.findall(r"[Ss]?\d+", str(entry.get("label", "")))
        if numbers:
            key = ('Structure' if str(entry.get('label', '')).startswith('Structure') else '') + numbers[0]
            captions.setdefault(key, str(entry.get("caption", "")))
    return captions


def _figures(paper_image_dir: Path) -> list[tuple[str, Path]]:
    found = []
    for path in list(paper_image_dir.glob("Figure*.png")) + list(paper_image_dir.glob("Structure*.png")):
        match = re.fullmatch(r"(?:Figure|Structure)([Ss]?\d+)\.png", path.name)
        if match:
            key = ('Structure' if path.name.startswith('Structure') else '') + match.group(1)
            found.append((key, path))
    return sorted(found, key=lambda pair: int(re.sub(r"\D", "", pair[0])))


def _recognize(worker, figure_path: Path, out_dir: Path) -> dict:
    """mol2sm report for one figure, reusing a finished earlier run."""
    cached = out_dir / "results.json"
    if cached.is_file():
        try:
            report = json.loads(cached.read_text(encoding="utf-8"))
            digest = hashlib.sha256(figure_path.read_bytes()).hexdigest()
            if report.get("source_sha256") == digest and report.get("results") is not None:
                return report
        except Exception:
            pass
    # mol2sm refuses non-empty output directories, and a half-written one
    # from an interrupted run is ours to replace.
    partial = out_dir.with_name(out_dir.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)
    report = worker.extract(figure_path, partial)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    partial.rename(out_dir)
    return report


def backfill_structure_smiles(final_output: dict, paper_image_dir, vlm_model: str | None,
                              *, worker=None, screen=may_contain_structures,
                              min_confidence: float = matching.MIN_RECOGNITION_CONFIDENCE):
    """Resolve missing SMILES from figure structures; returns a summary or ``None``.

    Mutates ``final_output`` in place (the matching electrolyte items).
    ``worker`` and ``screen`` are injectable for tests.
    """
    from libs.monitor import report_issue

    if not structure_step_enabled():
        return None
    names = unresolved_names(final_output)
    if not names:
        return None
    paper_image_dir = Path(paper_image_dir)
    summary = {"unresolved_names": names, "resolved": {}, "figures": [],
               "min_recognition_confidence": min_confidence, "needs_review": True}
    if not vlm_model:
        summary["skipped"] = "no vision model configured to read structure labels"
        return summary
    if worker is None:
        from .worker import get_worker, worker_available

        if not worker_available():
            logger.info("mol2sm environment not installed; skipping structure recognition.")
            return None
        worker = get_worker()

    print(f"[structures] {len(names)} name(s) without SMILES: {', '.join(names)}")
    captions = _load_captions(paper_image_dir)
    out_root = paper_image_dir / "structures"
    candidates: dict[str, list[dict]] = {}
    for number, figure_path in _figures(paper_image_dir):
        caption = captions.get(number, "")
        entry = {"figure": figure_path.name}
        summary["figures"].append(entry)
        keep, reason = screen(figure_path, caption)
        entry["screen"] = reason
        if not keep:
            continue
        out_dir = out_root / figure_path.stem
        try:
            report = _recognize(worker, figure_path, out_dir)
        except Exception as e:
            entry["error"] = str(e)
            print(f"   {figure_path.name}: structure recognition failed: {e}")
            report_issue("structure_recognition_failed",
                         f"mol2sm could not process {figure_path.name}: {e}",
                         details={"figure": figure_path.name, "error": str(e)})
            from .worker import WorkerUnavailable

            if isinstance(e, WorkerUnavailable):
                break  # the worker itself is down; later figures would fail too
            continue
        usable, rejected = matching.usable_structures(report, min_confidence)
        entry.update(detected=len(report.get("results") or []), usable=len(usable),
                     rejected=[{"number": r["number"], "smiles": r["smiles"],
                                "reason": r["reason"]} for r in rejected])
        print(f"   {figure_path.name}: {entry['detected']} structure(s) detected, "
              f"{len(usable)} usable")
        if not usable:
            continue
        annotated = matching.draw_numbered_boxes(figure_path, usable,
                                                 out_dir / "numbered.png")
        answers = matching.label_structures(annotated, caption, names, vlm_model,
                                            label=figure_path.name)
        assignments, rejections = matching.assign(usable, answers, names, caption)
        entry["labels"] = {str(k): v for k, v in answers.items()}
        entry["assigned"] = {str(a["number"]): a["name"] for a in assignments}
        entry["unassigned"] = rejections
        for a in assignments:
            a["figure"] = figure_path.name
            candidates.setdefault(a["name"], []).append(a)

    chosen, conflicts = matching.resolve(candidates)
    if conflicts:
        summary["conflicts"] = conflicts
    for name, best in chosen.items():
        evidence = {
            "SMILES": best["smiles"],
            "figure": best["figure"],
            "structure": best["number"],
            "box_pixels": best["box"],
            "label": best["label"],
            "evidence": "printed label" if best["evidence_rank"] == 2 else "caption",
            "recognition_confidence": best["recognition_confidence"],
            "detector_confidence": best["detector_confidence"],
            "crop": f"structures/{Path(best['figure']).stem}/{best['crop']}",
        }
        others = sorted({a["smiles"] for a in candidates[name]} - {best["smiles"]})
        if others:
            evidence["conflicting_smiles"] = others
        summary["resolved"][name] = evidence

    stamped = 0
    for key in RECORD_KEYS:
        for item in electrolyte_items(final_output.get(key)):
            evidence = summary["resolved"].get(item["name"].strip())
            if evidence and not item.get("SMILES"):
                item["SMILES"] = evidence["SMILES"]
                item["smiles_source"] = "figure_structure"
                item["structure_evidence"] = {k: evidence[k] for k in
                                              ("figure", "structure", "recognition_confidence")}
                stamped += 1

    if summary["resolved"]:
        print(f"-> SMILES recovered from figure structures for "
              f"{len(summary['resolved'])} name(s) ({stamped} entries): "
              + ", ".join(summary["resolved"]))
        report_issue(
            "smiles_from_figure_structure",
            f"{len(summary['resolved'])} SMILES read from structure drawings: "
            + ", ".join(f"{n} ({e['figure']})" for n, e in summary["resolved"].items()),
            details={"resolved": summary["resolved"]},
        )
    else:
        print("-> No figure structure could be matched to the unresolved names.")
    try:
        out_root.mkdir(parents=True, exist_ok=True)
        (out_root / "structures.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        logger.warning("Could not save structure summary: %s", e)
    return summary
