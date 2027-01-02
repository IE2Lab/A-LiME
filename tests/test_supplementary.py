"""Offline discovery, transfer, persistence and backfill behavior."""

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import io
import json
from pathlib import Path
import socket
import zipfile
from unittest.mock import Mock

import pytest
import requests

from libs.supplementary import Policy, collect
from libs.supplementary.adapters import parse_html
from libs.supplementary.download import Transport, validate_file, validate_url, safe_filename
from libs.supplementary.manifest import paper_directory
from libs.supplementary.models import AcquisitionError
from libs.supplementary.resolve import locations_from

DOI = "10.1038/s41467-023-40394-8"
PAGE = "https://www.nature.com/articles/s41467-023-40394-8"
HTML = (Path(__file__).parent / "fixtures/supplementary/nature.html").read_text()


@pytest.fixture
def pdf():
    import pymupdf
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 30), "Supplementary information")
        return doc.tobytes()


def container(kind="zip"):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr("data.csv", "cycle,capacity\n1,100\n")
        if kind != "zip":
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml" if kind in {"xlsx", "xlsm"} else "word/document.xml", "<document/>")
        if kind == "xlsm":
            archive.writestr("xl/vbaProject.bin", b"never execute")
    return blob.getvalue()


def response(body, content_type="text/html", status=200, **headers):
    result = Mock()
    result.status_code = status
    result.headers = {"Content-Type": content_type, **headers}
    result.iter_content = lambda _: iter([body])
    return result


