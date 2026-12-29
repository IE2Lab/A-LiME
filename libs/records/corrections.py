"""Correct already-extracted papers without extracting anything again.

Two errors of earlier versions are repaired; everything else in the files is
left exactly as it was, and no model is called:

* a missing title (a paper read from a PDF) is looked up by DOI
  (``libs.records.paper_meta.fetch_title``);
* battery-build details copied onto bulk electrolyte properties are cleared
  (``libs.records.finalize.drop_borrowed_details``), in the paper, in the SI
  documents embedded in it, and in those documents' own files.

``update_component_names.py`` passes its own ``correct`` function to the same
two writers. The original of every changed file is kept once beside it as
``<name>.pre-corrections.json`` (or the caller's ``backup`` name). An extraction may be running meanwhile: a
paper whose SI directory is locked or whose file changed in the last minutes
is skipped, and files are replaced atomically with their modification time kept.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from libs.records.finalize import drop_borrowed_details

RECENT_SECONDS = 600


class Busy(RuntimeError):
    """Another process is working on this paper."""


def full_doi(doi: str) -> str:
    """``10.1002-bte2.1`` (a local PDF named after its DOI) -> ``10.1002/bte2.1``."""
    return doi if "/" in doi else re.sub(r"^(10\.\d{4,9})[-_]", r"\1/", doi)


def lacks_title(data: dict) -> bool:
    return data.get("title") in (None, "", "N/A")


@contextlib.contextmanager
def _locks(directories):
    """Hold the SI locks an extraction of this paper would take, or raise ``Busy``."""
    with contextlib.ExitStack() as stack:
        for directory in directories:
            handle = stack.enter_context((Path(directory) / ".lock").open("a+"))
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Busy(f"{Path(directory).name} is locked by a running extraction") from None
        yield


def _backup(path: Path, name: str = "pre-corrections") -> None:
    backup = path.with_name(f"{path.stem}.{name}.json")
    if not backup.exists():
        shutil.copy2(path, backup)


def _replace(path: Path, data, raw: bytes, backup: str = "pre-corrections") -> None:
    """Back ``path`` up and swap in ``data``, unless it changed since ``raw`` was read."""
    indent = re.match(rb"\{\r?\n( +)", raw)
    fd, temporary = tempfile.mkstemp(prefix=".corrections-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=len(indent.group(1)) if indent else None, ensure_ascii=False)
        # Mode and modification time: the newest extraction of a document is the
        # one the database and charts use, and a correction is not a new one.
        shutil.copystat(path, temporary)
        if path.read_bytes() != raw:
            raise Busy(f"{path} changed while it was being corrected")
        _backup(path, backup)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def correct_paper(path, title: str | None = None, si_directories=(), write: bool = False,
                  *, correct=drop_borrowed_details, backup: str = "pre-corrections") -> dict:
    """Correct one main ``extracted_data.json``; report what changed.

    ``correct`` edits the document in place and returns a count of its
    changes, reported as ``dropped``.
    """
    path = Path(path)
    with _locks(si_directories if write else ()):
        if write and time.time() - path.stat().st_mtime < RECENT_SECONDS:
            raise Busy(f"{path} was written in the last {RECENT_SECONDS // 60} minutes")
        raw = path.read_bytes()
        data = json.loads(raw)
        report = {"path": str(path), "doi": data.get("doi"), "title": None}
        if title and lacks_title(data):
            data["title"] = report["title"] = title
        report["dropped"] = dict(correct(data))
        report["changed"] = bool(report["title"] or report["dropped"])
        if write and report["changed"]:
            _replace(path, data, raw, backup)
            from libs.kg import write_paper_graph
            report["triples"] = write_paper_graph(data, path.parent)[1]
    return report


def supplementary_outputs(manifest_path, manifest: dict) -> list[Path]:
    """Every SI extraction on disk, including those a later run superseded.

    ``corpus_stats`` and ``data/alime.db`` read all of them.
    """
    directory = Path(manifest_path).parent
    paths = [directory / a["extraction"]["output_path"] for a in manifest.get("assets") or []
             if (a.get("extraction") or {}).get("output_path")]
    paths += sorted(directory.glob("extraction/*/extracted_data.json"))
    return [p for p in dict.fromkeys(paths) if p.is_file()]


def correct_supplementary(manifest_path, write: bool = False, *, correct=drop_borrowed_details,
                          backup: str = "pre-corrections", superseded: bool = False) -> list[dict]:
    """Correct the SI extractions a manifest has in force.

    The manifest stores each output's checksum and extracts the document
    again, with model calls, when it no longer matches; it is updated along
    with the file. Where an output already differed (it was edited since), the
    file is corrected and the stored checksum is left as it is. With
    ``superseded``, outputs the manifest no longer names are corrected too.
    """
    from libs.supplementary.manifest import checksum

    manifest_path = Path(manifest_path)
    directory = manifest_path.parent
    reports = []
    with _locks([directory] if write else ()):
        raw_manifest = manifest_path.read_bytes()
        manifest = json.loads(raw_manifest)
        changes = []
        in_force = {directory / a["extraction"]["output_path"]: a["extraction"]
                    for a in manifest.get("assets") or [] if (a.get("extraction") or {}).get("output_path")}
        for output in supplementary_outputs(manifest_path, manifest):
            extraction = in_force.get(output, {})
            if not extraction and not superseded:
                continue
            cached = extraction.get("output_sha256") == checksum(output)
            raw = output.read_bytes()
            data = json.loads(raw)
            dropped = dict(correct(data))
            if dropped:
                changes.append((extraction if cached else None, output, data, raw))
                reports.append({"path": str(output), "doi": manifest.get("doi"), "dropped": dropped})
        if write:
            for extraction, output, data, raw in changes:
                _replace(output, data, raw, backup)
                if extraction is not None:
                    extraction["output_sha256"] = checksum(output)
                    _replace(manifest_path, manifest, raw_manifest, backup)
                    raw_manifest = manifest_path.read_bytes()
                if (output.parent / "knowledge_graph.ttl").is_file():
                    from libs.kg.builder import build_from_file
                    build_from_file(output)
    return reports


__all__ = ["Busy", "correct_paper", "correct_supplementary", "full_doi", "lacks_title", "supplementary_outputs"]
