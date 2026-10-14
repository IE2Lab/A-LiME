"""Springer/BMC supplementary objects from the Springer Nature Open Access API.

API: https://dev.springernature.com/ (openaccess/jats, key as a query parameter).
link.springer.com disallows crawlers in robots.txt, so HTML discovery cannot
work there. The JATS lists each ESM file by its MediaObjects path, and
media.springernature.com serves it at the same springer-static/esm path that
nature.com pages link to. Subscription articles are not covered by this API.
"""

from pathlib import PurePosixPath
from urllib.parse import quote

from lxml import etree

from . import role_for, FORMATS
from ..models import AcquisitionError, normalize_doi, now

API = "https://api.springernature.com/openaccess/jats"
MEDIA = "https://media.springernature.com/original/springer-static/esm/art%3A{doi}/{href}"
XLINK = "{http://www.w3.org/1999/xlink}"
IMAGES = {"png", "jpg", "jpeg", "gif", "tif", "tiff", "bmp"}


def parse_jats(doi, body, source):
    try:
        root = etree.fromstring(body, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    except (etree.XMLSyntaxError, ValueError):
        raise AcquisitionError("invalid_content", "Invalid Springer JATS") from None
    articles = root.xpath(".//*[local-name()='article']")
    if not articles:
        return {"status": "not_indexed", "assets": []}
    identities = articles[0].xpath(".//*[local-name()='article-meta']/*[local-name()='article-id'][@pub-id-type='doi']/text()")
    try:
        if not identities or any(normalize_doi(value) != doi for value in identities):
            return {"status": "identity_mismatch", "assets": []}
    except ValueError:
        return {"status": "identity_mismatch", "assets": []}
    assets = []
    for material in articles[0].xpath(".//*[local-name()='supplementary-material']"):
        caption = " ".join(" ".join(material.xpath(".//*[local-name()='caption']//text()")).split())
        label = " ".join(filter(None, [material.get(XLINK + "title"), caption])) or "Supplementary Information"
        for node in material.xpath("descendant-or-self::*[@xlink:href]", namespaces={"xlink": XLINK[1:-1]}):
            href = node.get(XLINK + "href")
            # Only relative MediaObjects paths from this record become URLs.
            if not href.startswith("MediaObjects/") or ".." in href or "://" in href:
                continue
            name = PurePosixPath(href).name
            suffix = PurePosixPath(name).suffix.lower().lstrip(".")
            role = role_for(label)
            if role == "other_attachment":
                role = "supplementary_information"
            if suffix in {"mp4", "mov", "avi"}:
                role = "supplementary_media"
            if suffix in IMAGES:
                # Standalone ESM images are graphical abstracts or figure copies.
                role = "other_attachment"
            assets.append({"url": MEDIA.format(doi=quote(doi, safe=""), href=quote(href, safe="/")),
                           "label": label + f" ({name})", "role": role,
                           "format_hint": suffix if suffix in FORMATS else None,
                           "original_filename": name, "publisher_id": name,
                           "license": None, "license_source": None,
                           "evidence": {"page": source, "adapter": "springer_api", "adapter_version": "1",
                                        "identity": "exact_parent_doi", "parent_doi": doi,
                                        "esm_id": material.get("id"), "label": label}})
    # A verified OA record that lists no ESM is evidence the paper has none.
    return {"status": "complete" if assets else "none_found", "assets": assets, "authoritative": True}


def discover(doi, transport):
    url = f"{API}?q={quote('doi:' + doi, safe=':/')}"
    entry = {"url": url, "adapter": "springer_api", "at": now()}
    if not getattr(transport, "api_keys", {}).get("springer"):
        entry.update(status="missing_credentials", error="SPRINGER_API_KEY is not configured")
        return {"status": "unavailable", "assets": [], "observations": [entry], "truncated": False}
    try:
        body, _ = transport.read(url, accept="application/xml")
        parsed = parse_jats(doi, body, url)
        entry["status"] = parsed["status"]
        if parsed["status"] == "not_indexed":
            entry["error"] = "Not in the Springer Nature open access corpus"
    except AcquisitionError as exc:
        entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
        parsed = {"status": exc.status, "assets": []}
    return {**parsed, "observations": [entry], "truncated": False}
