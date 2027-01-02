"""Independent acquisition with resumable, per-paper state."""

from datetime import datetime, timezone, timedelta
import hashlib
from itertools import islice
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import uuid
import zipfile
from urllib.parse import unquote, urlsplit

from libs.structures import structure_format

from .adapters import parse_html, VERSION
from .download import Transport
from .manifest import locked, paper_directory, reusable, save
from .models import AcquisitionError, Policy, SCHEMA_VERSION, MODES, normalize_doi, now
from .resolve import article_pages, locations_from

logger = logging.getLogger(__name__)


def _due(timestamp):
    return not timestamp or datetime.fromisoformat(timestamp) <= datetime.now(timezone.utc)


def _merge_candidate(manifest, candidate, location):
    # MOESM filenames are publisher asset identifiers; preserve identity if
    # the CDN host/query changes. Generic URLs require an exact alias match.
    path = urlsplit(candidate["url"]).path
    publisher_id = candidate.get("publisher_id")
    if not publisher_id and "moesm" in path.lower() and candidate["evidence"]["adapter"] in {"nature", "springer"}:
        publisher_id = path.rsplit("/", 1)[-1]
    asset = next((a for a in manifest["assets"] if candidate["url"] in a["urls"] or
                  (publisher_id and a.get("publisher_id") == publisher_id and a.get("version") == location.get("version"))), None)
    if asset is None:
        asset = {"id": uuid.uuid4().hex[:16], "publisher_id": publisher_id, "urls": [],
                 "labels": [], "evidence": [], "attempts": [], "status": "discovered",
                 "parent_doi": manifest["doi"], "version": location.get("version"),
                 "license": candidate.get("license"), "license_source": candidate.get("license_source"),
                 "role": candidate["role"], "format_hint": candidate["format_hint"]}
        manifest["assets"].append(asset)
    for field, value in (("urls", candidate["url"]), ("labels", candidate["label"]), ("evidence", candidate["evidence"])):
        if value not in asset[field]:
            asset[field].append(value)
    asset["current_url"] = candidate["url"]
    asset["download_urls"] = list(dict.fromkeys([candidate["url"], *candidate.get("alternate_urls", [])]))
    for alias in asset["download_urls"]:
        if alias not in asset["urls"]:
            asset["urls"].append(alias)
    if candidate.get("original_filename"):
        asset["filename_hint"] = candidate["original_filename"]
    if candidate.get("bundle"):
        asset.update(bundle=True, members=candidate.get("members", []))
    if candidate.get("license"):
        asset["license"] = candidate["license"]
        asset["license_source"] = candidate.get("license_source")
    if asset["role"] == "other_attachment" or candidate["role"] == "editorial_material":
        asset["role"] = candidate["role"]
    asset["last_seen"] = now()
    return asset


def _structured_routes(doi, transport, policy, cached_xml_dir):
    """Publisher APIs and verified repositories for a DOI prefix, best first."""
    if doi.startswith(("10.1021/", "10.1002/", "10.1111/")):
        from .adapters import figshare
        yield lambda: figshare.discover(doi, transport, policy)
    elif doi.startswith(("10.1016/", "10.1006/", "10.1053/")):
        from .adapters import elsevier
        yield lambda: elsevier.discover(doi, transport, cache_dir=cached_xml_dir)
    elif doi.startswith(("10.1007/", "10.1186/")):
        from .adapters import springer
        yield lambda: springer.discover(doi, transport)


