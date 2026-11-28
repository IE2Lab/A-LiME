"""data/paper_registry.csv: backfill from disk and live recording."""

import json
from unittest.mock import Mock

import pytest

import download_and_extract as download
from libs import paper_registry as registry
from libs.supplementary.manifest import paper_directory


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def _manifest(root, doi, assets, mode="download"):
    _write_json(paper_directory(root / "data" / "supplementary", doi) / "manifest.json", {
        "schema_version": 1, "doi": doi, "mode": mode, "title": None,
        "created_at": "2026-10-01T08:00:00.123456+00:00",
        "updated_at": "2026-10-01T09:00:00.654321+00:00",
        "discovery": {"status": "complete"}, "assets": assets})


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    # OpenAlex PDF with SI that was mined.
    doi = "10.1038/s41467-025-00001-1"
    safe = doi.replace("/", "_")
    _write_json(root / "openalex_LMB_image" / safe / "extracted_data.json", {
        "doi": doi, "provider": "openalex", "title": "N/A", "publication_date": "2025-01-02",
        "extracted_at": "2026-10-01T10:00:00+00:00", "sources": ["figures", "text"],
        "graph_digitization": {"Figure2": {}}, "supplementary_summary": {"extraction": {}}})
    (root / "openalex_LMB_pdf" / safe).mkdir(parents=True)
    (root / "openalex_LMB_pdf" / safe / f"{safe}.pdf").write_bytes(b"%PDF")
    _manifest(root, doi, [
        {"eligible": True, "status": "downloaded", "extraction": {"status": "extracted"}},
        {"eligible": True, "status": "downloaded", "extraction": {"status": "no_data_extracted"}},
        {"eligible": True, "status": "downloaded", "manual": True, "extraction": {"status": "failed"}},
        {"eligible": True, "status": "blocked"},
        {"eligible": False, "status": "skipped_policy"},
    ])
    # Local PDF after a failed Elsevier attempt, no SI.
    local = "10.1016/j.ensm.2026.000001"
    lsafe = local.replace("/", "_")
    (root / "elsevier_LMB_image" / lsafe).mkdir(parents=True)
    _write_json(root / "local_LMB_image" / lsafe / "extracted_data.json", {
        "doi": local, "provider": "local", "title": "Local paper", "extracted_at": "2026-11-01T00:00:00+00:00",
        "sources": ["figures"], "graph_digitization": {}})
    (root / "local_LMB_image" / lsafe / "main.pdf").write_bytes(b"%PDF")
    # SI only: no main output folder.
    _manifest(root, "10.1021/jacs.6c00001", [
        {"eligible": True, "status": "downloaded", "extraction": {"status": "extracted"}}])
    return root


def test_backfill_describes_every_paper(project, tmp_path):
    csv_path = tmp_path / "registry.csv"
    rows = {r["doi"]: r for r in registry.backfill(project, path=csv_path)}
    assert set(rows) == {"10.1038/s41467-025-00001-1", "10.1016/j.ensm.2026.000001", "10.1021/jacs.6c00001"}

    oa = rows["10.1038/s41467-025-00001-1"]
    assert oa["manuscript_source"] == "openalex_oa_pdf"
    assert oa["manuscript_file"] == ("openalex_LMB_pdf/10.1038_s41467-025-00001-1/"
                                     "10.1038_s41467-025-00001-1.pdf")
    assert oa["output_path"] == "openalex_LMB_image/10.1038_s41467-025-00001-1/extracted_data.json"
    assert (oa["status"], oa["title"], oa["sources"]) == ("extracted", "", "figures;text")
    assert (oa["si_mode"], oa["si_found"], oa["si_downloaded"], oa["si_user_supplied"],
            oa["si_unavailable"], oa["si_mined"], oa["si_with_data"], oa["si_extraction"]) == \
        ("extract", "4", "3", "1", "1", "2", "1", "partial")
    assert oa["first_recorded_at"] == "2026-10-01T08:00:00+00:00"
    assert oa["last_updated_at"] == "2026-10-01T10:00:00+00:00"
    assert (oa["entry_point"], oa["attempts"]) == ("backfill", "1")

    local = rows["10.1016/j.ensm.2026.000001"]
    assert (local["manuscript_source"], local["manuscript_file"]) == \
        ("local_pdf", "local_LMB_image/10.1016_j.ensm.2026.000001/main.pdf")
    assert local["status"] == "no_data_extracted"
    assert (local["si_mode"], local["si_extraction"]) == ("off", "")
    assert local["notes"] == "earlier attempt(s) without output: elsevier"

    si_only = rows["10.1021/jacs.6c00001"]
    assert (si_only["manuscript_source"], si_only["status"], si_only["si_extraction"]) == \
        ("none", "si_only", "complete")


def test_backfill_is_idempotent(project, tmp_path):
    csv_path = tmp_path / "registry.csv"
    registry.backfill(project, path=csv_path)
    first = csv_path.read_bytes()
    registry.backfill(project, path=csv_path)
    assert csv_path.read_bytes() == first


