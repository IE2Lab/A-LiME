"""Offline checks for the growth report and snapshot accounting."""

import csv
import json

import pytest

import corpus_growth as growth
import corpus_stats as cs


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(cs, "DB_PATH", tmp_path / "alime.db")
    row = {"battery_chemistry": ["lithium-ion", "lithium-ion"]}
    si = {"provider": "supplementary", "doi": "10.1039/demo", "source_document": {"asset_id": "a"},
          "graph_digitization": {"Figure1": {"original_label": "Figure S3", "schema_version": 8,
                                              "series": [row]}},
          "table_extraction": [{"rows": [row, row]}],
          "text_measurements": {"rows": [dict(row, is_this_work=False)]}}
    si_dir = tmp_path / "data/supplementary/paper"
    write(si_dir / "extraction/run/extracted_data.json", si)
    write(si_dir / "manifest.json", {"doi": si["doi"], "assets": [{"id": "a", "extraction": {
        "output_path": "extraction/run/extracted_data.json", "at": "2026-12-02T01:00:00+00:00"}}]})
    write(tmp_path / "benchmark_LMB_image/not-counted/extracted_data.json",
          {"doi": "10.1038/bench", "text_measurements": {"rows": [row]}})
    write(tmp_path / "local_LMB_image/benchmark-copy/extracted_data.json",
          {"provider": "benchmark", "doi": si["doi"], "text_measurements": {"rows": [row] * 10}})
    write(tmp_path / "local_LMB_image/empty/extracted_data.json", {"doi": "10.1021/empty"})
    return write(tmp_path / "openalex_LMB_image/demo/extracted_data.json", {
        "doi": "10.1039_demo", "provider": "openalex", "extracted_at": "2026-12-02T01:00:00+05:30",
        "graph_digitization": {"Figure1": {"schema_version": 8, "series": [row, row]}},
        "table_extraction": [{"rows": [row]}], "text_measurements": {"rows": [row]},
        "supplementary_extraction": [si]})


def get_row(frame, dim="total", label="All", scope="all", view="all"):
    return next(r[4:] for r in frame["rows"] if r[:4] == [scope, view, dim, label])


def test_document_dates_dedup_and_publisher(corpus):
    out = growth.refresh().parent
    html = (out / "index.html").read_text()
    assert '<img class="logo" src="data:image/png;base64,' in html
    assert '__LOGO__' not in html
    snapshot = growth.cs.PROJECT_ROOT / "docs/_static/corpus-growth/index.html"
    assert snapshot.read_text() == html
    custom = growth.refresh(out.parent / "custom")
    assert custom.is_file() and snapshot.read_text() == html
    for chart in ("barFormats", "trendFormats"):
        assert f"ChartExport.bind($('{chart}')" in html
    assert "__EXPORT_SCRIPT__" not in html and "__FONT__" not in html
    first, second, baseline = json.loads((out / "history.json").read_text())["frames"]
    assert (first["at"], second["at"]) == ("2026-12-01", "2026-12-02")
    assert get_row(first) == [1, 3, 4]
    assert get_row(second) == [0, 3, 4]
    assert get_row(second, scope="supplementary") == [1, 3, 4]
    assert get_row(second, "publisher", "RSC", view="table") == [0, 1, 2]
    assert get_row(first, "battery_chemistry", "lithium-ion") == [1, 3, 4]
    assert baseline["type"] == "baseline" and baseline["rows"] == []
    with (out / "publishers.csv").open() as fh:
        rows = list(csv.reader(fh))
    assert rows[1] == ["RSC", "all", "1", "2", "3", "2", "3", "2", "2", "8"]
    assert len(rows) == 4
    assert (out / "papers.csv").read_text().count("10.") == 2


def test_revisions_are_net_changes_and_retries_are_idempotent(corpus):
    path = growth.refresh().parent / "history.json"
    original = path.read_bytes()
    growth.refresh()
    assert original == path.read_bytes()
    data = json.loads(corpus.read_text())
    data["graph_digitization"]["Figure1"]["series"].pop()
    data["text_measurements"]["rows"][0]["battery_chemistry"] = ["zinc-metal"]
    data["extracted_at"] = "2026-12-07"
    write(corpus, data)
    growth.refresh(run_id=12)
    growth.refresh(run_id=12)
    growth.refresh(run_id=13)
    frames = json.loads(path.read_text())["frames"]
    assert len(frames) == 5
    assert get_row(frames[-2]) == [0, 0, -1]
    assert get_row(frames[-2], "battery_chemistry", "zinc-metal") == [1, 1, 1]
    assert get_row(frames[-2], "battery_chemistry", "lithium-ion") == [0, -1, -2]
    assert frames[-1]["run"] == 13 and frames[-1]["rows"] == []
    before = path.read_bytes()
    corpus.write_text("{")
    with pytest.raises(ValueError, match="unreadable"):
        growth.refresh()
    assert path.read_bytes() == before


@pytest.mark.parametrize("prefix,expected", [("10.1039", "RSC"), ("10.1021", "ACS"),
                         ("10.1038", "Springer Nature"), ("10.1007", "Springer Nature"),
                         ("10.1088", "IOP"), ("10.1002", "Wiley"), ("10.9999", "Unknown")])
def test_publisher_fallback(prefix, expected):
    assert growth.publisher(prefix + "/x", [{"provider": "openalex"}], {})[0] == expected


def test_metadata_overrides_prefix_and_survives_search_refresh(corpus):
    search = cs.PROJECT_ROOT / "libs/search-paper/processed/all_papers_checked.csv"
    search.parent.mkdir(parents=True)
    search.write_text("doi,publisher\n10.1039/demo,American Chemical Society\n")
    path = growth.refresh()
    search.write_text("doi,publisher\n")
    growth.refresh()
    assert "10.1039/demo,ACS,search,8" in (path.parent / "papers.csv").read_text()
    data = json.loads(corpus.read_text())
    data["publisher"] = "</script><script>alert(1)</script>"
    data.pop("extracted_at")
    write(corpus, data)
    html = growth.refresh(path.parent / "new")
    assert data["publisher"] not in html.read_text()
    assert json.loads((html.parent / "history.json").read_text())["frames"][0]["at"] == ""


def test_new_materials_backfill_old_dates_without_changing_observed_history(corpus):
    paper = json.loads(corpus.read_text())
    paper["graph_digitization"]["Figure1"]["shared"] = {"cell_design": {"cell_format": "CR2032"}}
    paper["graph_digitization"]["Figure1"]["series"][0]["cell_components"] = {
        "separator": "Celgard", "current_collector": "Cu foil"}
    paper["supplementary_extraction"][0]["table_extraction"][0]["rows"][0]["cell_components"] = {
        "cathode": {"binder": "PVDF"}}
    write(corpus, paper)
    path = growth.refresh().parent / "history.json"
    history = json.loads(path.read_text())
    history.pop("dimensions")
    for frame in history["frames"]:
        frame["rows"] = [row for row in frame["rows"] if row[2] in growth.ORIGINAL_DIMENSIONS or row[2] == "total"]
    write(path, history)

    growth.refresh()
    updated = json.loads(path.read_text())
    first, second, baseline = updated["frames"]
    assert get_row(first, "cell_format", "coin") == [1, 1, 2]
    assert get_row(first, "separator", "Celgard") == [1, 1, 1]
    assert get_row(first, "current_collector", "Cu") == [1, 1, 1]
    assert get_row(second, "binder", "PVDF", "supplementary", "table") == [1, 1, 1]
    assert baseline == history["frames"][-1]
    growth.refresh()
    assert json.loads(path.read_text()) == updated