def _discover(manifest, transport, doi, paper, policy, cached_xml_dir):
    queue = [(loc["landing_page_url"], loc, 0, False) for loc in article_pages(doi, paper)]
    seen, observations = set(), []
    found, inspected, truncated = 0, False, False
    covered = False

    def merge(structured):
        # True when this source alone settles discovery: verified assets, or
        # a DOI-verified publisher record that lists none. A repository miss
        # (e.g. Figshare) is NOT proof of absent SI.
        nonlocal found, truncated
        observations.extend(structured["observations"])
        truncated = truncated or structured["truncated"]
        added = 0
        for candidate in structured["assets"]:
            if len(manifest["assets"]) >= policy.max_assets and not any(
                candidate["url"] in a["urls"] or (candidate.get("publisher_id") and candidate["publisher_id"] == a.get("publisher_id"))
                for a in manifest["assets"]
            ):
                truncated = True
                continue
            _merge_candidate(manifest, candidate, {"version": "publishedVersion"})
            added += 1
        found += added
        return (added and structured["status"] == "complete") or (
            structured["status"] == "none_found" and structured.get("authoritative"))

    # Prefer verified public publisher repositories and structured metadata to
    # HTML routes that routinely return access challenges.
    for route in _structured_routes(doi, transport, policy, cached_xml_dir):
        if merge(route()):
            covered, inspected = True, True
            queue = []
            break
    html_pages = 0
    while queue and html_pages < policy.max_pages:
        url, location, depth, inherited = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        html_pages += 1
        entry = {"url": url, "at": now(), "depth": depth, "version": location.get("version")}
        try:
            body, meta = transport.read(url)
            entry.update(meta)
            final = meta["final_url"]
            # Avoid parsing a duplicate publisher page reached via the DOI.
            if final in seen and final != url:
                entry["status"] = "duplicate_page"
                observations.append(entry)
                continue
            seen.add(final)
            text = body.decode("utf-8", errors="replace")
            entry["sha256"] = hashlib.sha256(body).hexdigest()
            if re.search(r"<title[^>]*>[^<]*(?:access denied|just a moment|captcha|robot check)", text, re.I):
                raise AcquisitionError("blocked", "Publisher challenge page")
            parsed = parse_html(doi, final, text, inherited_identity=inherited)
            entry.update(status=parsed["status"], adapter=parsed["adapter"], adapter_version=VERSION)
            if parsed["status"] == "complete":
                inspected = True
                if parsed["assets"] and depth == 0:
                    # Repositories are fallbacks, not a mandatory second copy.
                    queue = [item for item in queue if item[2] > 0]
                    covered = True
            for candidate in parsed["assets"]:
                if len(manifest["assets"]) >= policy.max_assets and not any(candidate["url"] in a["urls"] for a in manifest["assets"]):
                    truncated = True
                    continue
                _merge_candidate(manifest, candidate, location)
                found += 1
            for page in parsed["pages"]:
                # Trust inherited identity only for same-host explicit indexes.
                # External repositories must identify the parent DOI themselves.
                if depth < policy.max_depth:
                    same_host = urlsplit(page["url"]).hostname == urlsplit(final).hostname
                    queue.append((page["url"], location, depth + 1, same_host))
                else:
                    truncated = True
        except AcquisitionError as exc:
            entry.update(status=exc.status, error=str(exc), retryable=exc.retryable, retry_after=exc.retry_after)
        observations.append(entry)
    truncated = truncated or any(url not in seen for url, *_ in queue)
    if not covered:
        # PMC deposits are publisher-independent and survive publisher bot
        # walls, so they are the last resort for any DOI.
        from .adapters import europepmc
        if merge(europepmc.discover(doi, transport)):
            covered, inspected = True, True
    incomplete = any(e["status"] not in {"complete", "none_found", "duplicate_page"}
                     and (not covered or e.get("depth", 0) > 0) for e in observations)
    if found or inspected:
        status = "partial" if truncated or incomplete else "complete" if found else "none_found"
    elif any(e["status"] == "blocked" for e in observations):
        status = "blocked"
    else:
        status = "unsupported_layout" if observations and all(e["status"] in {"unsupported_layout", "identity_unverified", "duplicate_page", "not_indexed"} for e in observations) else "failed"
    previous = manifest.get("discovery")
    if previous:
        manifest.setdefault("discovery_history", []).append(previous)
    interval = policy.refresh_days * 86400 if status in {"complete", "none_found", "unsupported_layout"} else 3600
    interval = max(interval, max((e.get("retry_after", 0) for e in observations), default=0))
    manifest["discovery"] = {"status": status, "at": now(), "pages": observations,
                             "adapter_version": VERSION,
                             "truncated": truncated, "next_attempt_at": (datetime.now(timezone.utc) + timedelta(seconds=interval)).isoformat()}


