"""Resolve publisher deposits by exact parent DOI, never by a title match.

API: https://docs.figshare.com/v2/ (public articles search and article details).
Search summaries only enumerate candidates; each detail record is verified again.
"""

from pathlib import PurePosixPath
from urllib.parse import urlsplit

from . import role_for, FORMATS
from ..models import AcquisitionError, normalize_doi, now
from ..resolve import normalize_url

API = "https://api.figshare.com/v2"


def matches_parent(record, doi):
    """An explicit different resource_doi takes precedence over other hints."""
    resource = record.get("resource_doi")
    if resource:
        try:
            return normalize_doi(resource) == doi
        except ValueError:
            return False
    # Some newer deposits express the relationship using related_materials.
    for relation in record.get("related_materials") or []:
        if relation.get("relation") not in {"IsSupplementTo", "IsPartOf"}:
            continue
        try:
            if normalize_doi(relation.get("identifier", "")) == doi:
                return True
        except ValueError:
            pass
    return False


def parse_record(doi, record, api_url):
    if not isinstance(record, dict) or not matches_parent(record, doi):
        return {"status": "identity_mismatch", "assets": []}
    if record.get("is_embargoed") or record.get("is_confidential"):
        return {"status": "blocked", "assets": []}
    assets = []
    license_info = record.get("license")
    repository = record.get("url_public_html") or record.get("url") or ""
    publisher_deposit = urlsplit(repository).hostname in {"acs.figshare.com", "wiley.figshare.com"}
    for item in record.get("files") or []:
        if not isinstance(item, dict) or not item.get("download_url") or item.get("is_link_only"):
            continue
        url = normalize_url(api_url, item["download_url"])
        if not url:
            continue
        name = item.get("name") or "attachment"
        suffix = PurePosixPath(name).suffix.lower().lstrip(".")
        title = record.get("title") or ""
        role = role_for(title + " " + name)
        if role == "other_attachment":
            # Exact parent linkage makes it supplementary; distinguish data
            # from the publisher's SI document without treating a title match
            # or the filename alone as proof of identity.
            role = "supplementary_information" if suffix in {"pdf", "doc", "docx"} and publisher_deposit else "supplementary_data"
        if suffix in {"mp4", "mov", "avi"} and role != "editorial_material":
            role = "supplementary_media"
        assets.append({"url": url, "label": name, "role": role,
                       "format_hint": suffix if suffix in FORMATS else None,
                       "publisher_id": f"figshare:{record['id']}:{item['id']}" if record.get("id") and item.get("id") else None,
                       "original_filename": name,
                       "license": license_info, "license_source": api_url if license_info else None,
                       "evidence": {"page": api_url, "repository_page": repository,
                                    "adapter": "figshare", "adapter_version": "1",
                                    "identity": "exact_parent_doi", "parent_doi": doi,
                                    "record_id": record.get("id"), "record_version": record.get("version"),
                                    "file_id": item.get("id"), "label": title}})
    return {"status": "complete" if assets else "none_found", "assets": assets}


def discover(doi, transport, policy):
    observations, assets, seen = [], [], set()
    truncated = False
    for page in range(1, policy.max_api_pages + 1):
        entry = {"url": API + "/articles/search", "adapter": "figshare", "at": now(),
                 "query": {"resource_doi": doi, "page": page}}
        try:
            summaries, meta = transport.read_json(entry["url"],
                {"resource_doi": doi, "page_size": 100, "page": page})
            if not isinstance(summaries, list):
                raise AcquisitionError("invalid_content", "Figshare search returned an unexpected structure")
            entry.update(status="complete", matches=len(summaries), final_url=meta["final_url"])
        except AcquisitionError as exc:
            entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
            observations.append(entry)
            break
        observations.append(entry)
        for summary in summaries:
            record_id = summary.get("id") if isinstance(summary, dict) else None
            if not isinstance(record_id, int) or record_id <= 0 or record_id in seen:
                continue
            if len(seen) >= policy.max_api_records:
                truncated = True
                break
            seen.add(record_id)
            record_url = f"{API}/articles/{record_id}"
            detail_entry = {"url": record_url, "adapter": "figshare", "at": now()}
            try:
                record, meta = transport.read_json(record_url)
                parsed = parse_record(doi, record, record_url)
                detail_entry.update(status=parsed["status"], final_url=meta["final_url"])
                assets.extend(parsed["assets"])
            except AcquisitionError as exc:
                detail_entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
            observations.append(detail_entry)
        if truncated or len(summaries) < 100:
            break
        if page == policy.max_api_pages:
            truncated = True
    incomplete = truncated or any(e["status"] not in {"complete", "none_found"} for e in observations)
    status = "partial" if assets and incomplete else "complete" if assets else "none_found"
    if not assets and incomplete:
        status = "blocked" if any(e["status"] == "blocked" for e in observations) else "failed"
    return {"status": status, "assets": assets, "observations": observations, "truncated": truncated}
