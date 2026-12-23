"""Tests for the option plumbing in flows/alime_flow.py.

Covers how the command line, ``.env`` and per-backend defaults combine into
one LLM configuration, and that every pipeline option reaches the flow.
"""

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from flows.alime_flow import (  # noqa: E402
    DEFAULT_MODELS,
    _flow_options,
    _parse_args,
    _serve_schedule,
    apply_llm_config,
    resolve_llm_config,
)


OLLAMA_ENV = {"A_LIME_LLM_BACKEND": "ollama", "A_LIME_LLM_MODEL": "qwen3.6:35b",
              "A_LIME_VLM_MODEL": "qwen3.6:35b"}
HOSTED_ENV = {"A_LIME_LLM_BACKEND": "openai", "A_LIME_LLM_MODEL": "gpt-4o",
              "A_LIME_VLM_MODEL": "openai/gpt-4o"}


class TestResolveLlmConfig:
    def test_defaults_without_env_or_flags_are_hosted(self):
        cfg = resolve_llm_config(env={})
        assert cfg == {"backend": "openai",
                       "text_model": DEFAULT_MODELS["hosted"]["text"],
                       "vlm_model": DEFAULT_MODELS["hosted"]["vlm"],
                       "base_url": None}

    def test_env_is_used_when_nothing_is_passed(self):
        cfg = resolve_llm_config(env=OLLAMA_ENV)
        assert cfg["backend"] == "ollama"
        assert cfg["text_model"] == "qwen3.6:35b"
        assert cfg["vlm_model"] == "qwen3.6:35b"
        assert cfg["base_url"] == DEFAULT_MODELS["ollama"]["base_url"]

    def test_explicit_models_win_over_env(self):
        cfg = resolve_llm_config(llm_model="llama3.1", vlm_model="qwen3-vl:32b",
                                 llm_base_url="http://gpu-box:11434", env=OLLAMA_ENV)
        assert cfg["backend"] == "ollama"
        assert cfg["text_model"] == "llama3.1"
        assert cfg["vlm_model"] == "qwen3-vl:32b"
        assert cfg["base_url"] == "http://gpu-box:11434"

    def test_switching_to_hosted_drops_env_ollama_tags(self):
        # The .env names Ollama tags; they are not OpenAI model ids.
        cfg = resolve_llm_config(llm_backend="openai", env=OLLAMA_ENV)
        assert cfg == {"backend": "openai",
                       "text_model": DEFAULT_MODELS["hosted"]["text"],
                       "vlm_model": DEFAULT_MODELS["hosted"]["vlm"],
                       "base_url": None}

    def test_switching_to_hosted_drops_env_ollama_url(self):
        env = dict(OLLAMA_ENV, A_LIME_LLM_BASE_URL="http://localhost:11434")
        cfg = resolve_llm_config(llm_backend="openai", env=env)
        assert cfg["base_url"] is None

    def test_switching_to_ollama_drops_env_hosted_models(self):
        cfg = resolve_llm_config(llm_backend="ollama", env=HOSTED_ENV)
        assert cfg["text_model"] == DEFAULT_MODELS["ollama"]["text"]
        assert cfg["vlm_model"] == DEFAULT_MODELS["ollama"]["vlm"]

    def test_switching_between_hosted_backends_keeps_env_models(self):
        cfg = resolve_llm_config(llm_backend="openai-compatible", env=HOSTED_ENV)
        assert cfg["text_model"] == "gpt-4o"
        assert cfg["vlm_model"] == "openai/gpt-4o"

    def test_explicit_models_survive_a_backend_switch(self):
        cfg = resolve_llm_config(llm_backend="openai", llm_model="gpt-5",
                                 vlm_model="openai/gpt-5", env=OLLAMA_ENV)
        assert cfg["text_model"] == "gpt-5"
        assert cfg["vlm_model"] == "openai/gpt-5"

    def test_ollama_prefix_is_stripped_for_ollama_backend(self):
        # configure_llm_backend adds "ollama/" itself; don't double it.
        cfg = resolve_llm_config(llm_backend="ollama", vlm_model="ollama/qwen3-vl:32b", env={})
        assert cfg["vlm_model"] == "qwen3-vl:32b"

    def test_other_provider_prefix_is_kept_for_ollama_backend(self):
        cfg = resolve_llm_config(vlm_model="anthropic/claude-sonnet-4-20250514", env=OLLAMA_ENV)
        assert cfg["vlm_model"] == "anthropic/claude-sonnet-4-20250514"

    def test_backend_is_case_insensitive(self):
        assert resolve_llm_config(llm_backend="Ollama", env={})["backend"] == "ollama"
        assert resolve_llm_config(env={"A_LIME_LLM_BACKEND": "OpenAI"})["backend"] == "openai"

    def test_unknown_backend_is_rejected(self):
        with pytest.raises(ValueError, match="Unsupported LLM backend"):
            resolve_llm_config(llm_backend="bedrock", env={})

    def test_switching_to_openrouter_drops_env_ollama_values(self):
        env = dict(OLLAMA_ENV, A_LIME_LLM_BASE_URL="http://localhost:11434")
        cfg = resolve_llm_config(llm_backend="openrouter", env=env)
        assert cfg == {"backend": "openrouter",
                       "text_model": DEFAULT_MODELS["openrouter"]["text"],
                       "vlm_model": DEFAULT_MODELS["openrouter"]["vlm"],
                       "base_url": None}

    def test_openrouter_env_models_are_used(self):
        env = {"A_LIME_LLM_BACKEND": "openrouter", "A_LIME_LLM_MODEL": "anthropic/claude-sonnet-4.5",
               "A_LIME_VLM_MODEL": "openrouter/google/gemini-2.5-flash",
               "A_LIME_LLM_BASE_URL": "http://localhost:11434"}
        cfg = resolve_llm_config(env=env)
        assert cfg["text_model"] == "anthropic/claude-sonnet-4.5"
        assert cfg["vlm_model"] == "openrouter/google/gemini-2.5-flash"
        assert cfg["base_url"] is None

    def test_openrouter_rejects_a_base_url(self):
        with pytest.raises(ValueError, match="openrouter"):
            resolve_llm_config(llm_backend="openrouter", llm_base_url="http://x", env={})