def _expand_bundle(manifest, parent, directory, policy, used):
    """Unpack a repository ZIP (one level) into child assets; returns bytes used.

    Members are validated exactly like downloads. The parent archive was
    already bounded for entry count and compression ratio by validate_file.
    """
    from .download import safe_filename, validate_file
    from .manifest import checksum
    labels = {m["name"]: m for m in parent.get("members", [])}
    try:
        archive = zipfile.ZipFile(directory / parent["path"])
    except (OSError, zipfile.BadZipFile):
        parent["bundle_error"] = "Unreadable archive"
        return used
    with archive:
        for info in archive.infolist():
            if info.is_dir() or info.filename.startswith("__MACOSX/"):
                continue
            name = safe_filename(info.filename)
            child_id = hashlib.sha256(f"{parent['id']}:{info.filename}".encode()).hexdigest()[:16]
            child = next((a for a in manifest["assets"] if a["id"] == child_id), None)
            if child is None:
                member = labels.get(PurePosixPath(info.filename).name, {})
                suffix = structure_format(name) or PurePosixPath(name).suffix.lower().lstrip(".")
                child = {"id": child_id, "publisher_id": f"{parent.get('publisher_id')}:{info.filename}",
                         "urls": [], "labels": [member.get("label") or name], "attempts": [],
                         "evidence": [{"bundle": parent["id"], "member": info.filename, "adapter": "bundle"}],
                         "status": "discovered", "parent_doi": parent["parent_doi"], "version": parent.get("version"),
                         "license": parent.get("license"), "license_source": parent.get("license_source"),
                         "role": member.get("role") or parent["role"], "format_hint": suffix or None,
                         "bundle_parent": parent["id"], "current_url": parent["current_url"]}
                manifest["assets"].append(child)
            # The publisher's own asset may already hold this file (via its
            # PMC Open Data copy): mining it twice would duplicate every record.
            held = next((a for a in manifest["assets"] if a["status"] == "downloaded" and not a.get("bundle")
                         and not a.get("bundle_parent")
                         and PurePosixPath(info.filename).name.casefold() in _file_names(a)), None)
            if held:
                child.update(status="superseded", superseded_by=held["id"], eligible=False)
                continue
            if child["status"] != "skipped_policy" and child.get("source_sha256") == parent["sha256"] and (
                    child["status"] != "downloaded" or reusable(directory, child)):
                continue
            child["source_sha256"] = parent["sha256"]
            if child["role"] not in policy.roles or (child["format_hint"] and child["format_hint"] not in policy.formats):
                child.update(status="skipped_policy", reason="Role or format excluded")
                continue
            limit = min(policy.max_asset_bytes, policy.max_paper_bytes - used)
            temporary = None
            try:
                if info.file_size > limit:
                    raise AcquisitionError("too_large", "Archive member exceeds byte limit")
                fd, temporary = tempfile.mkstemp(prefix=f".{child_id}-", suffix=".part", dir=directory / "assets")
                temporary = Path(temporary)
                with os.fdopen(fd, "wb") as sink, archive.open(info) as source:
                    copied = 0
                    while chunk := source.read(128 * 1024):
                        copied += len(chunk)
                        if copied > limit:
                            raise AcquisitionError("too_large", "Archive member exceeds byte limit")
                        sink.write(chunk)
                detected = validate_file(temporary, name, "")
                if detected not in policy.formats:
                    raise AcquisitionError("skipped_policy", "Detected format excluded by policy")
                digest = checksum(temporary)
                target = directory / "assets" / f"{child_id}__{digest[:12]}__{name}"
                os.replace(temporary, target)
                child.update(status="downloaded", path=str(Path("assets") / target.name), sha256=digest,
                             bytes=copied, format=detected, original_filename=info.filename,
                             validation="passed", downloaded_at=now())
                child.pop("last_error", None)
                used += copied
            except AcquisitionError as exc:
                child.update(status=exc.status, last_error=str(exc))
            except (OSError, RuntimeError, zipfile.BadZipFile, EOFError):
                # Encrypted or corrupt members; never fatal to the parent.
                child.update(status="invalid_content", last_error="Unreadable archive member")
            finally:
                if temporary:
                    temporary.unlink(missing_ok=True)
    return used


def _blocked(manifest):
    return [a for a in manifest["assets"] if a["status"] == "blocked" and a.get("eligible")
            and not a.get("superseded_by")]


def _file_names(asset):
    names = {unquote(urlsplit(url).path).rsplit("/", 1)[-1].casefold() for url in asset.get("urls") or []}
    if asset.get("publisher_id") and ":" not in asset["publisher_id"]:
        names.add(asset["publisher_id"].casefold())
    return names - {""}