@pytest.fixture
def transport(tmp_path, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.validate_url", lambda url: None)
    obj = Transport(Policy(delay=0), tmp_path)
    monkeypatch.setattr(obj, "_check_robots", lambda url: None)
    yield obj
    obj.close()


def test_nature_inventory():
    result = parse_html(DOI, PAGE, HTML)
    assert result["status"] == "complete"
    unique = {a["url"]: a for a in result["assets"]}
    assert len(unique) == 6
    assert sorted(a["role"] for a in unique.values()) == sorted([
        "supplementary_information", "supplementary_information", "editorial_material",
        "supplementary_data", "supplementary_data", "source_data"])


@pytest.mark.parametrize("slug,si,data,media", [
    ("s41467-026-72848-0", 2, 0, 4),
    ("s41467-026-76505-4", 2, 1, 0),
    ("s41467-026-74051-7", 2, 1, 0),
    ("s41467-026-74049-1", 2, 2, 0),
    ("s41467-026-77650-6", 2, 1, 0),
    ("s41467-026-76953-y", 2, 1, 0),
    ("s41467-026-72634-y", 2, 1, 0),
    ("s41467-026-72839-1", 1, 0, 0),
    ("s41467-026-77095-x", 2, 2, 0),
])
def test_reviewed_live_nature_sections(slug, si, data, media):
    html = (Path(__file__).parent / "fixtures/supplementary/nature_live" / (slug + ".html")).read_text()
    result = parse_html("10.1038/" + slug, "https://www.nature.com/articles/" + slug, html)
    actual = Counter(a["role"] for a in result["assets"])
    expected = Counter(supplementary_information=si, source_data=1, editorial_material=1)
    if data:
        expected["supplementary_data"] = data
    if media:
        expected["supplementary_media"] = media
    assert result["status"] == "complete" and actual == expected


@pytest.mark.parametrize("label,role", [
    ("Electronic Supplementary Information", "supplementary_information"),
    ("Supporting Information", "supplementary_information"),
    ("Supplemental Material", "supplementary_information"),
    ("Additional file 1", "supplementary_information"),
    ("Supplementary Methods", "supplementary_methods"),
    ("Source Data", "source_data"),
    ("Supplementary Movie 1", "supplementary_media"),
    ("Reporting Summary", "editorial_material"),
])
def test_labels_relative_urls_and_base(label, role):
    html = f'<base href="https://www.nature.com/assets/"><a href="a.pdf?token=x#page=2">{label}</a>'
    asset = parse_html(DOI, PAGE, html)["assets"][0]
    assert asset["role"] == role
    assert asset["url"] == "https://www.nature.com/assets/a.pdf?token=x"


@pytest.mark.parametrize("html,url,status", [
    ('<meta name="citation_doi" content="10.1038/other">', PAGE, "identity_mismatch"),
    ('<a href="si.pdf">Supporting Information</a>', "https://example.org/article", "identity_unverified"),
    ('<section><h2>Supplementary Information</h2></section>', PAGE, "complete"),
    ('<h1>Just accepted manuscript</h1>', PAGE, "unsupported_layout"),
    ('<a href="#s1">Supplementary Fig. S1</a>', PAGE, "unsupported_layout"),
])
def test_absence_and_identity_are_distinct(html, url, status):
    result = parse_html(DOI, url, html)
    assert result["status"] == status
    assert not result["assets"]


def test_index_and_other_paper():
    html = '<a href="/si/index.html">Supplementary Information</a><a href="/articles/other">Supplementary Information</a>'
    result = parse_html(DOI, PAGE, html)
    assert [p["url"] for p in result["pages"]] == ["https://www.nature.com/si/index.html"]


@pytest.mark.parametrize("kind", ["zip", "xlsx", "xlsm", "docx"])
def test_container_validation(tmp_path, kind):
    path = tmp_path / ("file." + kind)
    path.write_bytes(container(kind))
    assert validate_file(path, path.name, "application/octet-stream") == kind


def test_pdf_and_html_validation(tmp_path, pdf):
    path = tmp_path / "si.pdf"
    path.write_bytes(pdf)
    assert validate_file(path, path.name, "application/pdf") == "pdf"
    for body in (b"<html>Login</html>", b"%PDF-1.7 broken", container("zip")):
        path.write_bytes(body)
        with pytest.raises(AcquisitionError):
            validate_file(path, path.name, "application/pdf")


def test_atomic_download_and_resume_metadata(transport, tmp_path, pdf):
    response_obj = response(pdf, "application/pdf", **{"Content-Disposition": 'attachment; filename="../../si.pdf"'})
    transport.http.get = Mock(return_value=response_obj)
    result = transport.download("https://cdn.example/file", tmp_path / "assets", "a1", 100000, [])
    assert result["format"] == "pdf" and result["validation"] == "passed"
    assert (tmp_path / result["path"]).read_bytes() == pdf
    assert result["original_filename"] == "../../si.pdf"
    assert not list((tmp_path / "assets").glob("*.part"))
    assert response_obj.close.called


def test_download_limit_without_length_cleans_partial(transport, tmp_path):
    transport.http.get = Mock(return_value=response(b"abc" * 100))
    with pytest.raises(AcquisitionError, match="byte limit"):
        transport.download("https://cdn.example/file", tmp_path / "assets", "a1", 10, [])
    assert list((tmp_path / "assets").iterdir()) == []


def test_network_retry_and_retry_after(transport, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.time.sleep", lambda _: None)
    transport.http.get = Mock(side_effect=[response(b"", status=429, **{"Retry-After": "0"}), response(b"ok")])
    assert transport.read("https://example.org/a")[0] == b"ok"
    assert transport.http.get.call_count == 2
    transport.http.get = Mock(return_value=response(b"", status=429, **{"Retry-After": "120"}))
    with pytest.raises(AcquisitionError) as error:
        transport.read("https://example.org/a")
    assert error.value.retry_after == 120
    assert transport.http.get.call_count == 1


@pytest.mark.parametrize("code,status", [(403, "blocked"), (404, "not_found"), (410, "not_found")])
def test_terminal_http_not_retried(transport, code, status):
    transport.http.get = Mock(return_value=response(b"", status=code))
    with pytest.raises(AcquisitionError) as exc:
        transport.read("https://example.org/a")
    assert exc.value.status == status and transport.http.get.call_count == 1


def test_redirect_validated_and_closed(transport, monkeypatch):
    calls = []
    def validate(url):
        calls.append(url)
        if "127.0.0.1" in url:
            raise AcquisitionError("blocked", "Private destination")
    monkeypatch.setattr("libs.supplementary.download.validate_url", validate)
    redirect = response(b"", status=302, Location="http://127.0.0.1/secret")
    transport.http.get = Mock(return_value=redirect)
    with pytest.raises(AcquisitionError):
        transport.read("https://example.org/a")
    assert len(calls) == 2 and redirect.close.called


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "::1", "169.254.169.254"])
def test_private_dns_rejected(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", (ip, 443))])
    with pytest.raises(AcquisitionError, match="Non-public"):
        validate_url("https://example.org/a")


class FakeTransport:
    def __init__(self, pdf, html=HTML):
        self.pdf, self.html = pdf, html
        self.reads, self.downloads = [], []
        self.fail = False

    def read(self, url):
        self.reads.append(url)
        return self.html.encode(), {"final_url": PAGE, "bytes": len(self.html), "http_status": 200}

    def download(self, url, directory, asset_id, limit, attempts):
        from libs.supplementary.manifest import checksum
        self.downloads.append(url)
        if self.fail:
            raise AcquisitionError("failed", "Network unavailable", retryable=True)
        body = container("xlsx") if url.endswith(".xlsx") else container() if url.endswith(".zip") else self.pdf
        directory.mkdir(exist_ok=True)
        path = directory / f"{asset_id}.bin"
        path.write_bytes(body)
        return {"path": "assets/" + path.name, "sha256": checksum(path), "bytes": len(body), "validation": "passed"}


def manifest_at(result):
    return json.loads(Path(result["manifest_path"]).read_text())


def test_collect_inventory_idempotency_and_corruption(tmp_path, pdf):
    transport = FakeTransport(pdf)
    result = collect(DOI, root=tmp_path, transport=transport)
    assert result["total"] == 6 and result["eligible"] == 5
    assert result["counts"]["downloaded"] == 5 and result["counts"]["skipped_policy"] == 1
    second = collect(DOI, root=tmp_path, transport=transport)
    assert second == result and len(transport.downloads) == 5 and len(transport.reads) == 1
    asset = next(a for a in manifest_at(result)["assets"] if a["status"] == "downloaded")
    (Path(result["manifest_path"]).parent / asset["path"]).write_bytes(b"corrupt")
    collect(DOI, root=tmp_path, transport=transport)
    assert len(transport.downloads) == 6


def test_discover_then_download_no_refetch(tmp_path, pdf):
    transport = FakeTransport(pdf)
    result = collect(DOI, mode="discover", root=tmp_path, transport=transport)
    assert result["counts"]["discovered"] == 5 and not transport.downloads
    result = collect(DOI, root=tmp_path, transport=transport)
    assert result["counts"]["downloaded"] == 5 and len(transport.reads) == 1


def test_retry_failed_separate_from_discovery(tmp_path, pdf):
    transport = FakeTransport(pdf)
    transport.fail = True
    result = collect(DOI, root=tmp_path, transport=transport)
    assert result["counts"]["failed"] == 5
    transport.fail = False
    collect(DOI, root=tmp_path, transport=transport)
    assert len(transport.downloads) == 5  # cross-run retry cooldown
    result = collect(DOI, root=tmp_path, transport=transport, retry_failed=True)
    assert result["counts"]["downloaded"] == 5 and len(transport.reads) == 1


def test_refresh_preserves_ids_and_assets_on_failure(tmp_path, pdf):
    transport = FakeTransport(pdf)
    result = collect(DOI, root=tmp_path, transport=transport)
    ids = [a["id"] for a in manifest_at(result)["assets"]]
    transport.html = HTML.replace("media.springernature.com", "media.nature.com")
    result = collect(DOI, root=tmp_path, transport=transport, refresh_discovery=True)
    assert [a["id"] for a in manifest_at(result)["assets"]] == ids
    transport.html = '<title>Access denied</title>'
    result = collect(DOI, root=tmp_path, transport=transport, refresh_discovery=True)
    assert result["counts"]["downloaded"] == 5 and result["discovery_status"] == "blocked"


def test_concurrent_runs_share_manifest(tmp_path, pdf):
    transport = FakeTransport(pdf)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: collect(DOI, root=tmp_path, transport=transport), range(2)))
    assert results[0] == results[1] and len(transport.downloads) == 5


