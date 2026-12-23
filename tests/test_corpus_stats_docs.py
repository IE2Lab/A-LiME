"""The corpus CLI refreshes the documentation with the HTML from the same run."""

import corpus_stats as cs
import pymupdf
import pytest
from PIL import Image


def test_refresh_docs_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(cs, "DB_PATH", tmp_path / "alime.db")
    paper = tmp_path / "demo_LMB_image" / "paper" / "extracted_data.json"
    paper.parent.mkdir(parents=True)
    paper.write_text('{"doi":"10.1/first"}')

    assert cs.main([]) == 0
    snapshot = tmp_path / "docs" / "_static" / "corpus-stats" / "index.html"
    assert "10.1/first" in snapshot.read_text()

    paper.write_text('{"doi":"10.1/second"}')
    archive = tmp_path / "reports" / "corpus_stats_test"
    assert cs.main([str(paper), "--out", str(archive), "--no-plots"]) == 0
    latest = snapshot.read_bytes()
    assert b"10.1/second" in latest and b"10.1/first" not in latest
    assert latest == (archive / "index.html").read_bytes()

    paper.write_text("{")
    assert cs.main([]) == 1
    assert snapshot.read_bytes() == latest


def test_scheduled_refresh_preserves_previous_snapshot_on_bad_input(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(cs, "DB_PATH", tmp_path / "alime.db")
    paper = tmp_path / "demo_LMB_image" / "paper" / "extracted_data.json"
    paper.parent.mkdir(parents=True)
    paper.write_text('{"doi":"10.1/first","text_measurements":{"rows":[{"cell_design":{"cell_format":"coin"}}]}}')
    report = cs.refresh()
    snapshot = tmp_path / "docs/_static/corpus-stats/index.html"
    previous = report.read_bytes()
    assert snapshot.read_bytes() == previous
    assert (report.parent / "cell_format.pdf").is_file()
    assert (report.parent / "cell_format.png").is_file()

    broken = paper.parent.parent / "broken" / paper.name
    broken.parent.mkdir()
    broken.write_text("{")
    with pytest.raises(ValueError, match="unreadable"):
        cs.refresh()
    assert snapshot.read_bytes() == report.read_bytes() == previous


def test_manuscript_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(cs, "DB_PATH", tmp_path / "alime.db")
    paper = tmp_path / "demo_LMB_image" / "paper" / "extracted_data.json"
    paper.parent.mkdir(parents=True)
    paper.write_text('{"doi":"10.1/x","text_measurements":{"rows":'
                     '[{"cell_components":{"binder":{"name":"PVDF"}}}]}}')
    out = tmp_path / "figures"
    assert cs.main(["--out", str(out), "--format", "pdf", "png", "--dpi", "300"]) == 0
    html = (out / "index.html").read_text()
    assert "ChartExport.bind" in html and "__FONT__" not in html and "__EXPORT_SCRIPT__" not in html
    with pymupdf.open(out / "binder.pdf") as doc:
        assert len(doc) == 1 and "PVDF" in doc[0].get_text()
        assert doc[0].get_drawings() and not doc[0].get_images()
        assert doc.extract_font(doc[0].get_fonts()[0][0])[3]
    with Image.open(out / "binder.png") as image:
        assert image.info["dpi"][0] == pytest.approx(300, abs=0.1)
    with pytest.raises(SystemExit, match="2"):
        cs.main(["--dpi", "0"])