def _mirror_blocked(manifest, transport, doi, policy, force):
    """Give blocked publisher files their PMC Open Data copy; returns the assets reopened.

    The copy is the same file under the same name in NLM's public bucket, so
    the asset keeps its identity and the mirror URL is simply tried first. One
    file at a time, unlike the Europe PMC ZIP, which carries every attachment
    and can exceed the per-asset byte limit as a whole.
    """
    blocked = _blocked(manifest)
    if not blocked or (not force and not _due(manifest.get("pmc_mirror", {}).get("next_attempt_at"))):
        return []
    from .adapters import pmc_opendata
    known = next((a["publisher_id"].split(":", 1)[1] for a in manifest["assets"]
                  if str(a.get("publisher_id") or "").startswith("europepmc:")
                  and str(a["publisher_id"]).count(":") == 1), None)
    result = pmc_opendata.discover(doi, transport, pmcid=known)
    files = {name.casefold(): url for name, url in result["files"].items()}
    reopened = []
    for asset in blocked:
        url = next((files[name] for name in sorted(_file_names(asset)) if name in files), None)
        if not url:
            continue
        asset["download_urls"] = list(dict.fromkeys([url, *(asset.get("download_urls") or [asset["current_url"]])]))
        if url not in asset["urls"]:
            asset["urls"].append(url)
        evidence = {"page": result["metadata_url"], "adapter": "pmc_opendata", "identity": "exact_parent_doi",
                    "parent_doi": doi, "pmcid": result["pmcid"]}
        if evidence not in asset.setdefault("evidence", []):
            asset["evidence"].append(evidence)
        if result["license"] and not asset.get("license"):
            asset.update(license=result["license"], license_source="pmc_opendata")
        asset.update(status="discovered", mirror="pmc_opendata", retryable=True, next_attempt_at=None)
        reopened.append(asset)
    transient = any(e["status"] in {"failed", "blocked"} for e in result["observations"])
    interval = 3600 if transient else policy.refresh_days * 86400
    manifest["pmc_mirror"] = {"status": result["status"], "at": now(), "pmcid": result["pmcid"],
                              "reopened": len(reopened), "pages": result["observations"],
                              "next_attempt_at": (datetime.now(timezone.utc) + timedelta(seconds=interval)).isoformat()}
    return reopened


def _recover_blocked(manifest, transport, doi, policy, force):
    """Recover files a publisher lists but refuses; returns existing assets to fetch again.

    Discovery stops at the publisher page, so PMC is only reached from here when
    that page lists attachments the site then refuses (e.g. a robots.txt rule on
    its file host). The PMC Open Data copy of each file is tried first; the
    Europe PMC bundle is added (as new assets) for whatever has no copy there.
    Outcomes are remembered so papers outside PMC do not query it on every run.
    """
    reopened = _mirror_blocked(manifest, transport, doi, policy, force)
    if not _blocked(manifest):
        return reopened
    if not force and not _due(manifest.get("pmc_recovery", {}).get("next_attempt_at")):
        return reopened
    from .adapters import europepmc
    result = europepmc.discover(doi, transport)
    for candidate in result["assets"]:
        _merge_candidate(manifest, candidate, {"version": "publishedVersion"})
    transient = any(e["status"] in {"failed", "blocked"} for e in result["observations"])
    interval = 3600 if transient else policy.refresh_days * 86400
    manifest["pmc_recovery"] = {"status": result["status"], "at": now(), "pages": result["observations"],
                                "next_attempt_at": (datetime.now(timezone.utc) + timedelta(seconds=interval)).isoformat()}
    return reopened


def _with_recovery(manifest, recover):
    """Every asset, including any appended meanwhile, then what ``recover`` reopens or adds."""
    # Lists iterate live, so members unpacked from a bundle are visited too.
    yield from manifest["assets"]
    start = len(manifest["assets"])
    yield from recover() or []
    yield from islice(manifest["assets"], start, None)


def _retire_recovered(manifest):
    """Mark blocked assets whose same-named file arrived through a bundle.

    Without this they would still count as missing, and SI extraction would
    report the paper incomplete. Files with no matching name stay blocked.
    """
    recovered = {PurePosixPath(a["original_filename"]).name.casefold(): a["id"] for a in manifest["assets"]
                 if a.get("bundle_parent") and a["status"] == "downloaded" and a.get("original_filename")}
    for asset in manifest["assets"]:
        if asset["status"] != "blocked":
            continue
        names = (unquote(urlsplit(url).path).rsplit("/", 1)[-1].casefold() for url in asset["urls"])
        child = next((recovered[name] for name in names if name in recovered), None)
        if child:
            asset.update(status="superseded", superseded_by=child, eligible=False,
                         retryable=False, next_attempt_at=None)


