"""Publisher discovery without network access or extraction-model imports."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from libs.supplementary import collect, Policy
from libs.supplementary.adapters import parse_html
from libs.supplementary.adapters import figshare, elsevier
from libs.supplementary.download import Transport
from libs.supplementary.models import AcquisitionError

ACS_DOIS = ["10.1021/acsapm.6c02177", "10.1021/acscentsci.6c01164", "10.1021/acsenergylett.6c02291",
            "10.1021/acsnano.6c08168", "10.1021/acsomega.6c06179", "10.1021/acselectrochem.6c00171"]


def record(doi, record_id=100, file_id=200, **extra):
    return {"id": record_id, "version": 1, "resource_doi": doi, "title": "Supporting information",
            "url_public_html": f"https://acs.figshare.com/articles/journal_contribution/si/{record_id}",
            "license": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"},
            "files": [{"id": file_id, "name": "paper_si_001.pdf", "download_url": f"https://ndownloader.figshare.com/files/{file_id}"}],
            **extra}


class FigshareTransport:
    def __init__(self, doi, records=None):
        self.records = records if records is not None else [record(doi)]
        self.calls = []
        self.downloads = []
        self.api_keys = {}

    def read_json(self, url, payload=None):
        self.calls.append((url, payload))
        data = [{"id": r["id"]} for r in self.records] if payload else next(r for r in self.records if url.endswith("/" + str(r["id"])))
        return data, {"final_url": url}

    def read(self, url, **kwargs):
        self.calls.append((url, None))
        raise AcquisitionError("blocked", "HTTP 403")

    def download(self, url, directory, asset_id, limit, attempts, **kwargs):
        self.downloads.append((url, kwargs))
        raise AcquisitionError("failed", "Simulated transient transfer failure", retryable=True)


@pytest.mark.parametrize("doi", ACS_DOIS + ["10.1002/aenm.71566", "10.1111/example.1"])
def test_preferred_figshare_route_does_not_need_publisher_page(tmp_path, doi):
    transport = FigshareTransport(doi)
    result = collect(doi, mode="discover", root=tmp_path, transport=transport)
    assert result["discovery_status"] == "complete" and result["total"] == 1
    assert result["eligible"] == 1 and result["diagnostics"] == []
    assert len(transport.calls) == 2
    assert transport.calls[0][1]["resource_doi"] == doi
    assert all(url.startswith(figshare.API) for url, _ in transport.calls)
    manifest = json.loads(Path(result["manifest_path"]).read_text())
    asset = manifest["assets"][0]
    assert asset["parent_doi"] == doi and asset["publisher_id"] == "figshare:100:200"
    assert asset["license"]["name"] == "CC BY 4.0"
    assert asset["evidence"][0]["identity"] == "exact_parent_doi"


def test_figshare_mismatch_never_downloads(tmp_path):
    transport = FigshareTransport(ACS_DOIS[0], [record("10.1021/unrelated")])
    result = collect(ACS_DOIS[0], root=tmp_path, transport=transport)
    assert result["total"] == 0 and not transport.downloads
    assert any("identity_mismatch" in message for message in result["diagnostics"])


def test_empty_figshare_search_does_not_hide_blocked_page(tmp_path):
    result = collect(ACS_DOIS[0], mode="discover", root=tmp_path, transport=FigshareTransport(ACS_DOIS[0], []))
    assert result["discovery_status"] == "blocked" and result["total"] == 0


def test_api_failure_recovers_through_wiley_html(tmp_path):
    doi = "10.1002/aenm.71566"
    class Fallback(FigshareTransport):
        def read_json(self, url, payload=None):
            raise AcquisitionError("failed", "API unavailable", retryable=True)
        def read(self, url, **kwargs):
            html = '<section class="article__supporting"><h2>Supporting Information</h2><a href="/doi/suppl/10.1002/aenm.71566/supinfo/si.pdf">Download</a></section>'
            return html.encode(), {"final_url": "https://onlinelibrary.wiley.com/doi/" + doi}
    result = collect(doi, mode="discover", root=tmp_path, transport=Fallback(doi))
    assert result["discovery_status"] == "complete" and result["total"] == 1
    assert any("API unavailable" in d for d in result["diagnostics"])


def test_file_id_stable_when_download_url_changes(tmp_path):
    transport = FigshareTransport(ACS_DOIS[0])
    first = collect(ACS_DOIS[0], mode="discover", root=tmp_path, transport=transport)
    before = json.loads(Path(first["manifest_path"]).read_text())["assets"][0]
    transport.records[0]["files"][0]["download_url"] = "https://ndownloader.figshare.com/files/200?token=new"
    second = collect(ACS_DOIS[0], mode="discover", root=tmp_path, transport=transport, refresh_discovery=True)
    after = json.loads(Path(second["manifest_path"]).read_text())["assets"][0]
    assert before["id"] == after["id"] and second["total"] == 1 and len(after["urls"]) == 2


def test_figshare_pagination_and_limits():
    doi = ACS_DOIS[0]
    class Pages(FigshareTransport):
        def read_json(self, url, payload=None):
            self.calls.append((url, payload))
            if payload:
                data = [{"id": i} for i in range(1, 101)] if payload["page"] == 1 else []
            else:
                n = int(url.rsplit("/", 1)[-1])
                data = record(doi, n, n + 1000)
            return data, {"final_url": url}
    transport = Pages(doi)
    result = figshare.discover(doi, transport, Policy(max_api_records=150))
    assert result["status"] == "complete" and len(result["assets"]) == 100
    assert [p["page"] for _, p in transport.calls if p] == [1, 2]
    result = figshare.discover(doi, Pages(doi), Policy(max_api_records=2))
    assert result["status"] == "partial" and result["truncated"] and len(result["assets"]) == 2


def test_figshare_embargo_and_bad_json_structure():
    doi = ACS_DOIS[0]
    assert figshare.parse_record(doi, record(doi, is_embargoed=True), figshare.API)["status"] == "blocked"
    class Bad(FigshareTransport):
        def read_json(self, url, payload=None):
            return {"error": "unavailable"}, {"final_url": url}
    assert figshare.discover(doi, Bad(doi), Policy())["status"] == "failed"


ELSEVIER_DOI = "10.1016/j.example.2026.100001"
XML = b'''<full-text-retrieval-response xmlns:prism="http://prismstandard.org/namespaces/basic/2.0/" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
<coredata><prism:doi>10.1016/j.example.2026.100001</prism:doi></coredata>
<attachments>
<attachment><ref>gr1</ref><filename>gr1.pdf</filename><eid>article-gr1.pdf</eid><prism:url>https://cdn.example/gr1.pdf</prism:url></attachment>
<attachment><ref>mmc1</ref><filename>mmc1.pdf</filename><eid>article-mmc1.pdf</eid><prism:url>https://cdn.example/mmc1.pdf</prism:url></attachment>
</attachments><ce:e-component><ce:caption>Supplementary Information</ce:caption><ce:link locator="mmc1"/></ce:e-component>
</full-text-retrieval-response>'''


def test_elsevier_cached_xml_avoids_network_and_figures(tmp_path):
    cache = tmp_path / "xml"
    cache.mkdir()
    (cache / (ELSEVIER_DOI.replace("/", "_") + ".xml")).write_bytes(XML)
    transport = Mock(api_keys={})
    result = collect(ELSEVIER_DOI, mode="discover", root=tmp_path / "si", transport=transport, cached_xml_dir=cache)
    assert result["discovery_status"] == "complete" and result["total"] == 1
    transport.read.assert_not_called()
    asset = json.loads(Path(result["manifest_path"]).read_text())["assets"][0]
    assert "mmc1.pdf" in asset["current_url"] and "gr1" not in str(asset)


def test_elsevier_api_metadata_and_missing_key(tmp_path):
    transport = Mock(api_keys={"elsevier": "secret"})
    transport.read.side_effect = lambda url, **kw: (XML, {"final_url": url})
    result = elsevier.discover(ELSEVIER_DOI, transport, cache_dir=tmp_path)
    assert result["status"] == "complete"
    assert "?view=META" in transport.read.call_args.args[0]
    assert result["assets"][0]["url"].startswith(elsevier.API + "/eid/")
    assert "secret" not in json.dumps(result)
    transport.api_keys = {}
    assert elsevier.discover(ELSEVIER_DOI, transport, cache_dir=tmp_path)["status"] == "unavailable"


def test_elsevier_wrong_cached_doi_and_no_supplements():
    assert elsevier.parse_xml("10.1016/wrong", XML, "cached.xml")["status"] == "identity_mismatch"
    body = b'<attachment-metadata-response><attachment><ref>gr1</ref><filename>figure.pdf</filename></attachment></attachment-metadata-response>'
    assert elsevier.parse_xml(ELSEVIER_DOI, body, "cached.xml")["status"] == "identity_unverified"
    assert elsevier.parse_xml(ELSEVIER_DOI, body, elsevier.API, trusted_metadata=True)["assets"] == []


@pytest.mark.parametrize("doi,url,anchor,adapter", [
    ("10.1002/aenm.71566", "https://onlinelibrary.wiley.com/doi/10.1002/aenm.71566", '/doi/suppl/10.1002/aenm.71566/supinfo/si.pdf', "wiley"),
    ("10.1021/acsnano.6c08168", "https://pubs.acs.org/doi/10.1021/acsnano.6c08168", '/doi/suppl/10.1021/acsnano.6c08168/suppl_file/si.pdf', "acs"),
    ("10.1007/s10800-026-02582-4", "https://link.springer.com/article/10.1007/s10800-026-02582-4", 'https://static-content.springer-cdn.com/esm/art/a/MediaObjects/a_MOESM1_ESM.pdf', "springer"),
    ("10.1039/d6ta00001a", "https://pubs.rsc.org/en/content/articlelanding/2026/ta/d6ta00001a", 'https://www.rsc.org/suppdata/d6/ta/d6ta00001a/d6ta00001a1.pdf', "rsc"),
    ("10.1073/pnas.2619771123", "https://www.pnas.org/doi/10.1073/pnas.2619771123", '/doi/suppl/10.1073/pnas.2619771123/suppl_file/si.pdf', "pnas"),
])
def test_publisher_link_structures(doi, url, anchor, adapter):
    result = parse_html(doi, url, f'<a href="{anchor}">Download</a>')
    assert result["adapter"] == adapter and result["status"] == "complete"
    assert len(result["assets"]) == 1 and result["assets"][0]["role"] == "supplementary_information"
    mismatch = parse_html(doi, url, f'<meta name="citation_doi" content="10.1234/other"><a href="{anchor}">Download</a>')
    assert mismatch["status"] == "identity_mismatch"


def test_generic_section_and_references_are_not_confused():
    doi = "10.3390/molecules31173001"
    html = f'<meta name="citation_doi" content="{doi}"><div id="supplementary-material"><a href="si.pdf">File 1</a></div><div id="references"><a href="other.pdf">Supporting information</a></div>'
    result = parse_html(doi, "https://www.mdpi.com/article", html)
    assert result["adapter"] == "mdpi" and len(result["assets"]) == 1


def mock_response(body=b"{}", status=200, headers=None):
    return Mock(status_code=status, headers=headers or {}, iter_content=lambda _: iter([body]))


def test_json_post_uses_bounded_transport_and_validates_json(tmp_path, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.validate_url", lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path)
    monkeypatch.setattr(transport, "_check_robots", lambda _: None)
    transport.http.post = Mock(return_value=mock_response(b'[{"id":1}]'))
    result, _ = transport.read_json(figshare.API + "/articles/search", {"resource_doi": ACS_DOIS[0]})
    assert result == [{"id": 1}]
    assert transport.http.post.call_args.kwargs["json"] == {"resource_doi": ACS_DOIS[0]}
    transport.http.post.return_value = mock_response(b'<html>Access denied</html>')
    with pytest.raises(AcquisitionError, match="valid JSON"):
        transport.read_json(figshare.API, {})
    transport.close()


def test_elsevier_credentials_are_not_forwarded_on_redirect(tmp_path, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.validate_url", lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path, api_keys={"elsevier": "test-secret"})
    monkeypatch.setattr(transport, "_check_robots", lambda _: None)
    transport.http.get = Mock(side_effect=[mock_response(status=302, headers={"Location": "https://cdn.example/mmc.pdf"}), mock_response(b"ok")])
    transport.read(elsevier.API + "/eid/example")
    calls = transport.http.get.call_args_list
    assert calls[0].kwargs["headers"]["X-ELS-APIKey"] == "test-secret"
    assert "X-ELS-APIKey" not in calls[1].kwargs["headers"]
    assert "X-ELS-APIKey" not in transport.http.headers
    transport.close()


def test_retry_existing_blocked_manifest_uses_new_api_route(tmp_path):
    doi = ACS_DOIS[0]
    first = collect(doi, mode="discover", root=tmp_path, transport=FigshareTransport(doi, []))
    assert first["discovery_status"] == "blocked"
    second = collect(doi, mode="discover", root=tmp_path, transport=FigshareTransport(doi), refresh_discovery=True, retry_failed=True)
    assert second["discovery_status"] == "complete" and second["total"] == 1


@pytest.mark.parametrize('code,allowed', [(401, True), (403, True), (404, True), (408, False), (429, False), (503, False)])
def test_unavailable_robots_is_distinct_from_unreachable(tmp_path, monkeypatch, code, allowed):
    monkeypatch.setattr('libs.supplementary.download.validate_url', lambda _: None)
    transport = Transport(Policy(delay=0, attempts=1), tmp_path)
    transport.http.get = Mock(side_effect=[mock_response(status=code), mock_response(b'attachment')])
    if allowed:
        assert transport.read('https://cdn.example/file')[0] == b'attachment'
        assert transport.http.get.call_count == 2
    else:
        with pytest.raises(AcquisitionError, match='robots policy'):
            transport.read('https://cdn.example/file')
        assert transport.http.get.call_count == 1
    transport.close()


def test_unavailable_robots_does_not_override_attachment_denial(tmp_path, monkeypatch):
    monkeypatch.setattr('libs.supplementary.download.validate_url', lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path)
    transport.http.get = Mock(side_effect=[mock_response(status=403), mock_response(status=403)])
    with pytest.raises(AcquisitionError, match='HTTP 403'):
        transport.read('https://cdn.example/file')
    transport.close()


def test_extensionless_api_download_uses_verified_filename(tmp_path, monkeypatch):
    monkeypatch.setattr('libs.supplementary.download.validate_url', lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path)
    monkeypatch.setattr(transport, '_check_robots', lambda _: None)
    transport.http.get = Mock(return_value=mock_response(b'a,b\n1,2\n'))
    result = transport.download('https://cdn.example/1234', tmp_path / 'assets', 'id', 100, [], filename_hint='measurements.csv')
    assert result['format'] == 'csv' and result['response_filename'] == '1234'
    assert (tmp_path / result['path']).name.endswith('measurements.csv')
    transport.close()


def test_verified_elsevier_alternate_download_route(tmp_path):
    cache = tmp_path / 'xml'
    cache.mkdir()
    (cache / (ELSEVIER_DOI.replace('/', '_') + '.xml')).write_bytes(XML)
    class Alternate(FigshareTransport):
        def download(self, url, directory, asset_id, limit, attempts, **kwargs):
            self.downloads.append(url)
            if url.startswith('https://cdn.example'):
                raise AcquisitionError('blocked', 'HTTP 403')
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / 'attachment.pdf'
            target.write_bytes(b'validated by fake transport')
            from libs.supplementary.manifest import checksum
            return {'path': 'assets/attachment.pdf', 'bytes': target.stat().st_size, 'sha256': checksum(target), 'format': 'pdf'}
    transport = Alternate(ELSEVIER_DOI)
    result = collect(ELSEVIER_DOI, root=tmp_path / 'si', transport=transport, cached_xml_dir=cache)
    assert result['counts']['downloaded'] == 1 and len(transport.downloads) == 2
    asset = json.loads(Path(result['manifest_path']).read_text())['assets'][0]
    assert asset['attempts'][0]['url'].startswith(elsevier.API)
    assert asset['attempts'][0]['url_failures'][0]['status'] == 'blocked'


def test_real_cached_elsevier_attachment_metadata():
    fixture = Path(__file__).parent / 'fixtures/supplementary/elsevier_live/esci_100644.xml'
    result = elsevier.parse_xml('10.1016/j.esci.2026.100644', fixture.read_bytes(), str(fixture))
    assert result['status'] == 'complete' and len(result['assets']) == 1
    asset = result['assets'][0]
    assert asset['original_filename'] == 'mmc1.docx'
    assert asset['publisher_id'] == 'elsevier:1-s2.0-S2667141726001151-mmc1.docx'
    assert asset['format_hint'] == 'docx' and 'gr1' not in str(asset)


def test_generic_server_filename_keeps_detected_pdf_extension(tmp_path, monkeypatch):
    # Elsevier's object API names SI PDFs "f.txt"; the stored file must end in .pdf.
    import pymupdf
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 30), "Supplementary information")
        body = doc.tobytes()
    monkeypatch.setattr('libs.supplementary.download.validate_url', lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path)
    monkeypatch.setattr(transport, '_check_robots', lambda _: None)
    headers = {'Content-Disposition': 'attachment; filename="f.txt"'}
    transport.http.get = Mock(return_value=mock_response(body, headers=headers))
    result = transport.download('https://cdn.example/mmc1', tmp_path / 'assets', 'id', 10**6, [], filename_hint='mmc1.pdf')
    assert result['format'] == 'pdf' and (tmp_path / result['path']).name.endswith('__mmc1.pdf')
    transport.http.get = Mock(return_value=mock_response(body, headers=headers))
    result = transport.download('https://cdn.example/mmc1', tmp_path / 'assets', 'id2', 10**6, [])
    assert (tmp_path / result['path']).name.endswith('__f.pdf')
    transport.close()
