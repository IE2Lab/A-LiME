"""Publisher-independent and API routes: Europe PMC bundles, Springer OA JATS, Elsevier misses."""

import io
import json
from pathlib import Path
from unittest.mock import Mock
import zipfile

import pymupdf
import pytest

from libs.supplementary import collect, Policy
from libs.supplementary.adapters import europepmc, pmc_opendata, springer, elsevier
from libs.supplementary.adapters.europepmc import discover as real_europepmc_discover
from libs.supplementary.download import Transport
from libs.supplementary.manifest import checksum
from libs.supplementary.models import AcquisitionError

WILEY_DOI = "10.1002/adma.202515906"
PMCID = "PMC12966975"
# Trimmed from the real Europe PMC fullTextXML of PMC12966975 (2026-10-14).
PMC_XML = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
<article-id pub-id-type="pmcid">{PMCID}</article-id><article-id pub-id-type="doi">{WILEY_DOI}</article-id>
</article-meta></front><body/><back>
<supplementary-material id="adma71331-supinfo-0001" position="float"/>
<supplementary-material id="adma71331-supitem-0001" position="float"><caption><p>Supporting Information</p></caption>
<media xlink:href="ADMA-38-e15906-s001.docx" mimetype="application"/></supplementary-material>
<supplementary-material id="adma71331-supitem-0002"><caption><p>Peer review file</p></caption>
<media xlink:href="ADMA-38-e15906-s002.pdf"/></supplementary-material>
<ref-list><ref><element-citation><pub-id pub-id-type="doi">10.1234/other</pub-id></element-citation></ref></ref-list>
</back></article>""".encode()

SPRINGER_DOI = "10.1007/s40820-026-02349-8"
# Trimmed from the real openaccess/jats response for this DOI.
JATS = f"""<response><records><article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
<article-id pub-id-type="doi">{SPRINGER_DOI}</article-id></article-meta></front><back><app>
<supplementary-material content-type="local-data" id="MOESM1" xlink:title="Supplementary Information">
<media mimetype="application" mime-subtype="msword" xlink:href="MediaObjects/40820_2026_2349_MOESM1_ESM.docx">
<caption><p>Supplementary file1 (DOCX 16770 KB)</p></caption></media></supplementary-material>
<supplementary-material id="MOESM2" xlink:title="Electronic Supplementary Material">
<graphic xlink:href="MediaObjects/40820_2026_2349_MOESM2_ESM.png"><caption><p>Graphical Abstract</p></caption></graphic>
</supplementary-material></app></back></article></records></response>""".encode()


def docx_bytes(text="SI"):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", f"<w:document><w:body><w:p>{text}</w:p></w:body></w:document>")
    return body.getvalue()


def bundle_bytes():
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as archive:
        archive.writestr("ADMA-38-e15906-s001.docx", docx_bytes())
        archive.writestr("ADMA-38-e15906-s002.pdf", b"%PDF-1.4 peer review")
        archive.writestr("figure.png", b"\x89PNG\r\n\x1a\n")
    return body.getvalue()


class PmcTransport:
    """Wiley's site refuses scripts; Europe PMC has the OA deposit."""

    def __init__(self, hits=None, xml=PMC_XML, bundle=None):
        self.hits = hits if hits is not None else [{"doi": WILEY_DOI.upper(), "pmcid": PMCID}]
        self.xml, self.bundle = xml, bundle or bundle_bytes()
        self.reads, self.downloads = [], []
        self.api_keys = {}

    def read_json(self, url, payload=None):
        self.reads.append(url)
        if url.startswith("https://api.figshare.com"):
            return [], {"final_url": url}
        if url.startswith(pmc_opendata.IDCONV):
            return {"records": []}, {"final_url": url}  # Not in the PMC Open Data bucket.
        assert url.startswith(europepmc.API + "/search?")
        return {"resultList": {"result": self.hits}}, {"final_url": url}

    def read(self, url, **kwargs):
        self.reads.append(url)
        if url.startswith(europepmc.API):
            return self.xml, {"final_url": url}
        raise AcquisitionError("blocked", "HTTP 403")

    def download(self, url, directory, asset_id, limit, attempts, **kwargs):
        self.downloads.append(url)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{asset_id}__bundle.zip"
        path.write_bytes(self.bundle)
        return {"path": "assets/" + path.name, "sha256": checksum(path), "bytes": len(self.bundle),
                "format": "zip", "validation": "passed"}