def summarize(manifest, path):
    assets = manifest["assets"]
    counts = {name: sum(a["status"] == name for a in assets) for name in
              ("downloaded", "discovered", "skipped_policy", "too_large", "blocked", "failed", "invalid_content", "not_found")}
    return {"doi": manifest["doi"], "manifest_path": str(path),
            "discovery_status": manifest.get("discovery", {}).get("status", "not_attempted"),
            "total": len(assets), "eligible": sum(a.get("eligible", False) for a in assets),
            "refresh_failed": sum(bool(a.get("refresh_failed")) for a in assets),
            "diagnostics": list(dict.fromkeys(
                f"{e.get('adapter', 'html')}: {e.get('error') or e['status']}"
                for e in manifest.get("discovery", {}).get("pages", [])
                if e["status"] not in {"complete", "none_found", "duplicate_page"})),
            "counts": counts, "bytes": sum(a.get("bytes", 0) for a in assets if a["status"] == "downloaded"),
            "manual": sum(bool(a.get("manual")) and a["status"] == "downloaded" for a in assets)}


PAPER_FIELDS = ("title", "oa_url", "oa_urls", "publisher_landing_page", "publication_date", "search_provider")


def load_manifest(path, doi):
    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "doi": doi, "assets": [], "created_at": now()}
    manifest = json.loads(path.read_text())
    if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("doi") != doi:
        raise ValueError("Incompatible supplementary manifest")
    return manifest