class TestApplyLlmConfig:
    """``apply_llm_config`` must leave the environment the way the text
    miners (libs/llm/client.py) expect for the chosen backend."""

    def _env(self):
        return {k: os.environ.get(k) for k in
                ("A_LIME_LLM_BACKEND", "A_LIME_LLM_MODEL", "A_LIME_LLM_BASE_URL")}

    def test_hosted_overrides_a_stale_ollama_env(self):
        with patch.dict(os.environ, OLLAMA_ENV, clear=False):
            os.environ["A_LIME_LLM_BASE_URL"] = "http://localhost:11434"
            vlm = apply_llm_config(resolve_llm_config(llm_backend="openai"))
            assert vlm == DEFAULT_MODELS["hosted"]["vlm"]
            assert self._env() == {"A_LIME_LLM_BACKEND": "openai",
                                   "A_LIME_LLM_MODEL": DEFAULT_MODELS["hosted"]["text"],
                                   "A_LIME_LLM_BASE_URL": None}

    def test_hosted_custom_endpoint_is_exported(self):
        with patch.dict(os.environ, {}, clear=False):
            for key in ("A_LIME_LLM_BACKEND", "A_LIME_LLM_MODEL", "A_LIME_LLM_BASE_URL"):
                os.environ.pop(key, None)
            apply_llm_config(resolve_llm_config(
                llm_backend="openai-compatible", llm_model="local-model",
                llm_base_url="http://localhost:8000/v1"))
            assert self._env() == {"A_LIME_LLM_BACKEND": "openai-compatible",
                                   "A_LIME_LLM_MODEL": "local-model",
                                   "A_LIME_LLM_BASE_URL": "http://localhost:8000/v1"}

    def test_ollama_exports_env_and_prefixes_vision_model(self, capsys):
        with patch.dict(os.environ, {}, clear=False):
            vlm = apply_llm_config(resolve_llm_config(
                llm_backend="ollama", llm_model="llama3.1", vlm_model="qwen3-vl:32b",
                env={}))
            assert vlm == "ollama/qwen3-vl:32b"
            assert self._env() == {"A_LIME_LLM_BACKEND": "ollama",
                                   "A_LIME_LLM_MODEL": "llama3.1",
                                   "A_LIME_LLM_BASE_URL": DEFAULT_MODELS["ollama"]["base_url"]}
            assert os.environ["OLLAMA_API_BASE"] == DEFAULT_MODELS["ollama"]["base_url"]

    def test_ollama_text_with_hosted_vision_model(self):
        with patch.dict(os.environ, {}, clear=False):
            vlm = apply_llm_config(resolve_llm_config(
                llm_backend="ollama", vlm_model="anthropic/claude-sonnet-4-20250514", env={}))
            assert vlm == "anthropic/claude-sonnet-4-20250514"
            assert os.environ["A_LIME_LLM_BACKEND"] == "ollama"


    @pytest.mark.parametrize("vision, expected", [
        (None, "openrouter/" + DEFAULT_MODELS["openrouter"]["vlm"]),
        ("google/gemini-2.5-flash", "openrouter/google/gemini-2.5-flash"),
        ("openrouter/google/gemini-2.5-flash", "openrouter/google/gemini-2.5-flash"),
        ("ollama/qwen3.8:27b", "ollama/qwen3.8:27b"),
    ])
    def test_openrouter_exports_env_and_routes_vision(self, vision, expected):
        with patch.dict(os.environ, OLLAMA_ENV, clear=False):
            os.environ["A_LIME_LLM_BASE_URL"] = "http://localhost:11434"
            vlm = apply_llm_config(resolve_llm_config(
                llm_backend="openrouter", llm_model="anthropic/claude-sonnet-4.5", vlm_model=vision))
            assert vlm == expected
            assert self._env() == {"A_LIME_LLM_BACKEND": "openrouter",
                                   "A_LIME_LLM_MODEL": "anthropic/claude-sonnet-4.5",
                                   "A_LIME_LLM_BASE_URL": None}