def mock_response(body=b"", status=200, headers=None):
    return Mock(status_code=status, headers=headers or {}, iter_content=lambda _: iter([body]))


@pytest.fixture
def pmc(monkeypatch):
    monkeypatch.setattr(europepmc, "discover", real_europepmc_discover)


def manifest_at(result):
    return json.loads(Path(result["manifest_path"]).read_text())


def test_blocked_publisher_recovers_through_europepmc_bundle(tmp_path, pmc):
    transport = PmcTransport()
    result = collect(WILEY_DOI, root=tmp_path, transport=transport)
    assert result["discovery_status"] == "complete"
    assert transport.downloads == [f"{europepmc.API}/{PMCID}/supplementaryFiles?includeInlineImage=false"]
    assets = {a.get("original_filename") or a["publisher_id"]: a for a in manifest_at(result)["assets"]}
    si = assets["ADMA-38-e15906-s001.docx"]
    assert si["status"] == "downloaded" and si["format"] == "docx" and si["eligible"]
    assert si["parent_doi"] == WILEY_DOI and si["labels"] == ["Supporting Information"]
    assert (Path(result["manifest_path"]).parent / si["path"]).read_bytes() == docx_bytes()
    # Policy still applies to unpacked members: peer review and images stay out.
    assert assets[f"europepmc:{PMCID}:ADMA-38-e15906-s002.pdf"]["status"] == "skipped_policy"
    assert assets[f"europepmc:{PMCID}:figure.png"]["status"] == "skipped_policy"
    assert result["counts"]["downloaded"] == 2  # The bundle and the SI document.

    again = collect(WILEY_DOI, root=tmp_path, transport=transport)
    assert len(transport.downloads) == 1 and again["total"] == result["total"]
    assert manifest_at(again)["assets"] == manifest_at(result)["assets"]


def test_unpacked_member_is_restored_from_retained_bundle(tmp_path, pmc):
    transport = PmcTransport()
    result = collect(WILEY_DOI, root=tmp_path, transport=transport)
    directory = Path(result["manifest_path"]).parent
    si = next(a for a in manifest_at(result)["assets"] if a.get("format") == "docx")
    (directory / si["path"]).write_bytes(b"corrupted")
    collect(WILEY_DOI, root=tmp_path, transport=transport)
    assert len(transport.downloads) == 1
    assert (directory / si["path"]).read_bytes() == docx_bytes()


def test_europepmc_requires_exact_parent_doi(tmp_path, pmc):
    other = PmcTransport(hits=[{"doi": "10.1002/adma.202515907", "pmcid": "PMC1"}])
    result = collect(WILEY_DOI, mode="discover", root=tmp_path / "a", transport=other)
    assert result["discovery_status"] == "blocked" and result["total"] == 0
    assert "europepmc: Not in PubMed Central" in result["diagnostics"]
    wrong_xml = PmcTransport(xml=PMC_XML.replace(WILEY_DOI.encode(), b"10.1002/other"))
    result = collect(WILEY_DOI, mode="discover", root=tmp_path / "b", transport=wrong_xml)
    assert result["total"] == 0 and result["discovery_status"] == "blocked"


def test_europepmc_without_supplements_is_a_verified_miss(tmp_path, pmc):
    transport = PmcTransport(xml=PMC_XML.split(b"<supplementary-material")[0] + b"</back></article>")
    result = collect(WILEY_DOI, mode="discover", root=tmp_path, transport=transport)
    assert result["discovery_status"] == "none_found" and result["diagnostics"] == ["html: HTTP 403"]


