"""Supplementary files deposited in PubMed Central, via the Europe PMC REST API.

API: https://europepmc.org/RestfulWebService (search, fullTextXML, supplementaryFiles).
This is publisher-independent: it covers open access articles from any
publisher that deposits in PMC (Advanced Science, PNAS, MDPI, Frontiers,
Springer OA, OA Wiley titles), including ones whose sites refuse scripts.
Europe PMC serves the files only as one ZIP per article; the service unpacks
it into child assets after download.
"""

from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from lxml import etree

from . import role_for, FORMATS
from ..models import AcquisitionError, normalize_doi, now

API = "https://www.ebi.ac.uk/europepmc/webservices/rest"
XLINK = "{http://www.w3.org/1999/xlink}"


def find_pmcid(doi, results):
    """The PMCID of the search hit whose own DOI equals the parent DOI."""
    for hit in results if isinstance(results, list) else []:
        try:
            if isinstance(hit, dict) and normalize_doi(hit.get("doi", "")) == doi and hit.get("pmcid"):
                return hit
        except ValueError:
            continue
    return None


def _caption(element):
    return " ".join(" ".join(element.xpath("./*[local-name()='label' or local-name()='caption']//text()")).split())


def parse_fulltext(doi, body):
    """Supplementary file names and labels from PMC JATS of the parent DOI."""
    try:
        root = etree.fromstring(body, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    except (etree.XMLSyntaxError, ValueError):
        raise AcquisitionError("invalid_content", "Invalid Europe PMC XML") from None
    # Only the article's own front matter; references carry other DOIs.
    identities = root.xpath("./*[local-name()='front']/*[local-name()='article-meta']"
                            "/*[local-name()='article-id'][@pub-id-type='doi']/text()")
    try:
        if not identities or any(normalize_doi(value) != doi for value in identities):
            return None
    except ValueError:
        return None
    members = {}
    for material in root.xpath(".//*[local-name()='supplementary-material' or local-name()='inline-supplementary-material']"):
        label = _caption(material)
        for node in material.xpath("descendant-or-self::*[@xlink:href]", namespaces={"xlink": XLINK[1:-1]}):
            name = PurePosixPath(node.get(XLINK + "href")).name
            if name and "://" not in node.get(XLINK + "href"):
                # Deposits caption either the material (Wiley) or its media (Springer Nature).
                members.setdefault(name, _caption(node) or label or material.get(XLINK + "title") or "Supplementary Information")
    return [{"name": name, "label": label} for name, label in members.items()]


def discover(doi, transport):
    observations = []
    url = f"{API}/search?" + urlencode({"query": f'DOI:"{doi}"', "format": "json", "resultType": "lite", "pageSize": 5})
    entry = {"url": url, "adapter": "europepmc", "at": now()}
    try:
        data, _ = transport.read_json(url)
        hit = find_pmcid(doi, (data.get("resultList") or {}).get("result") if isinstance(data, dict) else None)
        entry["status"] = "complete" if hit else "not_indexed"
        if not hit:
            entry["error"] = "Not in PubMed Central"
    except AcquisitionError as exc:
        entry.update(status=exc.status, error=str(exc), retry_after=exc.retry_after)
        hit = None
    observations.append(entry)
    if not hit:
        return {"status": "unavailable", "assets": [], "observations": observations, "truncated": False}
    pmcid = hit["pmcid"]
    url = f"{API}/{quote(pmcid)}/fullTextXML"
    entry = {"url": url, "adapter": "europepmc", "at": now(), "pmcid": pmcid}
    try:
        body, _ = transport.read(url, limit=20 * 1024**2, accept="application/xml")
        members = parse_fulltext(doi, body)
        entry["status"] = "identity_mismatch" if members is None else "complete" if members else "none_found"
    except AcquisitionError as exc:
        # 404 here means PMC holds metadata only (not the OA subset).
        entry.update(status="not_indexed" if exc.status == "not_found" else exc.status,
                     error="PMC full text unavailable" if exc.status == "not_found" else str(exc),
                     retry_after=exc.retry_after)
        members = None
    observations.append(entry)
    if not members:
        if members is None:
            return {"status": "unavailable", "assets": [], "observations": observations, "truncated": False}
        return {"status": "none_found", "assets": [], "observations": observations, "truncated": False,
                "authoritative": True}
    labels = " ".join(m["label"] for m in members)
    role = role_for(labels)
    asset = {"url": f"{API}/{quote(pmcid)}/supplementaryFiles?includeInlineImage=false",
             "label": f"PMC supplementary files ({len(members)})",
             "role": "supplementary_information" if role in {"other_attachment", "editorial_material"} else role,
             "format_hint": "zip", "original_filename": f"{pmcid}_supplementary.zip",
             "publisher_id": f"europepmc:{pmcid}", "bundle": True,
             "members": [{**m, "role": _member_role(m)} for m in members],
             "license": None, "license_source": None,
             "evidence": {"page": url, "adapter": "europepmc", "adapter_version": "1",
                          "identity": "exact_parent_doi", "parent_doi": doi, "pmcid": pmcid}}
    return {"status": "complete", "assets": [asset], "observations": observations, "truncated": False,
            "authoritative": True}


def _member_role(member):
    suffix = PurePosixPath(member["name"]).suffix.lower().lstrip(".")
    if suffix in {"mp4", "mov", "avi"}:
        return "supplementary_media"
    role = role_for(member["label"] + " " + member["name"])
    if role == "other_attachment" and suffix in FORMATS:
        role = "supplementary_information"
    return role