def collect(paper, *, mode="download", root="data/supplementary", policy=None,
            refresh_discovery=False, retry_failed=False, refresh_downloads=False, transport=None,
            cached_xml_dir="elsevier_LMB_xml", api_keys=None, local_files=None):
    """Collect one paper, independently of main-paper or database status.

    A supplied transport implements read/download/close and is useful for offline
    tests. Existing valid assets are reused unless refresh_downloads is requested.
    Explicit ``local_files`` are validated and imported without online SI requests;
    previously acquired assets remain available to extraction as well.
    """
    if mode not in MODES:
        raise ValueError(f"Unknown supplementary mode: {mode}")
    if mode == "off":
        return None
    paper = {"doi": paper} if isinstance(paper, str) else dict(paper)
    doi = normalize_doi(paper["doi"])
    policy = policy if isinstance(policy, Policy) else Policy(**(policy or {}))
    directory = paper_directory(root, doi)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "manifest.json"
    if local_files:
        from .manual import import_files
        imported = import_files(doi, local_files, root=root, policy=policy)
        with locked(directory / ".lock"):
            result = summarize(load_manifest(path, doi), path)
        result["local_import"] = imported["files"]
        return result
    own_transport = transport is None
    transport = transport or Transport(policy, root, api_keys=api_keys)
    try:
        with locked(directory / ".lock"):
            manifest = load_manifest(path, doi)
            manifest.update(title=paper.get("title") or manifest.get("title"), policy=policy.to_dict(), mode=mode)
            if paper.get("article_locations"):
                manifest["article_locations"] = locations_from(paper)
            # Enough of the search result to route the paper again later,
            # e.g. when the flow re-extracts it with hand-imported SI.
            routing = {k: paper[k] for k in PAPER_FIELDS if paper.get(k)}
            if routing:
                manifest["paper"] = {**manifest.get("paper", {}), **routing}
            paper.setdefault("article_locations", manifest.get("article_locations", []))
            if refresh_discovery or "discovery" not in manifest or _due(manifest["discovery"].get("next_attempt_at")):
                _discover(manifest, transport, doi, paper, policy, cached_xml_dir)
            from .manual import import_inbox
            import_inbox(manifest, directory, root, policy)
            save(path, manifest)
            # Include retained revisions and orphaned complete files after a
            # crash; a per-paper budget must not reset on every invocation.
            used = sum(p.stat().st_size for p in (directory / "assets").glob("*")
                       if p.is_file() and not p.name.endswith(".part"))
            recover = lambda: mode == "download" and _recover_blocked(
                manifest, transport, doi, policy, retry_failed or refresh_discovery)
            for asset in _with_recovery(manifest, recover):
                if asset.get("superseded_by"):
                    continue  # Its file is held as an unpacked bundle member.
                asset["eligible"] = asset["role"] in policy.roles and (not asset.get("format_hint") or asset["format_hint"] in policy.formats)
                if not asset["eligible"]:
                    if asset["status"] != "downloaded":
                        asset.update(status="skipped_policy", reason="Role or format excluded")
                    continue
                if asset.get("bundle_parent"):
                    continue  # Unpacked from, and refreshed with, its parent ZIP.
                if asset.get("manual"):
                    # Imported by hand: there is no URL to fetch it again from.
                    if not reusable(directory, asset):
                        asset.update(status="not_found", last_error="Imported file is missing or changed; import it again")
                    continue
                if mode != "download":
                    continue
                valid = reusable(directory, asset)
                if valid and not refresh_downloads:
                    asset["status"] = "downloaded"
                    if asset.get("bundle"):
                        used = _expand_bundle(manifest, asset, directory, policy, used)
                    continue
                if not retry_failed and not refresh_downloads:
                    if asset["status"] in {"blocked", "not_found", "invalid_content", "too_large"}:
                        continue
                    if asset["status"] == "failed" and not _due(asset.get("next_attempt_at")):
                        continue
                limit = min(policy.max_asset_bytes, policy.max_paper_bytes - used)
                attempt = {"at": now(), "url": asset["current_url"], "transfers": []}
                old = {k: asset[k] for k in ("path", "sha256", "bytes", "format") if k in asset}
                try:
                    if limit <= 0:
                        raise AcquisitionError("too_large", "Paper byte budget exhausted")
                    for url in asset.get("download_urls") or [asset["current_url"]]:
                        try:
                            result = transport.download(url, directory / "assets", asset["id"], limit, attempt["transfers"],
                                **({"filename_hint": asset["filename_hint"]} if asset.get("filename_hint") else {}))
                            attempt["url"] = url
                            break
                        except AcquisitionError as exc:
                            attempt.setdefault("url_failures", []).append({"url": url, "status": exc.status, "error": str(exc)})
                            if url == (asset.get("download_urls") or [asset["current_url"]])[-1] or exc.status in {"too_large", "skipped_policy"}:
                                raise
                    if old and old.get("sha256") != result["sha256"]:
                        asset.setdefault("revisions", []).append({**old, "superseded_at": now()})
                    asset.update(result, status="downloaded", downloaded_at=now(), retryable=False,
                                 next_attempt_at=None, refresh_failed=False)
                    asset.pop("last_error", None)  # e.g. the publisher's refusal before its mirror copy
                    attempt["status"] = "downloaded"
                    used = sum(p.stat().st_size for p in (directory / "assets").glob("*")
                               if p.is_file() and not p.name.endswith(".part"))
                    duplicate = next(a for a in manifest["assets"] if a.get("sha256") == result["sha256"])
                    if duplicate["id"] != asset["id"]:
                        asset["duplicate_of"] = duplicate["id"]
                    else:
                        asset.pop("duplicate_of", None)
                    if asset.get("bundle"):
                        used = _expand_bundle(manifest, asset, directory, policy, used)
                except AcquisitionError as exc:
                    attempt.update(status=exc.status, error=str(exc), http_status=exc.http_status)
                    asset.update(status="downloaded" if valid else exc.status, retryable=exc.retryable,
                                 next_attempt_at=(datetime.now(timezone.utc) + timedelta(seconds=max(3600, exc.retry_after))).isoformat() if exc.retryable else None)
                    asset["last_error"] = str(exc)
                    asset["refresh_failed"] = valid
                asset["attempts"].append(attempt)
                manifest["updated_at"] = now()
                save(path, manifest)
            _retire_recovered(manifest)
            save(path, manifest)
            return summarize(manifest, path)
    finally:
        if own_transport:
            transport.close()


def collect_optional(paper, mode="off", options=None):
    """Pipeline boundary: acquisition errors never become extraction failures."""
    if mode == "off":
        return None
    try:
        result = collect(paper, mode=mode, **(options or {}))
    except Exception as exc:
        # Exception messages from arbitrary transports may contain URL secrets.
        result = {"discovery_status": "failed", "error": type(exc).__name__}
    logger.info("Supplementary acquisition: %s", result)
    # Hand-imported SI settles a paper no automatic route can reach.
    if (result.get("discovery_status") not in {"complete", "none_found"} and not result.get("manual")) or result.get("refresh_failed") or any(
        result.get("counts", {}).get(s, 0) for s in ("failed", "blocked", "invalid_content", "not_found", "too_large")
    ) or any(
        item["status"] not in {"imported", "already_present"} for item in result.get("local_import", [])
    ):
        try:
            from libs.monitor import report_issue
            report_issue("supplementary_acquisition", "Supplementary acquisition incomplete",
                         doi=paper if isinstance(paper, str) else paper.get("doi"), details=result)
        except Exception:
            logger.warning("Could not record supplementary issue")
    return result