class TestCommandLine:
    def test_defaults_leave_env_driven_options_unset(self):
        args = _parse_args([])
        options = _flow_options(args)
        assert args.max_workers == 2
        assert options == dict(
            only_oa=True, use_vlm_filter=False, sources=None, table_method=None,
            digitization_method="vlm", llm_backend=None, llm_model=None,
            llm_base_url=None, vlm_model=None, max_papers=None, backlog_per_run=10,
            max_attempts=3,
            report_with_llm=True, build_kg=True, kg_points=False,
            supplementary="extract", supplementary_options={"root": "data/supplementary", "policy": {}},
        )

    def test_every_pipeline_option_reaches_the_flow(self):
        args = _parse_args([
            "--once", "--max-papers", "5", "--max-attempts", "2", "--max-workers", "4",
            "--include-closed",
            "--llm-backend", "openai", "--llm-model", "gpt-5-mini",
            "--llm-base-url", "http://proxy/v1", "--vlm-model", "openai/gpt-5-mini",
            "--digitization-method", "ocr", "--use-vlm-filter",
            "--sources", "figures,tables,text", "--table-method", "text",
            "--no-knowledge-graph", "--kg-points", "--no-report-llm",
            "--repair", "llm", "--repair-model", "qwen3.8:27b",
        ])
        assert args.max_workers == 4
        assert _flow_options(args) == dict(
            only_oa=False, use_vlm_filter=True,
            sources=("figures", "tables", "text"), table_method="text",
            digitization_method="ocr", llm_backend="openai", llm_model="gpt-5-mini",
            llm_base_url="http://proxy/v1", vlm_model="openai/gpt-5-mini",
            max_papers=5, backlog_per_run=10, max_attempts=2,
            report_with_llm=False, build_kg=False,
            kg_points=True,
            supplementary="extract", supplementary_options={"root": "data/supplementary", "policy": {}},
            repair="llm", repair_model="qwen3.8:27b",
        )

    def test_sources_all_and_legacy_digitization_flag(self):
        args = _parse_args(["--sources", "all", "--digitization", "ocr"])
        assert args.sources == ("figures", "tables", "text")
        assert args.digitization_method == "ocr"

    def test_bad_source_and_worker_count_fail_early(self):
        with pytest.raises(SystemExit):
            _parse_args(["--sources", "figures,tabels"])
        with pytest.raises(SystemExit):
            _parse_args(["--max-workers", "0"])
        with pytest.raises(SystemExit):
            _parse_args(["--llm-backend", "bedrock"])


