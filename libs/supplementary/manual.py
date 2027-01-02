"""Supplementary files downloaded by hand, for papers no automatic route reaches.

Subscription Wiley and IOP/ECS sites refuse scripts, so their SI can only be
saved from a browser. Files go into an inbox folder per paper::

    data/supplementary/inbox/<any folder name>/
        DOI.txt        the parent DOI (written by ``todo``; required)
        README.txt     the article link (written by ``todo``)
        <files>        whatever you saved from the article page

``collect`` imports a paper's inbox files whenever it runs, so they reach every
entry point (download_and_extract.py, run_search_and_extract.py, the flow).
Imported files are validated and checksummed like downloads; the inbox is
never modified, and importing the same bytes twice is a no-op.
"""

from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import uuid

from .adapters import role_for
from .download import safe_filename, validate_file
from .manifest import checksum, locked, paper_directory, save
from .models import AcquisitionError, Policy, normalize_doi, now

INBOX = "inbox"
NOTES = {"doi.txt", "readme.txt"}
# Discovery outcomes that leave a paper without SI unless someone fetches it.
UNREACHED = {"blocked", "failed", "unsupported_layout", "partial"}


def _import_into(manifest, directory, files, policy, label=None):
    """Validate and copy files into a loaded, locked manifest; one report per file."""
    reports = []
    (directory / "assets").mkdir(parents=True, exist_ok=True)
    for file in map(Path, files):
        report = {"file": file.name}
        reports.append(report)
        temporary = None
        try:
            if not file.is_file():
                raise AcquisitionError("not_found", "No such file")
            if file.stat().st_size > policy.max_asset_bytes:
                raise AcquisitionError("too_large", "File exceeds max_asset_bytes")
            # collect() rescans the inbox on every run; skip known bytes cheaply.
            existing = next((a for a in manifest["assets"] if a.get("sha256") == checksum(file) and a["status"] == "downloaded"), None)
            if existing:
                report.update(status="already_present", asset_id=existing["id"])
                continue
            fd, temporary = tempfile.mkstemp(prefix=".manual-", suffix=".part", dir=directory / "assets")
            temporary = Path(temporary)
            with os.fdopen(fd, "wb") as sink, file.open("rb") as source:
                while chunk := source.read(128 * 1024):
                    sink.write(chunk)
            detected = validate_file(temporary, file.name, "")
            if detected not in policy.formats:
                raise AcquisitionError("skipped_policy", f"Format {detected} is excluded by policy")
            digest = checksum(temporary)
            asset_id = uuid.uuid4().hex[:16]
            target = directory / "assets" / f"{asset_id}__{digest[:12]}__{safe_filename(file.name)}"
            os.replace(temporary, target)
            role = role_for(label or file.name)
            if role == "other_attachment":
                # Filenames rarely say what a file is; the user chose to add it.
                role = "supplementary_information"
            manifest["assets"].append({
                "id": asset_id, "publisher_id": f"manual:{digest}", "manual": True,
                "urls": [], "labels": [label or file.name], "attempts": [],
                "evidence": [{"adapter": "manual", "source_name": file.name, "imported_at": now()}],
                "status": "downloaded", "parent_doi": manifest["doi"], "version": None,
                "license": None, "license_source": None, "role": role, "format_hint": detected,
                "eligible": role in policy.roles, "current_url": None, "download_urls": [],
                "path": str(Path("assets") / target.name), "sha256": digest, "bytes": target.stat().st_size,
                "format": detected, "original_filename": file.name, "validation": "passed",
                "downloaded_at": now(), "imported_at": now()})
            manifest["updated_at"] = now()
            report.update(status="imported", asset_id=asset_id, format=detected, role=role)
        except AcquisitionError as exc:
            report.update(status=exc.status, error=str(exc))
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
    return reports


def import_files(doi, files, *, root="data/supplementary", policy=None, label=None):
    """Attach hand-downloaded files to a paper's SI manifest."""
    doi = normalize_doi(doi)
    policy = policy if isinstance(policy, Policy) else Policy(**(policy or {}))
    directory = paper_directory(root, doi)
    directory.mkdir(parents=True, exist_ok=True)
    from .service import load_manifest
    with locked(directory / ".lock"):
        path = directory / "manifest.json"
        manifest = load_manifest(path, doi)
        manifest["policy"] = policy.to_dict()
        reports = _import_into(manifest, directory, files, policy, label)
        save(path, manifest)
    return {"doi": doi, "manifest_path": str(path), "files": reports}


