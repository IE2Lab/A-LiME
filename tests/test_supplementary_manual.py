"""Hand-downloaded SI: import, inbox pickup by collect, to-do folders, and flow re-extraction."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from libs.monitor import Store
from libs.supplementary import collect, service
from libs.supplementary.__main__ import main as cli
from libs.supplementary.manual import import_files, pending_reextraction, write_todo
from libs.supplementary.models import AcquisitionError

DOI = "10.1002/adma.74635"


@pytest.fixture
def pdf(tmp_path):
    import pymupdf
    path = tmp_path / "downloads" / "adma74635-sup-0001-SuppMat.pdf"
    path.parent.mkdir()
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 30), "Supporting Information")
        doc.save(path)
    return path


class Blocked:
    """Every automatic route refuses, as subscription Wiley does."""
    api_keys = {}

    def __init__(self):
        self.downloads = []

    def read_json(self, url, payload=None):
        return [], {"final_url": url}

    def read(self, url, **kwargs):
        raise AcquisitionError("blocked", "HTTP 403")

    def download(self, *args, **kwargs):
        self.downloads.append(args)
        raise AssertionError("Imported files have no URL to download")


def manifest_at(result):
    return json.loads(Path(result["manifest_path"]).read_text())


def inbox(root, doi, *files):
    folder = Path(root) / "inbox" / "anything"
    folder.mkdir(parents=True)
    (folder / "DOI.txt").write_text(doi + "\n")
    for file in files:
        (folder / file.name).write_bytes(file.read_bytes())
    return folder


def test_import_validates_and_is_idempotent(tmp_path, pdf):
    root = tmp_path / "si"
    html = tmp_path / "downloads" / "SuppMat.pdf"
    html.write_text("<html><title>Just a moment...</title></html>")
    result = import_files(DOI.upper(), [pdf, html, tmp_path / "missing.pdf"], root=root)
    assert result["doi"] == DOI
    assert [r["status"] for r in result["files"]] == ["imported", "invalid_content", "not_found"]
    asset, = manifest_at(result)["assets"]
    assert asset["manual"] and asset["eligible"] and asset["role"] == "supplementary_information"
    assert asset["parent_doi"] == DOI and asset["format"] == "pdf"
    assert (Path(result["manifest_path"]).parent / asset["path"]).read_bytes() == pdf.read_bytes()
    again = import_files(DOI, [pdf], root=root)
    assert again["files"][0]["status"] == "already_present" and len(manifest_at(again)["assets"]) == 1


def test_collect_picks_up_inbox_and_counts_as_covered(tmp_path, pdf, monkeypatch):
    root = tmp_path / "si"
    inbox(root, DOI, pdf)
    report = Mock()
    monkeypatch.setattr("libs.monitor.report_issue", report)
    transport = Blocked()
    result = service.collect_optional(DOI, "download", {"root": root, "transport": transport})
    assert result["discovery_status"] == "blocked" and result["manual"] == 1
    assert result["counts"]["downloaded"] == 1 and transport.downloads == []
    report.assert_not_called()
    # Every entry point reruns collect; the inbox file is not added twice.
    again = collect(DOI, root=root, transport=Blocked())
    assert again["total"] == 1


def test_missing_imported_file_is_reported_not_downloaded(tmp_path, pdf):
    result = import_files(DOI, [pdf], root=tmp_path)
    directory = Path(result["manifest_path"]).parent
    (directory / manifest_at(result)["assets"][0]["path"]).unlink()
    transport = Blocked()
    after = collect(DOI, root=tmp_path, transport=transport)
    assert after["counts"]["not_found"] == 1 and after["manual"] == 0 and transport.downloads == []


def test_todo_folders_for_unreached_papers_only(tmp_path, pdf):
    root = tmp_path / "si"
    collect(DOI, mode="discover", root=root, transport=Blocked())
    collect("10.1002/adma.74935", mode="discover", root=root, transport=Blocked())
    import_files("10.1002/adma.74935", [pdf], root=root)
    created = write_todo(root)
    assert [doi for doi, _ in created] == [DOI]
    folder = created[0][1]
    assert (folder / "DOI.txt").read_text().strip() == DOI
    assert f"https://doi.org/{DOI}" in (folder / "README.txt").read_text()
    assert "html: HTTP 403" in (folder / "README.txt").read_text()
    assert write_todo(root) == []
    # Saving into the folder is all the user does; the next run imports it.
    (folder / pdf.name).write_bytes(pdf.read_bytes())
    (folder / "partial.pdf.crdownload").write_bytes(b"%PDF-")
    assert collect(DOI, root=root, transport=Blocked())["manual"] == 1


def test_pending_reextraction_once_per_import(tmp_path, pdf):
    root = tmp_path / "si"
    collect({"doi": DOI, "title": "Anode-free", "oa_urls": "https://example.org/a.pdf",
             "article_locations": [{"landing_page_url": "https://doi.org/" + DOI}]},
            mode="discover", root=root, transport=Blocked())
    assert pending_reextraction(root) == []
    import_files(DOI, [pdf], root=root)
    store = Store()
    store.record_attempt(DOI, "extracted")
    stamp = store.get_paper(DOI).last_attempt_at
    last = {"before": "2026-01-01T00:00:00+00:00", "after": "2099-01-01T00:00:00+00:00"}
    paper, = pending_reextraction(root, lambda doi: last["before"])
    assert paper["oa_urls"] == "https://example.org/a.pdf" and paper["title"] == "Anode-free"
    assert pending_reextraction(root, lambda doi: last["after"]) == []
    assert stamp  # The real store supplies the timestamp the flow compares.


def test_old_manifest_routes_from_stored_locations(tmp_path, pdf):
    result = import_files(DOI, [pdf], root=tmp_path)
    path = Path(result["manifest_path"])
    manifest = json.loads(path.read_text())
    manifest["article_locations"] = [{"landing_page_url": "https://doi.org/x", "pdf_url": "https://example.org/x.pdf"}]
    path.write_text(json.dumps(manifest))
    assert pending_reextraction(tmp_path)[0]["oa_urls"] == ["https://example.org/x.pdf"]


def test_flow_requeues_done_papers_with_new_si(tmp_path, pdf, monkeypatch):
    from flows import alime_flow as flow
    monkeypatch.setattr(flow, "get_run_logger", Mock(return_value=Mock()))
    root = tmp_path / "si"
    collect({"doi": DOI, "oa_urls": "https://example.org/a.pdf"}, mode="discover", root=root, transport=Blocked())
    Store().record_attempt(DOI, "extracted")
    assert flow.supplementary_inbox_task.fn({"root": str(root)}) == []
    inbox(root, DOI, pdf)
    papers = flow.supplementary_inbox_task.fn({"root": str(root)})
    assert [p["doi"] for p in papers] == [DOI]
    monkeypatch.setattr("libs.monitor.store._now", lambda: "2099-01-01T00:00:00+00:00")
    Store().record_attempt(DOI, "extracted")
    assert flow.supplementary_inbox_task.fn({"root": str(root)}) == []


def test_flow_skips_requeue_that_cannot_be_recorded(tmp_path, pdf, monkeypatch):
    from flows import alime_flow as flow
    monkeypatch.setattr(flow, "get_run_logger", Mock(return_value=Mock()))
    monkeypatch.setattr(flow, "plan_route", Mock(return_value={"action": "skip", "record": False, "reason": "no key"}))
    import_files(DOI, [pdf], root=tmp_path)
    assert flow.supplementary_inbox_task.fn({"root": str(tmp_path)}) == []


def test_cli_import_and_todo(tmp_path, pdf, capsys):
    root = str(tmp_path / "si")
    assert cli(["import", "--root", root, "--doi", DOI, str(pdf)]) == 0
    assert "imported" in capsys.readouterr().out
    assert cli(["import", "--root", root, "--inbox"]) == 0
    assert cli(["todo", "--root", root]) == 0
    with pytest.raises(SystemExit):
        cli(["import", "--root", root, "--inbox", "--doi", DOI, str(pdf)])