class TestServeSchedule:
    def test_cron_is_the_default(self):
        schedule, described = _serve_schedule(_parse_args(["--serve", "--cron", "0 3 * * 1"]))
        assert schedule == {"cron": "0 3 * * 1"}
        assert described == "cron '0 3 * * 1'"

    def test_every_days_is_an_interval_from_the_anchor(self):
        args = _parse_args(["--serve", "--every-days", "3", "--anchor", "2026-11-29T03:00"])
        (key, schedule), = _serve_schedule(args)[0].items()
        assert key == "schedule"
        assert schedule.interval == timedelta(days=3)
        assert schedule.anchor_date == datetime(2026, 11, 29, 3, 0).astimezone()
        assert schedule.anchor_date.tzinfo is not None

    def test_anchor_defaults_to_now_to_the_minute(self):
        args = _parse_args(["--serve", "--every-days", "3"])
        now = datetime(2026, 11, 29, 18, 7, 42, 123)
        schedule, described = _serve_schedule(args, now=now)
        assert schedule["schedule"].anchor_date == datetime(2026, 11, 29, 18, 7).astimezone()
        assert described.startswith("every 3 days from 2026-11-29 18:07")

    def test_bare_date_anchor_means_midnight(self):
        args = _parse_args(["--every-days", "2", "--anchor", "2026-11-29"])
        assert args.anchor == datetime(2026, 11, 29).astimezone()

    def test_bad_interval_options_fail_early(self):
        with pytest.raises(SystemExit):
            _parse_args(["--every-days", "0"])
        with pytest.raises(SystemExit):
            _parse_args(["--every-days", "3", "--anchor", "next tuesday"])
        with pytest.raises(SystemExit):
            _parse_args(["--anchor", "2026-11-29"])  # anchor without --every-days


# ── One-off search mode and the backlog of earlier searches ───────────────

from unittest.mock import Mock  # noqa: E402

import run_search_and_extract  # noqa: E402
from libs.monitor.store import Store  # noqa: E402


class TestSearchModeAndBacklogOptions:
    def test_search_mode_and_backlog_reach_the_flow(self):
        options = _flow_options(_parse_args(
            ["--once", "--search-mode", "backfill", "--max-papers", "20",
             "--backlog-per-run", "0"]))
        assert options["search_mode"] == "backfill"
        assert options["backlog_per_run"] == 0
        assert options["max_papers"] == 20

    def test_search_mode_is_left_to_config_by_default(self):
        assert "search_mode" not in _flow_options(_parse_args([]))

    def test_backfill_cannot_be_served_but_incremental_can(self):
        with pytest.raises(SystemExit):
            _parse_args(["--serve", "--search-mode", "backfill"])
        assert _parse_args(["--serve", "--search-mode", "incremental"]).search_mode == "incremental"

    def test_bad_values_fail_early(self):
        with pytest.raises(SystemExit):
            _parse_args(["--search-mode", "everything"])
        with pytest.raises(SystemExit):
            _parse_args(["--backlog-per-run", "-1"])