def inbox_folders(root):
    """(DOI, folder, files) for every inbox folder with a valid DOI.txt."""
    out = []
    for marker in sorted((Path(root) / INBOX).glob("*/DOI.txt")):
        try:
            doi = normalize_doi(marker.read_text(encoding="utf-8-sig").strip())
        except (OSError, ValueError):
            continue
        files = sorted(p for p in marker.parent.iterdir()
                       if p.is_file() and p.name.lower() not in NOTES and not p.name.startswith(".")
                       and not p.name.endswith((".part", ".crdownload", ".download")))
        out.append((doi, marker.parent, files))
    return out


def import_inbox(manifest, directory, root, policy):
    """Called by ``collect`` under the paper lock: import this paper's inbox files."""
    reports = []
    for doi, _, files in inbox_folders(root):
        if doi == manifest["doi"] and files:
            reports.extend(_import_into(manifest, directory, files, policy))
    return reports


def import_all(root="data/supplementary", policy=None):
    """Import every inbox folder; one ``import_files`` result per folder."""
    return [import_files(doi, files, root=root, policy=policy)
            for doi, _, files in inbox_folders(root) if files]


def _manifests(root):
    for path in sorted(Path(root).glob("*/manifest.json")):
        try:
            yield json.loads(path.read_text())
        except (OSError, ValueError):
            continue


def write_todo(root="data/supplementary"):
    """Create an inbox folder for each paper whose SI no route could reach.

    Skips papers that already have an inbox folder or downloaded SI.
    Returns the (doi, folder) pairs created.
    """
    known = {doi for doi, _, _ in inbox_folders(root)}
    created = []
    for manifest in _manifests(root):
        doi = manifest["doi"]
        status = manifest.get("discovery", {}).get("status")
        if doi in known or status not in UNREACHED or any(
                a["status"] == "downloaded" and a.get("eligible") for a in manifest["assets"]):
            continue
        folder = Path(root) / INBOX / paper_directory("", doi).name.split("--")[0]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "DOI.txt").write_text(doi + "\n")
        diagnostics = sorted({f"{e.get('adapter', 'html')}: {e.get('error') or e['status']}"
                              for e in manifest.get("discovery", {}).get("pages", [])
                              if e["status"] not in {"complete", "none_found", "duplicate_page"}})
        (folder / "README.txt").write_text(
            f"{manifest.get('title') or doi}\n\nhttps://doi.org/{doi}\n\n"
            "Open the link in your browser, save the Supporting Information files into this\n"
            "folder, and they are imported on the next run (or: python -m libs.supplementary import --inbox).\n\n"
            f"Automatic acquisition: {status}\n" + "".join(f"  - {d}\n" for d in diagnostics))
        created.append((doi, folder))
    return created


def pending_reextraction(root="data/supplementary", last_attempt_at=lambda doi: None):
    """Papers with SI imported after their last extraction attempt.

    ``last_attempt_at(doi)`` returns an ISO timestamp or None. Each paper is
    re-queued once per import: the next attempt, successful or not, is newer.
    Returns paper dicts that the search pipeline's ``plan_route`` accepts.
    """
    papers = []
    for manifest in _manifests(root):
        imported = [a["imported_at"] for a in manifest["assets"]
                    if a.get("manual") and a["status"] == "downloaded" and a.get("eligible")]
        if not imported:
            continue
        last = last_attempt_at(manifest["doi"])
        # The store keeps whole seconds, so a tie is ambiguous: re-extract
        # rather than risk ignoring the SI (the next attempt breaks the tie).
        newest = max(map(datetime.fromisoformat, imported)).replace(microsecond=0)
        if last and datetime.fromisoformat(last) > newest:
            continue
        paper = {"doi": manifest["doi"], "title": manifest.get("title"), **manifest.get("paper", {}),
                 "article_locations": manifest.get("article_locations", [])}
        if not paper.get("oa_urls") and not paper.get("oa_url"):
            # Manifests written before routing fields were kept.
            paper["oa_urls"] = [loc["pdf_url"] for loc in paper["article_locations"] if loc.get("pdf_url")]
        papers.append(paper)
    return papers