def test_dry_run_writes_nothing(project, tmp_path):
    csv_path = tmp_path / "registry.csv"
    assert registry.backfill(project, path=csv_path, dry_run=True)
    assert not csv_path.exists()


def test_backfill_reads_run_database(project, tmp_path):
    import sqlite3
    db = tmp_path / "alime.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE papers (doi TEXT, title TEXT, provider TEXT, status TEXT, attempts INT, "
                     "last_error TEXT, first_seen_at TEXT, last_attempt_at TEXT)")
        conn.execute("INSERT INTO papers VALUES ('10.1/searched', 'Searched paper', 'wiley', 'failed', 3, "
                     "'boom', '2026-09-01T00:00:00+00:00', '2026-09-02T00:00:00+00:00')")
    rows = {r["doi"]: r for r in registry.backfill(project, path=tmp_path / "r.csv", db_path=db)}
    row = rows["10.1/searched"]
    assert (row["entry_point"], row["status"], row["attempts"], row["last_error"], row["title"]) == \
        ("run_search_and_extract", "failed", "3", "boom", "Searched paper")


def test_live_runs_merge_and_clear_errors(project, tmp_path):
    csv_path = tmp_path / "registry.csv"
    doi = "10.1038/s41467-025-00001-1"
    output = project / "openalex_LMB_image" / doi.replace("/", "_") / "extracted_data.json"
    outcome = {"doi": doi, "provider": "openalex", "status": "extracted", "title": "Real title",
               "output_path": str(output)}
    row = registry.record_run(doi, outcome, entry_point="download_and_extract", si_mode="extract",
                              path=csv_path, root=project)
    assert (row["attempts"], row["status"], row["title"], row["si_with_data"]) == ("1", "extracted", "Real title", "1")

    row = registry.record_run(doi, None, entry_point="alime_flow", si_mode="off",
                              error=RuntimeError("publisher down"), path=csv_path, root=project)
    assert (row["attempts"], row["status"], row["entry_point"]) == ("2", "failed", "alime_flow")
    assert row["last_error"] == "RuntimeError: publisher down"
    assert row["output_path"].endswith("extracted_data.json")  # kept from the earlier success

    row = registry.record_run(doi, outcome, entry_point="download_and_extract", si_mode="extract",
                              path=csv_path, root=project)
    assert (row["attempts"], row["status"], row["last_error"]) == ("3", "extracted", "")

    # A download-only run does not hide the extraction status; backfill leaves live rows alone.
    row = registry.record_download(doi, "openalex", project / "downloads" / "x.pdf", path=csv_path, root=project)
    assert (row["status"], row["entry_point"], row["attempts"]) == ("extracted", "download_pdf", "4")
    registry.backfill(project, path=csv_path)
    row = registry.load(csv_path)[doi]
    assert (row["entry_point"], row["attempts"], row["title"]) == ("download_pdf", "4", "Real title")


def test_local_pdf_outside_repo_keeps_only_file_name(tmp_path):
    csv_path = tmp_path / "registry.csv"
    pdf = tmp_path / "elsewhere" / "paper.pdf"
    row = registry.record_run("10.1/local", {"provider": "local", "status": "extracted"},
                              entry_point="download_and_extract", local_pdf=pdf,
                              path=csv_path, root=tmp_path / "project")
    assert (row["manuscript_source"], row["manuscript_file"]) == ("local_pdf", "paper.pdf")


def test_pipeline_records_success_and_failure(monkeypatch):
    doi = "10.9999/registry.test"
    monkeypatch.setattr(download, "_extract_one", Mock(return_value={
        "doi": doi, "provider": "openalex", "status": "no_target_figures", "title": "T",
        "output_path": None, "kg_path": None, "kg_triples": None}))
    download.run_download_and_extraction(doi, {}, entry_point="run_search_and_extract")
    row = registry.load()[doi]
    assert (row["status"], row["entry_point"], row["si_mode"], row["attempts"]) == \
        ("no_target_figures", "run_search_and_extract", "off", "1")

    monkeypatch.setattr(download, "_extract_one", Mock(side_effect=ValueError("no PDF")))
    with pytest.raises(ValueError):
        download.run_download_and_extraction(doi, {})
    row = registry.load()[doi]
    assert (row["status"], row["last_error"], row["attempts"]) == ("failed", "ValueError: no PDF", "2")


def test_registry_problems_never_fail_extraction(monkeypatch):
    outcome = {"doi": "10.9999/x", "provider": "openalex", "status": "extracted", "title": None,
               "output_path": None, "kg_path": None, "kg_triples": None}
    monkeypatch.setattr(download, "_extract_one", Mock(return_value=outcome))
    monkeypatch.setattr(registry, "record_run", Mock(side_effect=OSError("disk full")))
    assert download.run_download_and_extraction("10.9999/x", {}) == outcome
