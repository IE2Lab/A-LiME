"""Publisher-independent and API routes: Europe PMC bundles, Springer OA JATS, Elsevier misses."""

import io
import json
from pathlib import Path
from unittest.mock import Mock
import zipfile

import pytest

from libs.supplementary import collect, Policy
from libs.supplementary.adapters import europepmc, springer, elsevier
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
