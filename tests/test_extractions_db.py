"""Tests for libs.monitor.extractions: extracted content mirrored into the SQLite store."""

import csv
import json
import sqlite3

import pytest

import corpus_stats as cs
from libs.monitor import extractions as ex
from libs.monitor.store import Store

DOI = "10.1/abc"


def _figure():
    return {
        "schema_version": 8, "original_label": "Figure 2", "method": "vlm", "model": "m",
        "panels": {"a": {"property_fom": ["coulombic_efficiency"], "x_quantity": "cycle_number"}},
        "series": [{
            "label": "DME", "panel": "a", "battery_chemistry": ["lithium-metal"],
            "cell_components": {"cathode": {"name": "NCM811"}, "anode": {"name": "Li"}},
            "electrolyte": {"solvents": [{"name": "DME", "amount": 1, "unit": "v:v"}],
                            "salts": [{"name": "LiFSA", "concentration": 1.0, "unit": "M"}],
                            "additives": [{"name": "LiNO3"}], "fillers": []},
            "data_points": [{"x": 1, "y": 99}, {"x": 2, "y": 99.5}],
        }],
    }


def _table():
    return {
        "schema_version": 4, "method": "table-vlm", "model": "m", "shared": {},
        "source": {"kind": "table", "label": "Supplementary Table 1", "caption": "Conductivities"},
        "rows": [
            {"label": "E1", "battery_chemistry": [], "cell_components": {},
             "electrolyte": {"solvents": [{"name": "FEC"}], "salts": [{"name": "LiPF6"}]},
             "is_this_work": True,
             "measurements": [{"property_fom": "ionic_conductivity", "value": 9.8, "unit": "mS/cm",
                               "value_as_stated": "9.8"},
                              {"property_fom": "other", "property_as_stated": "HOMO", "value": "-0.3"}]},
            {"label": "ref", "electrolyte": {"solvents": [], "salts": []}, "is_this_work": False,
             "measurements": [{"property_fom": "ionic_conductivity", "value": [1, 2], "unit": "mS/cm"}]},
        ],
    }


@pytest.fixture(autouse=True)
def _fresh_store(monkeypatch):
    """``get_store()`` caches one store per process; each test gets its own A_LIME_DB."""
    from libs.monitor import issues
    monkeypatch.setattr(issues, "_store", None)


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))
    return path


@pytest.fixture()
def corpus(tmp_path, monkeypatch):
    """A tiny project: one main article and one SI run for DOI."""
    monkeypatch.setattr(cs, "PROJECT_ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "openalex_LMB_image" / "10.1_abc" / "extracted_data.json",
           {"doi": DOI, "title": "Paper", "provider": "openalex", "graph_digitization": {"Figure2": _figure()},
            "table_extraction": [], "text_measurements": None})
    _write(tmp_path / "data" / "supplementary" / "10.1_abc--h" / "extraction" / "r" / "extracted_data.json",
           {"doi": DOI, "provider": "supplementary", "graph_digitization": {}, "table_extraction": [_table()]})
    _write(tmp_path / "openalex_LMB_image" / "10.1_other" / "extracted_data.json",
           {"doi": "10.1/other", "graph_digitization": {"Figure1": _figure()}})
    return tmp_path


