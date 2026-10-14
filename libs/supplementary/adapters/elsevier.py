"""Elsevier supplementary objects from cached XML or the documented META API.

No mmc filenames are probed. Only refs/EIDs present in publisher metadata are
used. Main figures and article PDFs are excluded.
"""

from pathlib import Path
import re
from urllib.parse import quote

from lxml import etree

from . import role_for, FORMATS
from ..models import AcquisitionError, normalize_doi, now
from ..resolve import normalize_url

API = "https://api.elsevier.com/content/object"


def parse_xml(doi, body, source, *, trusted_metadata=False, prefer_api=False):
    try:
        root = etree.fromstring(body, etree.XMLParser(resolve_entities=False, no_network=True))
    except (etree.XMLSyntaxError, ValueError):
        raise AcquisitionError("invalid_content", "Invalid publisher XML") from None
    identities = root.xpath(".//*[local-name()='coredata']/*[local-name()='doi']/text()")
    if identities:
        try:
            verified = all(normalize_doi(value) == doi for value in identities)
        except ValueError:
            verified = False
        if not verified:
            return {"status": "identity_mismatch", "assets": []}
    elif not trusted_metadata:
        return {"status": "identity_unverified", "assets": []}
    if root.xpath(".//*[local-name()='service-error' or local-name()='error-response']") or etree.QName(root).localname in {"service-error", "error-response"}:
        return {"status": "blocked", "assets": []}
    refs = {}
    for component in root.xpath(".//*[local-name()='e-component' or local-name()='supplementary-material']"):
        label = " ".join(" ".join(component.itertext()).split()) or "Supplementary Information"
        for link in component.xpath(".//*[@locator]"):
            refs[link.get("locator")] = label
    assets = []
    for element in root.xpath(".//*[local-name()='attachment']"):
        fields = {etree.QName(child).localname: (child.text or "").strip()
                  for child in element if isinstance(child.tag, str)}
        ref = fields.get("ref") or fields.get("file-basename") or ""
        name = fields.get("filename", "")
        attachment_type = fields.get("type") or fields.get("attachment-type", "")
        if not (ref in refs or re.fullmatch(r"mmc\d+", ref, re.I) or "SUPPLEMENT" in attachment_type.upper()):
            continue
        eid = fields.get("eid") or fields.get("attachment-eid")
        raw_url = fields.get("url") or fields.get("ucs-locator")
        advertised = normalize_url(source, raw_url) if raw_url else None
        api_url = f"{API}/eid/{quote(eid, safe='')}" if eid else None
        urls = [u for u in ([api_url, advertised] if prefer_api else [advertised, api_url]) if u]
        urls = list(dict.fromkeys(urls))
        if not urls:
            continue
        suffix = Path(name).suffix.lower().lstrip(".")
        label = refs.get(ref, "Supplementary Information")
        role = role_for(label)
        if role == "other_attachment":
            role = "supplementary_information"
        if suffix in {"mp4", "mov", "avi"}:
            role = "supplementary_media"
        assets.append({"url": urls[0], "alternate_urls": urls[1:], "label": label + (f" ({name})" if name else ""),
                       "role": role, "format_hint": suffix if suffix in FORMATS else None,
                       "original_filename": name, "publisher_id": f"elsevier:{eid or ref}",
                       "license": None, "license_source": None,
                       "evidence": {"page": source, "adapter": "elsevier_xml", "adapter_version": "1",
                                    "identity": "exact_parent_doi" if identities else "doi_scoped_api",
                                    "parent_doi": doi, "ref": ref, "eid": eid, "label": label}})
    return {"status": "complete" if assets else "none_found", "assets": assets}


def discover(doi, transport, *, cache_dir="elsevier_LMB_xml"):
    observations = []
    api_key = bool(getattr(transport, "api_keys", {}).get("elsevier"))
    # Restrict lookup to the deterministic file produced by the existing main
    # pipeline, and verify its embedded DOI before using attachment metadata.
    cached = Path(cache_dir) / (doi.replace("/", "_") + ".xml")
    if cached.is_file():
        entry = {"url": str(cached), "adapter": "elsevier_xml", "at": now(), "local": True}
        try:
            if cached.stat().st_size > 20 * 1024**2:
                raise AcquisitionError("too_large", "Cached XML exceeds parser limit")
            parsed = parse_xml(doi, cached.read_bytes(), str(cached), prefer_api=api_key)
            entry["status"] = parsed["status"]
            observations.append(entry)
            if parsed["assets"]:
                return {**parsed, "observations": observations, "truncated": False}
        except AcquisitionError as exc:
            entry.update(status=exc.status, error=str(exc))
            observations.append(entry)
    if not api_key:
        observations.append({"url": API, "adapter": "elsevier_xml", "at": now(),
                             "status": "missing_credentials", "error": "ELSEVIER_API_KEY is not configured"})
        return {"status": "unavailable", "assets": [], "observations": observations, "truncated": False}
    url = f"{API}/doi/{quote(doi, safe='/')}?view=META"
    entry = {"url": url, "adapter": "elsevier_xml", "at": now()}
    try:
        body, meta = transport.read(url, accept="text/xml")
        # API identity can only be inherited on an unchanged DOI-scoped URL.
        parsed = parse_xml(doi, body, url, trusted_metadata=meta["final_url"] == url, prefer_api=True)
        entry.update(status=parsed["status"], final_url=meta["final_url"])
        # META lists every attachment of the verified article, figures
        # included, so no supplementary entries means the paper has none.
        parsed["authoritative"] = parsed["status"] == "none_found"
    except AcquisitionError as exc:
        entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
        parsed = {"status": exc.status, "assets": []}
    observations.append(entry)
    return {**parsed, "observations": observations, "truncated": False}