def test_limits_report_partial(tmp_path, pdf):
    result = collect(DOI, root=tmp_path, transport=FakeTransport(pdf), policy=Policy(max_assets=2))
    assert result["discovery_status"] == "partial" and result["total"] == 2


def test_csv_backfill_deduplicates_without_extraction(tmp_path, monkeypatch):
    from libs.supplementary import __main__ as cli
    path = tmp_path / "old.csv"
    path.write_text(f'doi,status\n{DOI},extracted\n{DOI},extracted\n')
    call = Mock(return_value={"discovery_status": "complete", "counts": {}})
    monkeypatch.setattr(cli, "collect", call)
    assert cli.main(["--csv", str(path)]) == 0
    assert call.call_count == 1 and call.call_args.args[0]["status"] == "extracted"


def test_json_location_roundtrip_and_old_rows():
    location = {"landing_page_url": PAGE, "version": "publishedVersion", "license": "cc-by"}
    assert locations_from({"article_locations": json.dumps([location])}) == [location]
    assert locations_from({"doi": DOI}) == []


def test_off_does_not_create_files(tmp_path):
    assert collect("invalid", root=tmp_path / "unused", mode="off") is None
    assert not (tmp_path / "unused").exists()
    assert safe_filename("../../unsafe%2fname.pdf") == "name.pdf"
    assert paper_directory(tmp_path, "10.1234/a:b") != paper_directory(tmp_path, "10.1234/a_b")