def _rows(store, sql, *args):
    conn = sqlite3.connect(store.path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


class TestSyncPaper:
    def test_figures_tables_chemicals_and_measurements_are_stored(self, corpus):
        store = Store()
        counts = ex.sync_paper(DOI, store=store)
        assert counts == {"files": 2, "units": 2, "records": 3, "chemicals": 5, "measurements": 3,
                          "supplementary_files": 0, "supplementary_facts": 0, "figure_structures": 0}

        units = _rows(store, "SELECT * FROM extraction_units ORDER BY origin")
        assert [(u["origin"], u["unit_key"], u["source_kind"], u["n_records"]) for u in units] == [
            ("figure", "Figure2", "main", 1), ("table", "TableS1", "supplementary", 2)]
        assert units[1]["label"] == "Supplementary Table 1" and units[1]["caption"] == "Conductivities"
        assert "rows" not in json.loads(units[1]["meta"]) and "series" not in json.loads(units[0]["meta"])

        series = _rows(store, "SELECT * FROM extraction_records WHERE origin = 'figure'")[0]
        assert series["cathode"] == "NCM811" and series["anode"] == "Li" and series["panel"] == "a"
        assert json.loads(series["battery_chemistry"]) == ["lithium-metal"]
        assert json.loads(series["property_fom"]) == ["coulombic_efficiency"]
        assert series["x_quantity"] == "cycle_number" and series["electrolyte_class"] == "Ether"
        assert series["n_points"] == 2 and series["is_this_work"] is None
        assert json.loads(series["content"])["data_points"][1]["y"] == 99.5

        rows = _rows(store, "SELECT * FROM extraction_records WHERE origin = 'table' ORDER BY record_index")
        assert [r["is_this_work"] for r in rows] == [1, 0] and [r["n_measurements"] for r in rows] == [2, 1]

        chems = {(c["role"], c["label"]): c for c in _rows(store, "SELECT * FROM record_chemicals")}
        salt = chems[("salt", "LiFSI")]                       # LiFSA folded to LiFSI
        assert salt["name"] == "LiFSA" and salt["class"] == "FSI" and salt["cation"] == "Li"
        assert salt["amount"] == 1.0 and salt["unit"] == "M"
        assert chems[("solvent", "FEC")]["class"] == "Carbonate"
        assert chems[("solvent", "DME")]["smiles"] == "COCCOC"
        assert chems[("additive", "LiNO3")]["class"] is None

        meas = _rows(store, "SELECT * FROM record_measurements ORDER BY rowid")
        assert (meas[0]["property_fom"], meas[0]["value"], meas[0]["unit"]) == ("ionic_conductivity", 9.8, "mS/cm")
        assert meas[1]["value"] == -0.3                       # numeric string read as a number
        assert meas[2]["value"] is None                       # a range stays in the row's JSON

    def test_sync_is_idempotent_and_leaves_other_papers_alone(self, corpus):
        store = Store()
        ex.sync_paper("10.1/other", store=store)
        first = ex.sync_paper(DOI, store=store)
        assert ex.sync_paper(DOI, store=store) == first
        assert store.content_counts()["extraction_units"] == 3
        assert store.content_dois() == {DOI, "10.1/other"}

    def test_files_gone_means_content_gone(self, corpus):
        store = Store()
        ex.sync_paper(DOI, store=store)
        for path in corpus.rglob("extracted_data.json"):
            if "10.1_abc" in str(path):
                path.unlink()
        assert ex.sync_paper(DOI, store=store)["units"] == 0
        assert DOI not in store.content_dois()

    def test_extra_path_finds_a_local_pdf_named_by_stem(self, corpus):
        path = _write(corpus / "local_LMB_image" / "my paper" / "extracted_data.json",
                      {"doi": "my paper", "provider": "local", "graph_digitization": {"Figure1": _figure()}})
        store = Store()
        assert ex.sync_paper("my paper", extra_paths=[str(path)], store=store)["records"] == 1

    def test_monitoring_off_is_a_no_op(self, corpus, monkeypatch):
        monkeypatch.setenv("A_LIME_MONITOR", "off")
        from libs.monitor import issues
        monkeypatch.setattr(issues, "_store", None)
        assert ex.sync_paper(DOI) is None


class TestSyncAll:
    def test_matches_corpus_stats_and_drops_vanished_papers(self, corpus):
        store = Store()
        totals = ex.sync_all(store=store)
        stats = cs.compute_stats(cs.load_papers(cs.discover_paths(), set()), {})
        c = stats["corpus"]
        assert totals["papers"] == c["papers"] == 2
        assert totals["records"] == c["series"] + c["table_rows"] + c["text_rows"]
        assert totals["measurements"] == c["measurements"]

        (corpus / "openalex_LMB_image" / "10.1_other" / "extracted_data.json").unlink()
        assert ex.sync_all(store=store)["removed"] == 1
        assert store.content_dois() == {DOI}


class TestBackfillPapers:
    def test_adds_missing_rows_from_the_registry_and_keeps_existing_ones(self, tmp_path):
        registry = tmp_path / "paper_registry.csv"
        from libs import paper_registry
        with registry.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=paper_registry.COLUMNS)
            writer.writeheader()
            writer.writerow({"doi": "10.1/a", "status": "extracted", "title": "A", "attempts": "2",
                             "output_path": "wiley_LMB_image/10.1_a/extracted_data.json",
                             "first_recorded_at": "2026-10-01T00:00:00+00:00",
                             "last_updated_at": "2026-10-02T00:00:00+00:00"})
            writer.writerow({"doi": "10.1/b", "status": "si_only"})
            writer.writerow({"doi": "10.1/c", "status": "extracted"})
        store = Store()
        store.record_attempt("10.1/c", "failed", error="boom")

        assert ex.backfill_papers(store, registry) == ["10.1/a", "10.1/b"]
        a = store.get_paper("10.1/a")
        assert (a.status, a.provider, a.attempts, a.title) == ("extracted", "wiley", 2, "A")
        assert a.last_attempt_at == "2026-10-02T00:00:00+00:00"
        assert store.is_done("10.1/a") and not store.is_done("10.1/b")
        assert store.get_paper("10.1/c").status == "failed"          # untouched
        assert ex.backfill_papers(store, registry) == []


