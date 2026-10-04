"""Opt-in acquisition must not change main extraction status or retry budgets."""

from unittest.mock import Mock

import pytest

import download_and_extract as download
import run_search_and_extract as search
from libs.supplementary import service

DOI = "10.1038/s41467-023-40394-8"
SUMMARY = {"discovery_status": "complete", "counts": {"downloaded": 1}, "manifest_path": "si/manifest.json"}
OUTCOME = {"status": "extracted", "doi": DOI, "title": "Battery paper", "output_path": "main.json"}
SKIP = {"action": "skip", "provider": "unknown", "status": "skipped_no_oa_url", "record": True, "reason": "no main PDF"}


def test_disabled_never_calls_acquisition(monkeypatch):
    collect = Mock(side_effect=AssertionError("Network must not be used"))
    monkeypatch.setattr(service, "collect", collect)
    monkeypatch.setattr(download, "_extract_one", Mock(return_value=OUTCOME))
    assert download.run_download_and_extraction(DOI, {}) == OUTCOME
    collect.assert_not_called()


def test_supplement_failure_does_not_change_main_success(monkeypatch):
    monkeypatch.setattr(service, "collect", Mock(side_effect=RuntimeError("token=private")))
    monkeypatch.setattr(download, "_extract_one", Mock(return_value=OUTCOME))
    result = download.run_download_and_extraction(DOI, {}, supplementary="download")
    assert result["status"] == "extracted"
    assert result["supplementary"] == {"discovery_status": "failed", "error": "RuntimeError"}


def test_main_failure_retains_successful_supplement_summary(monkeypatch):
    collector = Mock(return_value=SUMMARY)
    monkeypatch.setattr(service, "collect", collector)
    monkeypatch.setattr(download, "_extract_one", Mock(side_effect=ValueError("Main failed")))
    with pytest.raises(ValueError) as error:
        download.run_download_and_extraction(DOI, {}, supplementary="download")
    assert error.value.supplementary == SUMMARY
    collector.assert_called_once()


def test_search_forwards_context_and_collects_once(monkeypatch):
    collector = Mock(return_value=SUMMARY)
    monkeypatch.setattr(service, "collect", collector)
    monkeypatch.setattr(download, "_extract_one", Mock(return_value=OUTCOME))
    paper = {"doi": DOI, "article_locations": '[{"landing_page_url": "https://example.org/a"}]'}
    result = search.extract_one(paper, {}, decision={"action": "extract", "provider": "openalex", "oa_url": "main.pdf"},
                                supplementary="download")
    assert result["supplementary"] == SUMMARY
    assert collector.call_count == 1
    assert collector.call_args.args[0]["article_locations"] == paper["article_locations"]


def test_skipped_main_route_still_collects(monkeypatch):
    collector = Mock(return_value=SUMMARY)
    monkeypatch.setattr(service, "collect", collector)
    extractor = Mock(side_effect=AssertionError("Do not extract"))
    monkeypatch.setattr(download, "_extract_one", extractor)
    result = search.extract_one({"doi": DOI}, {}, decision=SKIP, supplementary="discover")
    assert result["status"] == "skipped_no_oa_url" and result["supplementary"] == SUMMARY
    collector.assert_called_once()
    extractor.assert_not_called()


def test_prefect_skip_and_cli_forward_options(monkeypatch, tmp_path):
    from flows import alime_flow as flow
    monkeypatch.setattr(flow, "get_run_logger", Mock(return_value=Mock()))
    store = Mock()
    monkeypatch.setattr(flow, "Store", Mock(return_value=store))
    monkeypatch.setattr(flow, "plan_route", Mock(return_value=SKIP))
    monkeypatch.setattr(service, "collect", Mock(return_value=SUMMARY))
    result = flow.extract_paper_task.fn({"doi": DOI}, 1, supplementary="discover")
    assert result["status"] == "skipped_no_oa_url" and result["supplementary"] == SUMMARY
    assert store.record_attempt.call_args.args[1] == "skipped_no_oa_url"
    policy = tmp_path / "policy.json"
    policy.write_text('{"max_assets": 3}')
    args = flow._parse_args(["--supplementary", "download", "--supplementary-policy", str(policy)])
    options = flow._flow_options(args)
    assert options["supplementary"] == "download"
    assert options["supplementary_options"]["policy"] == {"max_assets": 3}


def test_route_loop_collects_when_main_skipped(monkeypatch):
    monkeypatch.setattr(search, "plan_route", Mock(return_value=SKIP))
    collector = Mock(return_value=SUMMARY)
    monkeypatch.setattr(service, "collect", collector)
    result = search.route_and_extract([{"doi": DOI}], {}, supplementary="discover")
    assert result == [(DOI, "unknown", "skipped_no_oa_url")]
    collector.assert_called_once()
