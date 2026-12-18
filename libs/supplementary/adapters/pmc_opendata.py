"""Per-file copies of PMC Open Access articles in NLM's AWS Open Data bucket.

Bucket: https://pmc-oa-opendata.s3.amazonaws.com (no robots.txt; public,
documented at https://pmc.ncbi.nlm.nih.gov/tools/pmcaws/). Each article
version is a folder ``PMC<id>.<n>/`` holding the publisher's supplementary
files under their original names (``41467_2025_64278_MOESM1_ESM.pdf``) and a
metadata JSON naming the DOI, the licence and every media file.

This is a mirror for files a publisher lists but its file host refuses to
scripts (static-content.springer.com disallows every crawler in robots.txt).
It never discovers new attachments: only an asset the publisher page already
listed, with the same file name, gets the mirror URL, and only when the
metadata JSON names the parent DOI.
"""

from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote, urlencode, urlsplit

from ..models import AcquisitionError, normalize_doi, now

BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
IDCONV = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
_KEY = re.compile(r"<Key>([^<]+)</Key>")
_PMCID = re.compile(r"^PMC\d+$")


def lookup_pmcid(doi, transport, observations):
    """The PMCID NCBI's ID converter gives for ``doi``, or ``None``."""
    url = IDCONV + "?" + urlencode({"ids": doi, "format": "json", "tool": "a-lime"})
    entry = {"url": url, "adapter": "pmc_opendata", "at": now()}
    try:
        data, _ = transport.read_json(url)
        records = data.get("records") if isinstance(data, dict) else None
        hit = next((r for r in records or [] if isinstance(r, dict) and r.get("pmcid")
                    and _same_doi(r.get("doi"), doi)), None)
        entry["status"] = "complete" if hit else "not_indexed"
    except AcquisitionError as exc:
        entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
        hit = None
    observations.append(entry)
    pmcid = hit and hit["pmcid"]
    return pmcid if pmcid and _PMCID.match(pmcid) else None


def _same_doi(value, doi):
    try:
        return normalize_doi(value or "") == doi
    except ValueError:
        return False


def latest_version(keys, pmcid):
    """``PMC123.2`` from object keys ``PMC123.1/...``, ``PMC123.2/...``; ``None`` if absent."""
    versions = set()
    for key in keys:
        match = re.match(rf"^{re.escape(pmcid)}\.(\d+)/", key)
        if match:
            versions.add(int(match[1]))
    return f"{pmcid}.{max(versions)}" if versions else None


def media_files(metadata, folder):
    """``{file name: https URL}`` for every media file the metadata JSON lists."""
    files = {}
    for value in metadata.get("media_urls") or []:
        if not isinstance(value, str) or not value.startswith(f"s3://pmc-oa-opendata/{folder}/"):
            continue
        name = PurePosixPath(unquote(urlsplit(value).path)).name
        if name:
            files[name] = f"{BUCKET}/{quote(folder)}/{quote(name)}"
    return files


def discover(doi, transport, pmcid=None):
    """Mirror URLs for the article's files, verified against the parent DOI.

    Returns ``{"status", "files", "license", "pmcid", "observations"}``;
    ``files`` maps an original file name to its https URL in the bucket.
    """
    observations = []
    empty = {"status": "unavailable", "files": {}, "license": None, "pmcid": pmcid, "observations": observations}
    if pmcid is not None and not _PMCID.match(pmcid):
        pmcid = None
    pmcid = pmcid or lookup_pmcid(doi, transport, observations)
    if not pmcid:
        return empty
    empty["pmcid"] = pmcid
    url = f"{BUCKET}/?" + urlencode({"list-type": "2", "prefix": pmcid + "."})
    entry = {"url": url, "adapter": "pmc_opendata", "at": now(), "pmcid": pmcid}
    try:
        body, _ = transport.read(url, limit=2 * 1024**2, accept="application/xml")
        folder = latest_version(_KEY.findall(body.decode("utf-8", errors="replace")), pmcid)
        entry["status"] = "complete" if folder else "not_indexed"
    except AcquisitionError as exc:
        entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
        folder = None
    observations.append(entry)
    if not folder:
        return empty
    url = f"{BUCKET}/{folder}/{folder}.json"
    entry = {"url": url, "adapter": "pmc_opendata", "at": now(), "pmcid": pmcid}
    try:
        metadata, _ = transport.read_json(url)
        if not isinstance(metadata, dict) or not _same_doi(metadata.get("doi"), doi):
            entry["status"] = "identity_mismatch"
            observations.append(entry)
            return empty
        entry["status"] = "complete"
    except AcquisitionError as exc:
        entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
        observations.append(entry)
        return empty
    observations.append(entry)
    license_code = metadata.get("license_code") if metadata.get("is_pmc_openaccess") else None
    return {"status": "complete", "files": media_files(metadata, folder), "license": license_code,
            "pmcid": pmcid, "folder": folder, "metadata_url": url, "observations": observations}
