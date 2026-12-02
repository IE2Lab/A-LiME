"""The corpus CLI refreshes the documentation with the HTML from the same run."""

import corpus_stats as cs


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