def test_stream_interruption_restarts_cleanly(transport, tmp_path, pdf, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.time.sleep", lambda _: None)
    broken = response(b"", "application/pdf")
    def chunks(_):
        yield pdf[:50]
        raise requests.ConnectionError("private-token-url")
    broken.iter_content = chunks
    transport.http.get = Mock(side_effect=[broken, response(pdf, "application/pdf")])
    attempts = []
    result = transport.download("https://example.org/si.pdf", tmp_path / "assets", "id", 100000, attempts)
    assert (tmp_path / result["path"]).read_bytes() == pdf
    assert broken.close.called and transport.http.get.call_count == 2
    assert len(attempts) == 1 and "private-token" not in json.dumps(attempts)
    assert not list((tmp_path / "assets").glob("*.part"))


def test_robots_disallow_prevents_article_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr("libs.supplementary.download.validate_url", lambda _: None)
    transport = Transport(Policy(delay=0), tmp_path)
    transport.http.get = Mock(return_value=response(b"User-agent: *\nDisallow: /articles/\n", "text/plain"))
    try:
        with pytest.raises(AcquisitionError, match="robots"):
            transport.read(PAGE)
        assert transport.http.get.call_count == 1
        assert transport.http.get.call_args.args[0].endswith("/robots.txt")
    finally:
        transport.close()


def test_manifest_atomic_replace_failure_keeps_previous(tmp_path, monkeypatch):
    from libs.supplementary.manifest import save
    path = tmp_path / "manifest.json"
    save(path, {"version": 1})
    def fail(*args):
        raise OSError("disk failure")
    monkeypatch.setattr("libs.supplementary.manifest.os.replace", fail)
    with pytest.raises(OSError):
        save(path, {"version": 2})
    assert json.loads(path.read_text()) == {"version": 1}
    assert not list(tmp_path.glob(".manifest-*"))


def test_archive_is_never_expanded(transport, tmp_path):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr("../../escape.txt", "data")
    transport.http.get = Mock(return_value=response(blob.getvalue(), "application/zip"))
    result = transport.download("https://example.org/data.zip", tmp_path / "assets", "id", 10000, [])
    assert result["format"] == "zip"
    assert len(list((tmp_path / "assets").iterdir())) == 1
    assert not (tmp_path.parent / "escape.txt").exists()


def test_page_limits_and_linked_index_identity(tmp_path, pdf):
    class Index(FakeTransport):
        def read(self, url):
            self.reads.append(url)
            if url.startswith("https://doi.org/"):
                return b'<a href="/si/index.html">Supplementary Information</a>', {"final_url": PAGE}
            return b'<a href="/files/data.pdf">Supporting Information</a>', {"final_url": url}
    transport = Index(pdf)
    result = collect(DOI, root=tmp_path / "normal", transport=transport)
    assert result["counts"]["downloaded"] == 1
    result = collect(DOI, root=tmp_path / "limited", transport=Index(pdf), policy=Policy(max_pages=1))
    assert result["discovery_status"] == "partial" and result["total"] == 0


def test_excluded_format_is_recorded_not_downloaded(tmp_path, pdf):
    html = '<a href="https://cdn.example/model.cif">Supplementary Data</a>'
    transport = FakeTransport(pdf, html)
    result = collect(DOI, root=tmp_path, transport=transport, policy=Policy(formats=("pdf",)))
    assert result["counts"]["skipped_policy"] == 1 and not transport.downloads


def test_failed_refresh_preserves_valid_asset_and_reports_error(tmp_path, pdf):
    transport = FakeTransport(pdf)
    collect(DOI, root=tmp_path, transport=transport)
    transport.fail = True
    result = collect(DOI, root=tmp_path, transport=transport, refresh_downloads=True)
    assert result["counts"]["downloaded"] == 5 and result["refresh_failed"] == 5


def test_duplicate_relationships_do_not_cycle_on_refresh(tmp_path, pdf):
    transport = FakeTransport(pdf)
    collect(DOI, root=tmp_path, transport=transport)
    result = collect(DOI, root=tmp_path, transport=transport, refresh_downloads=True)
    assets = {a["id"]: a for a in manifest_at(result)["assets"]}
    for asset in assets.values():
        if "duplicate_of" in asset:
            assert "duplicate_of" not in assets[asset["duplicate_of"]]