class TestSearchStageOverride:
    @pytest.fixture
    def fake_pipeline(self, monkeypatch):
        """A stand-in for libs/search-paper/oa_pipeline that records its mode."""
        module = Mock(SEARCH_MODE="incremental")
        seen = []

        def main():
            seen.append(module.SEARCH_MODE)
            return [{"doi": "10.1/a", "is_oa": True}, {"doi": " ", "is_oa": True},
                    {"doi": "10.1/closed", "is_oa": False}]

        module.main = main
        monkeypatch.setitem(sys.modules, "oa_pipeline", module)
        return module, seen

    def test_override_applies_to_one_search_and_is_restored(self, fake_pipeline):
        module, seen = fake_pipeline
        papers = run_search_and_extract.search_papers_stage(search_mode="Backfill")
        assert seen == ["backfill"]
        assert module.SEARCH_MODE == "incremental"
        assert [p["doi"] for p in papers] == ["10.1/a"]
        run_search_and_extract.search_papers_stage()
        assert seen == ["backfill", "incremental"]

    def test_restored_even_when_the_search_fails(self, fake_pipeline):
        module, _ = fake_pipeline
        module.main = Mock(side_effect=RuntimeError("OpenAlex down"))
        with pytest.raises(RuntimeError):
            run_search_and_extract.search_papers_stage(search_mode="backfill")
        assert module.SEARCH_MODE == "incremental"

    def test_unknown_mode_is_refused_before_searching(self, fake_pipeline):
        _, seen = fake_pipeline
        with pytest.raises(ValueError, match="search_mode"):
            run_search_and_extract.search_papers_stage(search_mode="all-time")
        assert seen == []


class TestStoreBacklog:
    def test_never_attempted_first_then_failed_with_attempts_left(self):
        store = Store()
        store.record_attempt("10.1/failed-once", "failed")
        store.register_paper("10.1/old", title="Old")
        store.register_paper("10.1/new", title="New")
        store.record_attempt("10.1/done", "extracted")
        store.record_attempt("10.1/empty", "no_data_extracted")
        for _ in range(3):
            store.record_attempt("10.1/hopeless", "failed")

        backlog = store.backlog(10, max_attempts=3)
        assert [p["doi"] for p in backlog] == ["10.1/old", "10.1/new", "10.1/failed-once"]
        assert backlog[0] == {"doi": "10.1/old", "title": "Old", "backlog": True}

    def test_limit_exclude_and_off(self):
        store = Store()
        for doi in ("10.1/a", "10.1/b", "10.1/c"):
            store.register_paper(doi)
        assert [p["doi"] for p in store.backlog(1)] == ["10.1/a"]
        assert [p["doi"] for p in store.backlog(5, exclude=[" 10.1/A ", None])] == ["10.1/b", "10.1/c"]
        assert store.backlog(0) == []


