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
            llm_base_url=None, vlm_model=None, max_papers=None, max_attempts=3,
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
            max_papers=5, max_attempts=2, report_with_llm=False, build_kg=False,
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