def test_europepmc_not_reached_when_publisher_page_succeeds(tmp_path, pmc):
    class Open(PmcTransport):
        def read(self, url, **kwargs):
            self.reads.append(url)
            html = f'<meta name="citation_doi" content="{WILEY_DOI}"><a href="/doi/suppl/{WILEY_DOI}/supinfo/si.pdf">Supporting Information</a>'
            return html.encode(), {"final_url": f"https://onlinelibrary.wiley.com/doi/{WILEY_DOI}"}
    transport = Open()
    result = collect(WILEY_DOI, mode="discover", root=tmp_path, transport=transport)
    assert result["discovery_status"] == "complete"
    assert not any(url.startswith(europepmc.API) for url in transport.reads)


NATURE_DOI = "10.1038/s41467-026-70570-5"
NATURE_PMCID = "PMC13133129"
ESM = f"https://static-content.springer.com/esm/art%3A10.1038%2Fs41467-026-70570-5/MediaObjects/41467_2026_70570_MOESM{{}}_ESM.{{}}"
NATURE_PAGE = f"""<html><head><meta name="citation_doi" content="{NATURE_DOI}"></head><body>
<section data-title="Supplementary information"><h2>Supplementary information</h2>
<a data-track-label="supplementary information" href="{ESM.format(1, 'pdf')}">Supplementary Information</a>
<a data-track-label="source data" href="{ESM.format(2, 'xlsx')}">Source data</a>
</section></body></html>"""
# Trimmed from the real Europe PMC fullTextXML: captions sit inside <media>.
NATURE_XML = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
<article-id pub-id-type="doi">{NATURE_DOI}</article-id></article-meta></front><back>
<supplementary-material id="MOESM1"><media xlink:href="41467_2026_70570_MOESM1_ESM.pdf">
<caption><p>Supplementary Information</p></caption></media></supplementary-material>
<supplementary-material id="MOESM7"><media xlink:href="41467_2026_70570_MOESM7_ESM.pdf">
<caption><p>Transparent Peer Review file</p></caption></media></supplementary-material>
</back></article>""".encode()


def nature_bundle():
    with pymupdf.open() as document:
        document.new_page()
        pdf = document.tobytes()
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as archive:
        archive.writestr("41467_2026_70570_MOESM1_ESM.pdf", pdf)
        archive.writestr("41467_2026_70570_MOESM7_ESM.pdf", pdf)
    return body.getvalue()


class RobotsWalledNature(PmcTransport):
    """The article page is open; every file on its host is refused by robots.txt."""

    def __init__(self, pmc_available=True):
        super().__init__(hits=[{"doi": NATURE_DOI, "pmcid": NATURE_PMCID}] if pmc_available else [],
                         xml=NATURE_XML, bundle=nature_bundle())

    def read(self, url, **kwargs):
        self.reads.append(url)
        if url.startswith(europepmc.API):
            return self.xml, {"final_url": url}
        return NATURE_PAGE.encode(), {"final_url": f"https://www.nature.com/articles/{NATURE_DOI.split('/')[1]}"}

    def download(self, url, *args, **kwargs):
        if "static-content.springer.com" in url:
            self.downloads.append(url)
            raise AcquisitionError("blocked", "Disallowed by robots policy")
        return super().download(url, *args, **kwargs)


def publisher_assets(result):
    return {a["publisher_id"]: a for a in manifest_at(result)["assets"] if a["urls"] and not a.get("bundle")}


def test_robots_blocked_files_recover_through_europepmc(tmp_path, pmc):
    transport = RobotsWalledNature()
    result = collect(NATURE_DOI, root=tmp_path, transport=transport)
    assets = publisher_assets(result)
    blocked = assets["41467_2026_70570_MOESM1_ESM.pdf"]
    assert blocked["status"] == "superseded" and not blocked["eligible"]
    held = next(a for a in manifest_at(result)["assets"] if a["id"] == blocked["superseded_by"])
    assert held["status"] == "downloaded" and held["eligible"] and held["format"] == "pdf"
    # PMC holds no copy of the source data under that name: it stays visibly missing.
    assert assets["41467_2026_70570_MOESM2_ESM.xlsx"]["status"] == "blocked"
    assert result["counts"]["blocked"] == 1


def test_policy_excludes_peer_review_file_captioned_on_its_media(tmp_path, pmc):
    result = collect(NATURE_DOI, root=tmp_path, transport=RobotsWalledNature())
    member = next(a for a in manifest_at(result)["assets"]
                  if a["publisher_id"] == f"europepmc:{NATURE_PMCID}:41467_2026_70570_MOESM7_ESM.pdf")
    assert member["labels"] == ["Transparent Peer Review file"]
    assert member["status"] == "skipped_policy" and not member["eligible"]


def test_blocked_status_from_an_earlier_run_still_recovers(tmp_path, pmc):
    # The saved state of papers acquired before this route existed.
    outside_pmc = RobotsWalledNature(pmc_available=False)
    first = collect(NATURE_DOI, root=tmp_path, transport=outside_pmc)
    assert first["counts"]["blocked"] == 2
    path = Path(first["manifest_path"])
    manifest = json.loads(path.read_text())
    del manifest["pmc_recovery"]
    path.write_text(json.dumps(manifest))
    result = collect(NATURE_DOI, root=tmp_path, transport=RobotsWalledNature())
    assert result["counts"]["blocked"] == 1 and result["counts"]["downloaded"] == 2


def test_recovery_is_not_repeated_for_a_paper_outside_pmc(tmp_path, pmc):
    transport = RobotsWalledNature(pmc_available=False)
    collect(NATURE_DOI, root=tmp_path, transport=transport)
    searches = sum(url.startswith(europepmc.API + "/search") for url in transport.reads)
    assert searches == 1
    collect(NATURE_DOI, root=tmp_path, transport=transport)
    assert sum(url.startswith(europepmc.API + "/search") for url in transport.reads) == searches
    collect(NATURE_DOI, root=tmp_path, transport=transport, retry_failed=True)
    assert sum(url.startswith(europepmc.API + "/search") for url in transport.reads) == searches + 1


def test_recovered_file_is_not_requested_from_the_publisher_again(tmp_path, pmc):
    transport = RobotsWalledNature()
    collect(NATURE_DOI, root=tmp_path, transport=transport)
    collect(NATURE_DOI, root=tmp_path, transport=transport, retry_failed=True)
    requests_for_si = [url for url in transport.downloads if "MOESM1" in url]
    assert len(requests_for_si) == 1


def test_no_recovery_when_publisher_files_download(tmp_path, pmc):
    class Open(RobotsWalledNature):
        def download(self, url, directory, asset_id, limit, attempts, **kwargs):
            self.downloads.append(url)
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{asset_id}__file.pdf"
            path.write_bytes(b"%PDF-1.4 " + asset_id.encode())
            return {"path": "assets/" + path.name, "sha256": checksum(path), "bytes": path.stat().st_size,
                    "format": "pdf", "validation": "passed"}
    transport = Open()
    result = collect(NATURE_DOI, root=tmp_path, transport=transport)
    assert result["counts"]["blocked"] == 0
    assert not any(url.startswith(europepmc.API) for url in transport.reads)


def test_discover_mode_never_recovers(tmp_path, pmc):
    transport = RobotsWalledNature()
    collect(NATURE_DOI, mode="discover", root=tmp_path, transport=transport)
    assert not any(url.startswith(europepmc.API) for url in transport.reads)


def test_springer_jats_maps_esm_to_publisher_media_host():
    result = springer.parse_jats(SPRINGER_DOI, JATS, springer.API)
    assert result["status"] == "complete" and result["authoritative"]
    docx, png = result["assets"]
    assert docx["url"] == ("https://media.springernature.com/original/springer-static/esm/"
                           "art%3A10.1007%2Fs40820-026-02349-8/MediaObjects/40820_2026_2349_MOESM1_ESM.docx")
    assert docx["role"] == "supplementary_information" and docx["publisher_id"] == "40820_2026_2349_MOESM1_ESM.docx"
    assert png["role"] == "other_attachment"
    assert springer.parse_jats("10.1007/other", JATS, springer.API)["status"] == "identity_mismatch"
    assert springer.parse_jats(SPRINGER_DOI, b"<response><records/></response>", springer.API)["status"] == "not_indexed"


def test_springer_route_avoids_robots_disallowed_site(tmp_path):
    transport = Mock(api_keys={"springer": "test-secret"})
    transport.read.side_effect = lambda url, **kw: (JATS, {"final_url": url})
    result = collect(SPRINGER_DOI, mode="discover", root=tmp_path, transport=transport)
    assert result["discovery_status"] == "complete" and result["eligible"] == 1
    assert [c.args[0].split("?")[0] for c in transport.read.call_args_list] == [springer.API]
    assert "test-secret" not in Path(result["manifest_path"]).read_text()
    transport.api_keys = {}
    assert springer.discover(SPRINGER_DOI, transport)["status"] == "unavailable"


def test_springer_key_is_a_request_parameter_only(tmp_path, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.validate_url", lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path, api_keys={"springer": "test-secret"})
    monkeypatch.setattr(transport, "_check_robots", lambda _: None)
    transport.http.get = Mock(side_effect=[mock_response(status=302, headers={"Location": "https://cdn.example/a.xml"}),
                                           mock_response(b"<response/>")])
    _, meta = transport.read(springer.API + "?q=doi:" + SPRINGER_DOI)
    calls = transport.http.get.call_args_list
    assert calls[0].kwargs["params"] == {"api_key": "test-secret"} and calls[1].kwargs["params"] is None
    assert "test-secret" not in meta["final_url"]
    transport.close()


def test_verified_elsevier_record_without_supplements_is_none_found(tmp_path):
    body = (b'<attachment-metadata-response><coredata><prism:doi xmlns:prism="p">10.1016/j.est.2026.124255</prism:doi>'
            b'</coredata><attachment><ref>gr1</ref><filename>gr1.jpg</filename><type>IMAGE-HIGH-RES</type></attachment>'
            b'</attachment-metadata-response>')
    transport = Mock(api_keys={"elsevier": "secret"})
    transport.read.side_effect = lambda url, **kw: (body, {"final_url": url})
    result = collect("10.1016/j.est.2026.124255", mode="discover", root=tmp_path, transport=transport,
                     cached_xml_dir=tmp_path / "xml")
    # Previously "failed": the linkinghub redirect page cannot verify identity.
    assert result["discovery_status"] == "none_found" and result["diagnostics"] == []
    assert transport.read.call_count == 1


# ── PMC Open Data mirror (NLM's AWS bucket) ─────────────────────────────────

def opendata_metadata(doi=NATURE_DOI, folder=f"{NATURE_PMCID}.2"):
    return {"pmcid": NATURE_PMCID, "doi": doi, "is_pmc_openaccess": True, "license_code": "CC BY",
            "media_urls": [f"s3://pmc-oa-opendata/{folder}/41467_2026_70570_MOESM1_ESM.pdf?md5=0",
                           f"s3://pmc-oa-opendata/{folder}/41467_2026_70570_Fig1_HTML.jpg?md5=1"]}


class MirroredNature(RobotsWalledNature):
    """Files refused by the publisher's host; the same names sit in the PMC Open Data bucket."""

    def __init__(self, metadata=None, **kwargs):
        super().__init__(**kwargs)
        self.metadata = metadata or opendata_metadata()

    def read_json(self, url, payload=None):
        if url.startswith(pmc_opendata.IDCONV):
            self.reads.append(url)
            return {"records": [{"doi": NATURE_DOI, "pmcid": NATURE_PMCID}]}, {"final_url": url}
        if url.startswith(pmc_opendata.BUCKET) and url.endswith(".json"):
            self.reads.append(url)
            return self.metadata, {"final_url": url}
        return super().read_json(url, payload)

    def read(self, url, **kwargs):
        if url.startswith(pmc_opendata.BUCKET + "/?"):
            self.reads.append(url)
            keys = [f"{NATURE_PMCID}.1/{NATURE_PMCID}.1.json", f"{NATURE_PMCID}.2/{NATURE_PMCID}.2.json"]
            return "".join(f"<Contents><Key>{k}</Key></Contents>" for k in keys).encode(), {"final_url": url}
        return super().read(url, **kwargs)

    def download(self, url, directory, asset_id, limit, attempts, **kwargs):
        if url.startswith(pmc_opendata.BUCKET):
            self.downloads.append(url)
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{asset_id}__file.pdf"
            path.write_bytes(b"%PDF-1.4 mirrored " + asset_id.encode())
            return {"path": "assets/" + path.name, "sha256": checksum(path), "bytes": path.stat().st_size,
                    "format": "pdf", "validation": "passed"}
        return super().download(url, directory, asset_id, limit, attempts, **kwargs)