class TestFlowRunWithBacklog:
    """Run the flow body with the search and extraction stubbed out."""

    @pytest.fixture
    def flow(self, monkeypatch):
        from flows import alime_flow as flow
        monkeypatch.setattr(flow, "get_run_logger", Mock(return_value=Mock()))
        monkeypatch.setattr(flow, "resolve_llm_config", Mock(return_value={
            "backend": "ollama", "text_model": "m", "base_url": None}))
        monkeypatch.setattr(flow, "apply_llm_config", Mock(return_value="ollama/m"))
        # The real selection tasks, against the per-test database.
        monkeypatch.setattr(flow, "select_new_task", flow.select_new_task.fn)
        monkeypatch.setattr(flow, "backlog_task", flow.backlog_task.fn)
        for name in ("sync_database_task", "corpus_growth_task", "corpus_stats_task",
                     "merge_kg_task", "report_task"):
            monkeypatch.setattr(flow, name, Mock(return_value=None))

        submitted = []

        def submit(paper, run_id, **kwargs):
            # The real task records each outcome in the database.
            Store().record_attempt(paper["doi"], "extracted", run_id=run_id)
            submitted.append(paper["doi"])
            future = Mock()
            future.result.return_value = {"doi": paper["doi"], "status": "extracted"}
            return future

        monkeypatch.setattr(flow, "extract_paper_task", Mock(submit=submit))
        flow.submitted = submitted
        return flow

    def _search(self, flow, monkeypatch, dois):
        calls = []

        def search(only_oa=True, search_mode=None):
            calls.append(search_mode)
            return [{"doi": d, "title": d} for d in dois]

        monkeypatch.setattr(flow, "search_task", search)
        return calls

    def test_capped_backfill_papers_come_back_in_later_runs(self, flow, monkeypatch):
        store = Store()
        store.record_attempt("10.1/known", "extracted")
        calls = self._search(flow, monkeypatch, ["10.1/known", "10.1/a", "10.1/b", "10.1/c"])

        summary = flow.alime_flow.fn(search_mode="backfill", max_papers=1,
                                     backlog_per_run=0, report_with_llm=False)
        assert calls == ["backfill"]
        assert flow.submitted == ["10.1/a"]
        assert (summary["searched"], summary["already_known"], summary["new_papers"]) == (4, 1, 1)
        assert summary["search_mode"] == "backfill"
        flow.corpus_growth_task.assert_called_once_with(summary["run_id"])
        flow.corpus_stats_task.assert_called_once_with()
        assert "from_backlog" not in summary
        assert store.get_paper("10.1/b").status == "discovered"

        # A later incremental run finds only a new paper, and takes one held-back
        # backfill paper from the backlog on top of it.
        flow.submitted.clear()
        calls = self._search(flow, monkeypatch, ["10.1/fresh"])
        summary = flow.alime_flow.fn(backlog_per_run=1, report_with_llm=False)
        assert calls == [None]
        assert flow.submitted == ["10.1/fresh", "10.1/b"]
        assert (summary["new_papers"], summary["from_backlog"], summary["extracted"]) == (1, 1, 2)
        assert "search_mode" not in summary

        flow.submitted.clear()
        self._search(flow, monkeypatch, [])
        flow.alime_flow.fn(backlog_per_run=5, report_with_llm=False)
        assert flow.submitted == ["10.1/c"]

    @pytest.mark.parametrize("failed", ["corpus_stats", "corpus_growth"])
    def test_reports_refresh_independently_on_empty_pass(self, flow, monkeypatch, failed):
        self._search(flow, monkeypatch, [])
        monkeypatch.setattr(flow, "report_issue", Mock())
        flow.corpus_stats_task.return_value = "stats/index.html"
        flow.corpus_growth_task.return_value = "growth/index.html"
        getattr(flow, failed + "_task").side_effect = ValueError("unreadable input")

        summary = flow.alime_flow.fn(report_with_llm=False)
        flow.corpus_growth_task.assert_called_once_with(summary["run_id"])
        flow.corpus_stats_task.assert_called_once_with()
        assert summary[failed] is None
        assert summary["corpus_stats" if failed == "corpus_growth" else "corpus_growth"].endswith("index.html")
        assert flow.report_issue.call_args.args[0] == failed + "_failed"
        flow.report_task.assert_called_once_with(summary["run_id"], use_llm=False)

    def test_backlog_skips_papers_this_search_already_returned(self, flow, monkeypatch):
        store = Store()
        store.register_paper("10.1/waiting")
        self._search(flow, monkeypatch, ["10.1/waiting"])
        summary = flow.alime_flow.fn(backlog_per_run=5, report_with_llm=False)
        assert flow.submitted == ["10.1/waiting"]
        assert summary["new_papers"] == 1
        assert "from_backlog" not in summary
