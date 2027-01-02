"""Pure publisher HTML parsing; API resolvers live in sibling modules."""

import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit, unquote

from bs4 import BeautifulSoup

from libs.structures import FORMATS as STRUCTURES, structure_format

from ..models import normalize_doi
from ..resolve import normalize_url

VERSION = "2"
ATTACHMENT = re.compile(r"supplement(?:ary|al)|supporting information|source\s*data|additional files?", re.I)
ADMIN = re.compile(r"peer[ -]?review|reporting summary|editorial|review history", re.I)
FORMATS = {"pdf", "xlsx", "xlsm", "xls", "doc", "docx", "zip", "csv", "tsv", "txt", "mp4", "mov", "avi", *STRUCTURES}


def publisher_for_host(host):
    for publisher, domains in {
        "nature": ("nature.com",), "springer": ("springer.com", "springernature.com", "biomedcentral.com"),
        "wiley": ("onlinelibrary.wiley.com",), "acs": ("pubs.acs.org",),
        "rsc": ("rsc.org",), "elsevier": ("sciencedirect.com", "linkinghub.elsevier.com"),
        "mdpi": ("mdpi.com",), "iop": ("iop.org",), "pnas": ("pnas.org",),
    }.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return publisher
    return "generic"


def url_identifies_article(adapter, url, doi):
    path = unquote(urlsplit(url).path).lower().rstrip("/")
    if adapter in {"wiley", "acs", "pnas"}:
        return any(path == prefix + doi for prefix in ("/doi/", "/doi/full/", "/doi/abs/", "/doi/suppl/"))
    if adapter == "springer":
        return path == "/article/" + doi or path == "/articles/" + doi
    if adapter == "rsc" and doi.startswith("10.1039/"):
        return bool(re.fullmatch(r"/en/content/article(?:landing|html)/\d{4}/[^/]+/" + re.escape(doi.split("/", 1)[1]), path))
    return False


def is_publisher_asset(adapter, url):
    path = urlsplit(url).path.lower()
    return bool({
        "nature": "moesm" in path,
        "springer": "moesm" in path or "/esm/" in path,
        "wiley": "/supinfo/" in path or "/action/downloadsupplement" in path,
        "acs": "/suppl_file/" in path,
        "rsc": "/suppdata/" in path and PurePosixPath(path).suffix.lstrip(".") in FORMATS,
        "elsevier": bool(re.search(r"-mmc\d+\.", path)),
        "mdpi": "/article_deploy/" in path and "supplementary" in path,
        "iop": "/suppdata/" in path,
        "pnas": "/suppl/" in path and PurePosixPath(path).suffix.lstrip(".") in FORMATS,
    }.get(adapter, False))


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
    adapter = publisher_for_host(host)
    nature = adapter == "nature"
    identities = []
    for tag in soup.find_all("meta"):
        if (tag.get("name") or tag.get("property") or "").lower() in {"citation_doi", "dc.identifier", "dc.identifier.doi", "prism.doi"}:
            try:
                identities.append(normalize_doi(tag.get("content", "")))
            except ValueError:
                pass
    if identities and any(found != doi for found in identities):
        return {"status": "identity_mismatch", "adapter": adapter, "assets": [], "pages": []}
    verified = doi in identities or url_identifies_article(adapter, url, doi)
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
    for section in soup.find_all(["section", "div", "aside"]):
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
            if parent.name in {"section", "div", "li", "aside"}:
                heading = parent.find(["h2", "h3"], recursive=False)
                if heading and ATTACHMENT.search(heading.get_text(" ", strip=True)):
                    section_label = heading.get_text(" ", strip=True)
                    break
                marker = " ".join(parent.get("class", [])) + " " + parent.get("id", "")
                if re.search(r"supplement|supporting[-_]?(?:info|material)|additional[-_]?files", marker, re.I):
                    section_label = "Supplementary Information"
                    supported_section = True
                    break
        evidence = " ".join([label, tracking, accessible])
        publisher_asset = is_publisher_asset(adapter, target)
        if not (publisher_asset or section_label or ATTACHMENT.search(evidence) or ADMIN.search(evidence)):
            continue
        # A supplement citation that points at a different article is not an index.
        path = urlsplit(target).path
        if "/articles/" in path and not publisher_asset and not path.rstrip("/").endswith("supplementary-information"):
            continue
        suffix = structure_format(unquote(path)) or PurePosixPath(unquote(path)).suffix.lower().lstrip(".")
        role = role_for(evidence)
        if role == "other_attachment" and section_label:
            role = role_for(section_label)
        if role == "other_attachment" and publisher_asset:
            role = "supplementary_information"
        candidate = {"url": target, "label": label or accessible or tracking,
                     "role": role, "format_hint": suffix if suffix in FORMATS else None,
                     "evidence": {"page": url, "label": label, "tracking_label": tracking,
                                  "section": section_label, "adapter": adapter, "adapter_version": VERSION,
                                  "identity": "verified" if verified else "linked_from_verified_page"},
                     "license": None, "license_source": None}
        # Nature MOESM / known files / explicit download endpoints are assets.
        if publisher_asset or suffix in FORMATS or a.has_attr("download") or re.search(r"/download(?:/|$)", path):
            assets.append(candidate)
        elif ATTACHMENT.search(evidence):
            pages.append(candidate)
    return {"status": "complete" if assets or pages or supported_section else "unsupported_layout",
            "adapter": adapter, "assets": assets, "pages": pages}
