"""Correct already-extracted papers without extracting anything again.

Two errors of earlier versions are repaired; everything else in the files is
left exactly as it was, and no model is called:

* a missing title (a paper read from a PDF) is looked up by DOI
  (``libs.records.paper_meta.fetch_title``);
* battery-build details copied onto bulk electrolyte properties are cleared
  (``libs.records.finalize.drop_borrowed_details``), in the paper, in the SI
  documents embedded in it, and in those documents' own files.

The original of every changed file is kept once beside it as
``<name>.pre-corrections.json``. An extraction may be running meanwhile: a
paper whose SI directory is locked or whose file changed in the last minutes
is skipped, and files are replaced atomically.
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


def _backup(path: Path) -> None:
    backup = path.with_name(f"{path.stem}.pre-corrections.json")
    if not backup.exists():
        shutil.copy2(path, backup)


def _replace(path: Path, data, raw: bytes) -> None:
    """Back ``path`` up and swap in ``data``, unless it changed since ``raw`` was read."""
    indent = re.match(rb"\{\r?\n( +)", raw)
    fd, temporary = tempfile.mkstemp(prefix=".corrections-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=len(indent.group(1)) if indent else None, ensure_ascii=False)
        shutil.copymode(path, temporary)
        if path.read_bytes() != raw:
            raise Busy(f"{path} changed while it was being corrected")
        _backup(path)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def correct_paper(path, title: str | None = None, si_directories=(), write: bool = False) -> dict:
    """Correct one main ``extracted_data.json``; report what changed."""
    path = Path(path)
    with _locks(si_directories if write else ()):
        if write and time.time() - path.stat().st_mtime < RECENT_SECONDS:
            raise Busy(f"{path} was written in the last {RECENT_SECONDS // 60} minutes")
        raw = path.read_bytes()
        data = json.loads(raw)
        report = {"path": str(path), "doi": data.get("doi"), "title": None}
        if title and lacks_title(data):
            data["title"] = report["title"] = title
        report["dropped"] = dict(drop_borrowed_details(data))
        report["changed"] = bool(report["title"] or report["dropped"])
        if write and report["changed"]:
            _replace(path, data, raw)
            from libs.kg import write_paper_graph
            report["triples"] = write_paper_graph(data, path.parent)[1]
    return report


def correct_supplementary(manifest_path, write: bool = False) -> list[dict]:
    """Correct the SI extractions a manifest has in force.

    The manifest stores each output's checksum and extracts the document
    again, with model calls, when it no longer matches; it is updated along
    with the file. Where an output already differed (it was edited since), the
    file is corrected and the stored checksum is left as it is.
    """
    from libs.supplementary.manifest import checksum

    manifest_path = Path(manifest_path)
    directory = manifest_path.parent
    reports = []
    with _locks([directory] if write else ()):
        raw_manifest = manifest_path.read_bytes()
        manifest = json.loads(raw_manifest)
        changes = []
        for asset in manifest.get("assets") or []:
            extraction = asset.get("extraction") or {}
            output = directory / extraction["output_path"] if extraction.get("output_path") else None
            if output is None or not output.is_file():
                continue
            cached = extraction.get("output_sha256") == checksum(output)
            raw = output.read_bytes()
            data = json.loads(raw)
            dropped = dict(drop_borrowed_details(data))
            if dropped:
                changes.append((extraction if cached else None, output, data, raw))
                reports.append({"path": str(output), "doi": manifest.get("doi"), "dropped": dropped})
        if write:
            for extraction, output, data, raw in changes:
                _replace(output, data, raw)
                if extraction is not None:
                    extraction["output_sha256"] = checksum(output)
                    _replace(manifest_path, manifest, raw_manifest)
                    raw_manifest = manifest_path.read_bytes()
                if (output.parent / "knowledge_graph.ttl").is_file():
                    from libs.kg.builder import build_from_file
                    build_from_file(output)
    return reports


__all__ = ["Busy", "correct_paper", "correct_supplementary", "full_doi", "lacks_title"]