class TestHooks:
    def test_every_run_syncs_its_paper(self, monkeypatch):
        import download_and_extract as dae
        seen = []
        monkeypatch.setattr(ex, "sync_paper", lambda doi, extra_paths=(): seen.append((doi, list(extra_paths))))
        monkeypatch.setattr(dae, "_run_download_and_extraction",
                            lambda *a, **k: {"status": "extracted", "output_path": "x/extracted_data.json"})
        dae.run_download_and_extraction(DOI, {})
        assert seen == [(DOI, ["x/extracted_data.json"])]

        def boom(*a, **k):
            raise RuntimeError("download failed")
        monkeypatch.setattr(dae, "_run_download_and_extraction", boom)
        with pytest.raises(RuntimeError):
            dae.run_download_and_extraction(DOI, {})
        assert seen[-1] == (DOI, [])

    def test_a_sync_failure_never_fails_the_run(self, monkeypatch):
        import download_and_extract as dae
        def broken(*a, **k):
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(ex, "sync_paper", broken)
        monkeypatch.setattr(dae, "_run_download_and_extraction", lambda *a, **k: {"status": "extracted"})
        assert dae.run_download_and_extraction(DOI, {})["status"] == "extracted"
        kinds = [row["kind"] for row in Store().recent_issues()]
        assert "extraction_sync_failed" in kinds

    def test_cli_run_is_recorded_in_papers_and_runs(self, monkeypatch):
        import download_and_extract as dae
        monkeypatch.setattr(dae, "run_download_and_extraction", lambda doi, *a, **k: {
            "doi": doi, "status": "extracted", "provider": "openalex", "title": "T",
            "output_path": "openalex_LMB_image/10.1_abc/extracted_data.json"})
        dae.main(["--doi", DOI, "--supplementary", "off"])
        paper = Store().get_paper(DOI)
        assert (paper.status, paper.provider, paper.attempts) == ("extracted", "openalex", 1)
        run = _rows(Store(), "SELECT * FROM runs")[0]
        assert run["trigger"] == "download_and_extract" and run["extracted"] == 1 and run["finished_at"]

    def test_cli_failure_is_recorded_once(self, monkeypatch):
        import download_and_extract as dae
        def boom(*a, **k):
            raise RuntimeError("no PDF")
        monkeypatch.setattr(dae, "run_download_and_extraction", boom)
        with pytest.raises(RuntimeError):
            dae.main(["--doi", DOI, "--supplementary", "off"])
        paper = Store().get_paper(DOI)
        assert (paper.status, paper.attempts, paper.last_error) == ("failed", 1, "no PDF")
        assert _rows(Store(), "SELECT failed FROM runs")[0]["failed"] == 1

    def test_si_only_skip_branch_syncs(self, monkeypatch):
        import download_and_extract as dae
        import run_search_and_extract as rse
        synced = []
        monkeypatch.setattr(dae, "run_supplementary_extraction", lambda *a, **k: ({"extraction": {}}, []))
        monkeypatch.setattr(dae, "sync_database", lambda doi, outcome=None: synced.append(doi))
        decision = {"action": "skip", "provider": "elsevier", "status": "skipped_no_key", "record": True}
        rse.extract_one({"doi": DOI}, {}, decision=decision, supplementary="extract")
        assert synced == [DOI]
        rse.extract_one({"doi": DOI}, {}, decision=decision, supplementary="off")
        assert synced == [DOI]


def _structures(source_sha, smiles, page=1):
    return {"schema_version": 1, "source_sha256": source_sha, "page": page, "results": [
        {"id": "molecule-001", "label": "", "page": page, "box_pixels": [1, 2, 3, 4], "raw_smiles": smiles,
         "canonical_smiles": smiles, "formula": "C4H10O2", "confidence": 0.8, "detector_confidence": 0.9,
         "valid": True, "status": "predicted", "needs_review": True, "warnings": ["low_token_confidence"]}]}


