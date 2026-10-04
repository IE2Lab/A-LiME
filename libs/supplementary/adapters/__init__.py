"""Pure Nature and conservative generic HTML parsers.

Additional publisher adapters require their own reviewed fixtures before being
advertised as supported. No attachment filename probing is performed.
"""

import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit, unquote

from bs4 import BeautifulSoup

from ..models import normalize_doi
from ..resolve import normalize_url

VERSION = "1"
ATTACHMENT = re.compile(r"supplement(?:ary|al)|supporting information|source\s*data|additional files?", re.I)
ADMIN = re.compile(r"peer[ -]?review|reporting summary|editorial|review history", re.I)
FORMATS = {"pdf", "xlsx", "xlsm", "xls", "doc", "docx", "zip", "csv", "tsv", "txt", "mp4", "mov", "avi", "cif"}


def role_for(label):
    text = label.lower()
    if ADMIN.search(text):
        return "editorial_material"
    if re.search(r"source\s*data", text):
        return "source_data"
    if re.search(r"movie|video|animation|audio", text):
        return "supplementary_media"
    if "method" in text:
        return "supplementary_methods"
    if re.search(r"supplement(?:ary|al)\s+data", text):
        return "supplementary_data"
    if ATTACHMENT.search(text):
        return "supplementary_information"
    return "other_attachment"


def parse_html(doi, url, html, *, inherited_identity=False):
    soup = BeautifulSoup(html, "lxml")
    host = (urlsplit(url).hostname or "").lower()
    nature = host == "nature.com" or host.endswith(".nature.com")
    adapter = "nature" if nature else "generic"
    identities = []
    for tag in soup.find_all("meta"):
        if (tag.get("name") or "").lower() in {"citation_doi", "dc.identifier", "dc.identifier.doi", "prism.doi"}:
            try:
                identities.append(normalize_doi(tag.get("content", "")))
            except ValueError:
                pass
    if identities and any(found != doi for found in identities):
        return {"status": "identity_mismatch", "adapter": adapter, "assets": [], "pages": []}
    verified = doi in identities
    if nature and doi.startswith("10.1038/"):
        slug = urlsplit(url).path.removeprefix("/articles/").rstrip("/").lower()
        verified = verified or slug == doi.split("/", 1)[1]
    if not verified and not inherited_identity:
        return {"status": "identity_unverified", "adapter": adapter, "assets": [], "pages": []}

    base_tag = soup.find("base", href=True)
    base = normalize_url(url, base_tag["href"]) if base_tag else url
    base = base or url
    assets, pages = [], []
    supported_section = False
    for section in soup.find_all(["section", "div"]):
        heading = section.find(["h2", "h3"], recursive=False)
        if heading and ATTACHMENT.search(heading.get_text(" ", strip=True)):
            supported_section = True
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("#"):
            continue
        target = normalize_url(base, href)
        if not target or target == url.split("#")[0]:
            continue
        # References to other works must never supply this paper's assets.
        if any(re.search(r"references?|bibliograph", " ".join(p.get("class", [])) + " " + p.get("id", ""), re.I)
               for p in a.parents if getattr(p, "attrs", None)):
            continue
        label = a.get_text(" ", strip=True)
        tracking = a.get("data-track-label", "")
        accessible = a.get("aria-label", "")
        section_label = ""
        for parent in a.parents:
            if parent.name in {"section", "div", "li"}:
                heading = parent.find(["h2", "h3"], recursive=False)
                if heading and ATTACHMENT.search(heading.get_text(" ", strip=True)):
                    section_label = heading.get_text(" ", strip=True)
                    break
        evidence = " ".join([label, tracking, accessible])
        is_moesm = nature and "moesm" in target.lower()
        if not (is_moesm or section_label or ATTACHMENT.search(evidence) or ADMIN.search(evidence)):
            continue
        # A supplement citation that points at a different article is not an index.
        path = urlsplit(target).path
        if "/articles/" in path and not is_moesm and not path.rstrip("/").endswith("supplementary-information"):
            continue
        suffix = PurePosixPath(unquote(path)).suffix.lower().lstrip(".")
        role = role_for(evidence)
        if role == "other_attachment" and section_label:
            role = role_for(section_label)
        candidate = {"url": target, "label": label or accessible or tracking,
                     "role": role, "format_hint": suffix if suffix in FORMATS else None,
                     "evidence": {"page": url, "label": label, "tracking_label": tracking,
                                  "section": section_label, "adapter": adapter, "adapter_version": VERSION,
                                  "identity": "verified" if verified else "linked_from_verified_page"},
                     "license": None, "license_source": None}
        # Nature MOESM / known files / explicit download endpoints are assets.
        if is_moesm or suffix in FORMATS or a.has_attr("download") or re.search(r"/download(?:/|$)", path):
            assets.append(candidate)
        elif ATTACHMENT.search(evidence):
            pages.append(candidate)
    return {"status": "complete" if assets or pages or supported_section else "unsupported_layout",
            "adapter": adapter, "assets": assets, "pages": pages}
