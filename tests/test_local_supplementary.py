"""Local manuscripts use the same SI lifecycle as downloaded manuscripts."""

import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

import download_and_extract as pipeline
from libs.supplementary import service
from libs.supplementary.manifest import save

DOI = "10.1002/adma.74635"


@pytest.fixture
def pdf(tmp_path):
    import pymupdf
    path = tmp_path / "supporting.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 30), "Supporting Information")
        doc.save(path)
    return path


def parse(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["download_and_extract.py", *map(str, args)])
    return pipeline.parse_args()


def test_cli_defaults_and_local_si(monkeypatch, pdf):
    assert parse(monkeypatch, "--pdf", pdf).supplementary == "off"
    assert parse(monkeypatch, "--pdf", pdf, "--doi", DOI).supplementary == "extract"
    assert parse(monkeypatch, "--doi", DOI).supplementary == "extract"
    args = parse(monkeypatch, "--pdf", pdf, "--doi", DOI, "--si", pdf, "--si", pdf)
    assert args.si == [str(pdf), str(pdf)] and args.supplementary == "extract"
    assert parse(monkeypatch, "--doi", DOI, "--si", pdf).si == [str(pdf)]
    assert parse(monkeypatch, "--pdf", pdf, "--doi", DOI, "--supplementary", "off").supplementary == "off"


@pytest.mark.parametrize("args", [
    ["--pdf", "PDF", "--si", "PDF"],
    ["--pdf", "PDF", "--supplementary", "extract"],
    ["--doi", DOI, "--si", "PDF", "--supplementary", "off"],
    ["--doi", DOI, "--si", "PDF", "--supplementary", "discover"],
    ["--doi", DOI, "--si", "missing-si.pdf"],
    ["--pdf", "PDF", "PDF", "--doi", DOI, "--si", "PDF"],
])
def test_cli_rejects_ambiguous_or_ignored_si(monkeypatch, pdf, args):
    with pytest.raises(SystemExit):
        parse(monkeypatch, *(str(pdf) if arg == "PDF" else arg for arg in args))


def test_explicit_files_import_without_network_and_reuse(monkeypatch, pdf, tmp_path):
    transport = Mock(side_effect=AssertionError("Local SI must not make online requests"))
    monkeypatch.setattr(service, "Transport", transport)
    options = {"root": tmp_path / "si", "local_files": [pdf]}
    result = service.collect(DOI, **options)
    assert result["manual"] == 1 and result["counts"]["downloaded"] == 1
    assert result["local_import"][0]["status"] == "imported"
    manifest = json.loads(Path(result["manifest_path"]).read_text())
    asset, = manifest["assets"]
    assert (Path(result["manifest_path"]).parent / asset["path"]).read_bytes() == pdf.read_bytes()
    assert service.collect(DOI, **options)["local_import"][0]["status"] == "already_present"
    transport.assert_not_called()


def test_invalid_local_si_is_reported(monkeypatch, pdf, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_text("<html>Access denied</html>")
    report = Mock()
    monkeypatch.setattr("libs.monitor.report_issue", report)
    result = service.collect_optional(DOI, "download", {"root": tmp_path / "si", "local_files": [pdf, bad]})
    assert [item["status"] for item in result["local_import"]] == ["imported", "invalid_content"]
    assert result["counts"]["downloaded"] == 1
    report.assert_called_once()


@pytest.mark.parametrize("no_main_figures", [False, True])
def test_local_si_context_extraction_merge_and_graph(monkeypatch, pdf, tmp_path, no_main_figures):
    events = []
    monkeypatch.setattr(pipeline, "LOCAL_IMAGE_DIR", tmp_path / "main")
    monkeypatch.setattr(pipeline, "_prepare_pdf_for_extraction", Mock())
    monkeypatch.setattr(service, "Transport", Mock(side_effect=AssertionError("No network")))
    context = {"status": "complete", "facts": [], "documents": [], "fingerprint": "test"}

    def build_context(doi, summary, **kwargs):
        assert summary["manual"] == 1
        events.append("si_context")
        return context

    monkeypatch.setattr("libs.supplementary.context.build_context", build_context)

    def extract(doi, provider, content, directory, **kwargs):
        events.append(provider)
        assert kwargs["supplementary_context"] == context
        assert kwargs["build_kg"] is False
        if provider == "local" and no_main_figures:
            return {"doi": doi, "provider": provider, "status": "no_target_figures", "output_path": None}
        path = directory / "extracted_data.json"
        save(path, {"doi": doi, "provider": provider, "graph_digitization": {"Figure1": {"points": [[1, 2]]}}})
        return {"doi": doi, "provider": provider, "status": "extracted", "output_path": str(path)}

    monkeypatch.setattr(pipeline, "_run_extraction_pipeline", extract)
    graph = Mock(side_effect=lambda *args: (events.append("graph") or ("graph.ttl", 1)))
    monkeypatch.setattr(pipeline, "_write_knowledge_graph", graph)
    result, = pipeline.run_local_pdf_extraction(
        [pdf], doi=DOI, supplementary="extract",
        supplementary_options={"root": tmp_path / "si", "local_files": [pdf]})
    assert result["status"] == "extracted" and result["provider"] == "local"
    assert events == ["si_context", "local", "supplementary", "graph"]
    saved = json.loads(Path(result["output_path"]).read_text())
    document, = saved["supplementary_extraction"]
    assert document["source_document"]["parent_doi"] == DOI
    assert graph.call_args.args[0]["supplementary_extraction"] == [document]
    assert Path(result["output_path"]).parent == tmp_path / "main" / DOI.replace("/", "_")


@pytest.mark.parametrize("mode", ["off", "discover", "download"])
def test_local_pdf_si_modes(monkeypatch, pdf, tmp_path, mode):
    collector = Mock(return_value={"discovery_status": "none_found"})
    monkeypatch.setattr(service, "collect", collector)
    monkeypatch.setattr(pipeline, "LOCAL_IMAGE_DIR", tmp_path / "main")
    monkeypatch.setattr(pipeline, "_prepare_pdf_for_extraction", Mock())
    main = Mock(return_value={"status": "extracted"})
    monkeypatch.setattr(pipeline, "_run_extraction_pipeline", main)
    miner = Mock(side_effect=AssertionError("Only extract mode should mine SI"))
    monkeypatch.setattr("libs.supplementary.extraction.extract_documents", miner)
    pipeline.run_local_pdf_extraction([pdf], doi=DOI, supplementary=mode, api_keys={"elsevier": "test"})
    if mode == "off":
        collector.assert_not_called()
    else:
        collector.assert_called_once_with({"doi": DOI}, mode=mode, api_keys={"elsevier": "test"})
    assert main.call_args.kwargs["build_kg"] is True
    miner.assert_not_called()


def test_local_pdf_survives_si_download_failure(monkeypatch, pdf, tmp_path):
    monkeypatch.setattr(service, "collect", Mock(side_effect=RuntimeError("offline")))
    monkeypatch.setattr(pipeline, "LOCAL_IMAGE_DIR", tmp_path / "main")
    monkeypatch.setattr(pipeline, "_prepare_pdf_for_extraction", Mock())
    monkeypatch.setattr(pipeline, "_run_extraction_pipeline", Mock(return_value={"status": "extracted"}))
    result, = pipeline.run_local_pdf_extraction([pdf], doi=DOI, supplementary="extract")
    assert result["status"] == "extracted"
    assert result["supplementary"]["discovery_status"] == "failed"