def test_blocked_publisher_file_downloads_from_pmc_open_data(tmp_path, pmc):
    transport = MirroredNature()
    result = collect(NATURE_DOI, root=tmp_path, transport=transport)
    assets = publisher_assets(result)
    si = assets["41467_2026_70570_MOESM1_ESM.pdf"]
    mirror = f"{pmc_opendata.BUCKET}/{NATURE_PMCID}.2/41467_2026_70570_MOESM1_ESM.pdf"
    # Same asset, same identity: the latest article version's copy is tried first.
    assert si["status"] == "downloaded" and si["mirror"] == "pmc_opendata"
    assert si["download_urls"][0] == mirror and si["license"] == "CC BY"
    assert si["attempts"][-1]["url"] == mirror and "last_error" not in si
    # The bucket lacks the source data, so the Europe PMC ZIP is still tried for
    # it; its copy of the SI PDF is not kept twice, so it is not mined twice.
    member = next(a for a in manifest_at(result)["assets"]
                  if a["publisher_id"] == f"europepmc:{NATURE_PMCID}:41467_2026_70570_MOESM1_ESM.pdf")
    assert member["status"] == "superseded" and member["superseded_by"] == si["id"] and not member["eligible"]
    assert assets["41467_2026_70570_MOESM2_ESM.xlsx"]["status"] == "blocked"