@pytest.fixture()
def si_corpus(corpus):
    """The ``corpus`` paper plus its SI inventory, context, structures and captions."""
    main = corpus / "openalex_LMB_image" / "10.1_abc"
    doc = json.loads((main / "extracted_data.json").read_text())
    doc["supplementary_context"] = {"fingerprint": "fp-used", "facts": []}
    _write(main / "extracted_data.json", doc)
    _write(main / "captions.json", [{"label": "Figure 2", "original_label": "Figure 2", "caption": "Cycling of DME cells."}])
    _write(main / "structures" / "Figure2" / "results.json", _structures("img-main", "COCCOC"))
    si = corpus / "data" / "supplementary" / "10.1_abc--h"
    _write(si / "manifest.json", {"doi": DOI, "discovery": {"status": "complete"}, "assets": [
        {"id": "a1", "labels": ["Supplementary Information"], "role": "supplementary_information",
         "format": "pdf", "status": "downloaded", "final_url": "https://x/si.pdf",
         "path": "assets/a1__si.pdf", "bytes": 1234, "sha256": "abc",
         "extraction": {"status": "complete", "at": "t"}},
        {"id": "a2", "labels": ["Source data"], "role": "source_data", "format_hint": "xlsx",
         "status": "blocked", "last_error": "Disallowed by robots policy"},
    ]})
    fact = {"kind": "alias", "target": "DME", "field": "full_name", "value": "1,2-dimethoxyethane",
            "evidence": {"asset_id": "a1", "location": "page3", "quote": "DME (1,2-dimethoxyethane)"}}
    _write(si / "context" / "c-used" / "context.json", {"fingerprint": "fp-used", "facts": [fact]})
    _write(si / "context" / "c-old" / "context.json",
           {"fingerprint": "fp-old", "facts": [dict(fact, kind="condition", field="temperature", value={"value": 25})]})
    _write(si / "extraction" / "r" / "structures" / "Figure1" / "results.json", _structures("img-si", "CCOCCOC"))
    # The context step recognised the same molecule in the same image: kept once.
    _write(si / "context" / "c-used" / "a1" / "structures" / "Figure1" / "results.json", _structures("img-si", "CCOCCOC"))
    _write(si / "context" / "c-used" / "a1" / "structures" / "Figure3" / "results.json", _structures("img-si", "CC#N", page=2))
    return corpus


class TestSupplementary:
    def test_files_facts_structures_and_captions_are_stored(self, si_corpus):
        store = Store()
        counts = ex.sync_paper(DOI, store=store)
        assert (counts["supplementary_files"], counts["supplementary_facts"], counts["figure_structures"]) == (2, 2, 3)

        files = {f["asset_id"]: f for f in _rows(store, "SELECT * FROM supplementary_files")}
        assert files["a1"]["status"] == "downloaded" and files["a1"]["format"] == "pdf"
        assert files["a1"]["path"] == "data/supplementary/10.1_abc--h/assets/a1__si.pdf"
        assert files["a1"]["extraction_status"] == "complete" and files["a1"]["discovery_status"] == "complete"
        assert files["a2"]["format"] == "xlsx" and files["a2"]["last_error"] == "Disallowed by robots policy"

        facts = {f["kind"]: f for f in _rows(store, "SELECT * FROM supplementary_facts")}
        assert facts["alias"]["applied"] == 1 and facts["alias"]["value"] == "1,2-dimethoxyethane"
        assert facts["alias"]["quote"] == "DME (1,2-dimethoxyethane)" and facts["alias"]["location"] == "page3"
        assert facts["condition"]["applied"] == 0 and json.loads(facts["condition"]["value"]) == {"value": 25}

        structures = _rows(store, "SELECT * FROM figure_structures ORDER BY rowid")
        assert [(s["source_kind"], s["figure"], s["canonical_smiles"]) for s in structures] == [
            ("main", "Figure2", "COCCOC"), ("supplementary", "Figure1", "CCOCCOC"),
            ("supplementary_context", "Figure3", "CC#N")]
        assert structures[0]["needs_review"] == 1 and json.loads(structures[0]["warnings"]) == ["low_token_confidence"]

        (figure,) = _rows(store, "SELECT caption FROM extraction_units WHERE origin = 'figure'")
        assert figure["caption"] == "Cycling of DME cells."

    def test_an_si_manifest_alone_is_synced_and_removed_with_its_folder(self, si_corpus):
        import shutil
        lonely = si_corpus / "data" / "supplementary" / "10.1_lonely--z"
        _write(lonely / "manifest.json", {"doi": "10.1/lonely", "assets": [{"id": "b", "status": "blocked"}]})
        store = Store()
        totals = ex.sync_all(store=store)
        assert totals["supplementary_files"] == 3 and "10.1/lonely" in store.content_dois()
        shutil.rmtree(lonely)
        assert ex.sync_all(store=store)["removed"] == 1
        assert "10.1/lonely" not in store.content_dois()

    def test_benchmark_figure_caption_comes_from_article_json(self, corpus):
        paper_dir = corpus / "benchmarks" / "source_data" / "data" / "10.1_bench"
        _write(paper_dir / "article.json", {"doi": "10.1/bench", "figures": [
            {"number": "5", "caption": "Rate capability."}]})
        _write(paper_dir / "pred" / cs.BENCHMARK_RUN / "Fig5_vlm.json", _figure())
        store = Store()
        ex.sync_paper("10.1/bench", store=store)
        assert _rows(store, "SELECT caption FROM extraction_units")[0]["caption"] == "Rate capability."