def test_europepmc_zip_is_skipped_when_the_mirror_holds_every_file(tmp_path, pmc):
    metadata = opendata_metadata()
    metadata["media_urls"].append(f"s3://pmc-oa-opendata/{NATURE_PMCID}.2/41467_2026_70570_MOESM2_ESM.xlsx")
    transport = MirroredNature(metadata=metadata)
    result = collect(NATURE_DOI, root=tmp_path, transport=transport)
    assert not any(url.startswith(europepmc.API) for url in transport.downloads + transport.reads)
    assert result["counts"]["blocked"] == 0


def test_pmc_open_data_requires_the_parent_doi(tmp_path, pmc):
    transport = MirroredNature(metadata=opendata_metadata(doi="10.1038/s41467-026-99999-9"))
    result = collect(NATURE_DOI, root=tmp_path, transport=transport)
    assert not any(url.startswith(pmc_opendata.BUCKET) for url in transport.downloads)
    assert manifest_at(result)["pmc_mirror"]["status"] == "unavailable"


def test_pmc_open_data_is_not_queried_again_before_it_is_due(tmp_path, pmc):
    transport = MirroredNature(metadata=opendata_metadata(doi="10.1038/s41467-026-99999-9"))
    collect(NATURE_DOI, root=tmp_path, transport=transport)
    lookups = sum(url.startswith(pmc_opendata.IDCONV) for url in transport.reads)
    collect(NATURE_DOI, root=tmp_path, transport=transport)
    assert sum(url.startswith(pmc_opendata.IDCONV) for url in transport.reads) == lookups


def test_pmc_open_data_media_names_come_from_the_article_folder():
    files = pmc_opendata.media_files(
        {"media_urls": ["s3://pmc-oa-opendata/PMC1.2/a%20b.pdf?md5=x", "s3://pmc-oa-opendata/PMC9.1/c.pdf"]}, "PMC1.2")
    assert files == {"a b.pdf": f"{pmc_opendata.BUCKET}/PMC1.2/a%20b.pdf"}
    assert pmc_opendata.latest_version(["PMC1.1/x", "PMC1.10/y", "PMC12.3/z"], "PMC1") == "PMC1.10"
