"""Check the requests sent by both native Ollama extraction paths."""

from unittest.mock import Mock

import pytest
import requests

from libs.figure.vlm_digitizer import _default_ollama_vision_thinking, _ollama_vlm_chat
from libs.llm.client import OllamaLLM, build_text_llm
from libs.repair.pipeline import _repair_llm
from libs.repair.units.pipeline import _model as unit_repair_llm


@pytest.mark.parametrize("path", ["text", "name_repair", "unit_repair", "vision"])
@pytest.mark.parametrize("thinking", [True, False])
@pytest.mark.parametrize("override", [False, True])
def test_ollama_request_settings(monkeypatch, path, thinking, override):
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "ollama")
    monkeypatch.setenv("A_LIME_LLM_MODEL", "qwen3.8:27b")
    for key in ("A_LIME_LLM_NUM_PREDICT", "A_LIME_VLM_NUM_PREDICT",
                "A_LIME_OLLAMA_NUM_CTX", "A_LIME_LLM_TIMEOUT", "A_LIME_VLM_TIMEOUT",
                "A_LIME_REPAIR_MODEL", "A_LIME_UNIT_REPAIR_MODEL"):
        monkeypatch.delenv(key, raising=False)
    if override:
        monkeypatch.setenv("A_LIME_LLM_NUM_PREDICT", "48000")
        monkeypatch.setenv("A_LIME_VLM_NUM_PREDICT", "48000")
        monkeypatch.setenv("A_LIME_OLLAMA_NUM_CTX", "131072")
        monkeypatch.setenv("A_LIME_LLM_TIMEOUT", "1800")
        monkeypatch.setenv("A_LIME_VLM_TIMEOUT", "1800")
        repair_models = {"name_repair": "A_LIME_REPAIR_MODEL", "unit_repair": "A_LIME_UNIT_REPAIR_MODEL"}
        if path in repair_models:
            monkeypatch.setenv("A_LIME_LLM_MODEL", "llama3.1")
            monkeypatch.setenv(repair_models[path], "qwen3.8:27b")

    calls = []

    class Response:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    def post(url, json, timeout):
        if url.endswith("/api/show"):
            assert json["model"] == "qwen3.8:27b"
            return Response({"capabilities": ["thinking"] if thinking else [],
                             "thinking": {"values": [False, "low", "medium", "xhigh"]}})
        calls.append((json, timeout))
        return Response({"message": {"thinking": "reasoning", "content": '{"ok": true}'},
                         "done_reason": "stop"})

    monkeypatch.setattr("requests.post", post)
    if path == "vision":
        result = _ollama_vlm_chat("qwen3.8:27b", "Extract data", "image-base64")
    else:
        factory = {"text": build_text_llm, "name_repair": _repair_llm, "unit_repair": unit_repair_llm}[path]
        result = factory().predict("Extract data")

    # Downstream parsers must receive the final answer, not the thinking field.
    assert result == '{"ok": true}'
    assert len(calls) == 1
    payload, timeout = calls[0]
    assert payload["model"] == "qwen3.8:27b"
    assert payload["options"]["num_ctx"] == (131072 if override else 262144)
    if path == "unit_repair":
        assert payload["options"]["num_predict"] == 2048
        assert timeout == 60
    else:
        assert payload["options"]["num_predict"] == (48000 if override else 65536)
        assert timeout == (1800 if override else 3600)
    if thinking:
        assert payload["think"] == "xhigh"
    else:
        assert "think" not in payload
    if path == "vision":
        assert payload["messages"][0]["images"] == ["image-base64"]


@pytest.mark.parametrize(("metadata", "expected"), [
    ({}, "medium"),
    ({"thinking": {"values": ["low", "medium", "high"]}}, "medium"),
    ({"thinking": {"values": [False, True]}}, True),
    ({"thinking": {"values": ["low", "high"]}}, None),
])
def test_vision_thinking_fallbacks(monkeypatch, metadata, expected):
    monkeypatch.setattr("libs.figure.vlm_digitizer.ollama_model_info",
                        lambda tag: {"capabilities": ["thinking"], **metadata})
    assert _default_ollama_vision_thinking("test-model") == expected


def test_text_thinking_uses_selected_model_family_and_endpoint(monkeypatch):
    from libs.llm.client import OllamaLLM

    seen = []

    def model_info(tag, *, base_url):
        seen.append((tag, base_url))
        family = {"llama": "llama", "my-alias": "Qwen3"}[tag]
        return {"capabilities": ["thinking"], "details": {"family": family},
                "thinking": {"values": ["low", "medium", "xhigh"]}}

    monkeypatch.setattr("libs.llm.client.ollama_model_info", model_info)
    client = OllamaLLM("llama", base_url="http://local-text-server")
    assert client._thinking_level() == "medium"
    client.model = "my-alias"
    assert client._thinking_level() == "xhigh"
    assert client._thinking_level() == "xhigh"
    assert seen == [("llama", client.base_url), ("my-alias", client.base_url)]


def test_kg_ask_bounds_ollama_and_reports_thinking_only_reply(monkeypatch):
    from rdflib import Graph
    from build_knowledge_graph import run_ask

    monkeypatch.setattr("build_knowledge_graph.open_corpus", lambda *a, **kw: Graph())
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "ollama")
    monkeypatch.setenv("A_LIME_LLM_MODEL", "qwen3.8:27b")
    monkeypatch.setenv("A_LIME_LLM_NUM_PREDICT", "65536")
    monkeypatch.setenv("A_LIME_OLLAMA_NUM_CTX", "262144")
    monkeypatch.setenv("A_LIME_LLM_TIMEOUT", "3600")
    monkeypatch.setattr("libs.llm.client.ollama_model_info", lambda *a, **kw: {
        "capabilities": ["thinking"], "thinking": {"values": [False, "low", "xhigh"]}})
    response = Mock(status_code=200)
    response.json.return_value = {"message": {"thinking": "internal", "content": ""},
                                  "done_reason": "length", "eval_count": 2048}
    post = Mock(return_value=response)
    monkeypatch.setattr("requests.post", post)
    with pytest.raises(SystemExit, match="done_reason=length, generated tokens=2048") as error:
        run_ask("Which paper reports the highest conductivity?")
    assert "internal" not in str(error.value)
    post.assert_called_once()
    request = post.call_args.kwargs
    assert request["timeout"] == 120
    assert request["json"]["think"] is False
    assert request["json"]["options"] == {"temperature": 0.0, "num_predict": 2048, "num_ctx": 262144}


@pytest.mark.parametrize("model, expected", [
    ("gpt-6-sol", True), ("GPT-6", True), ("gpt-5-mini", True), ("o3", True),
    ("gpt-4o", False), ("gpt-4.1", False),
])
def test_reasoning_models_get_fixed_temperature(model, expected):
    from libs.llm.client import _is_reasoning_model
    assert _is_reasoning_model(model) is expected


# ── --llm-backend switching in build_knowledge_graph.py ─────────────────────

def test_switching_ask_backend_drops_the_env_ollama_url():
    """An Ollama .env must not send an OpenAI request to localhost:11434 (404)."""
    from build_knowledge_graph import apply_llm_overrides

    env = {"A_LIME_LLM_BACKEND": "ollama", "A_LIME_LLM_MODEL": "qwen3.8:27b",
           "A_LIME_LLM_BASE_URL": "http://localhost:11434"}
    dropped = apply_llm_overrides("openai-compatible", "gpt-6-sol", None, env=env)
    assert env == {"A_LIME_LLM_BACKEND": "openai-compatible", "A_LIME_LLM_MODEL": "gpt-6-sol"}
    assert dropped == ["A_LIME_LLM_BASE_URL"]


def test_switching_ask_backend_without_a_model_drops_the_ollama_tag_too():
    from build_knowledge_graph import apply_llm_overrides

    env = {"A_LIME_LLM_BACKEND": "ollama", "A_LIME_LLM_MODEL": "qwen3.8:27b",
           "A_LIME_LLM_BASE_URL": "http://localhost:11434"}
    apply_llm_overrides("openai", env=env)
    assert env == {"A_LIME_LLM_BACKEND": "openai"}


def test_explicit_base_url_and_same_family_switch_are_kept():
    from build_knowledge_graph import apply_llm_overrides

    env = {"A_LIME_LLM_BACKEND": "ollama", "A_LIME_LLM_BASE_URL": "http://localhost:11434"}
    apply_llm_overrides("openai-compatible", "local", "http://localhost:11434/v1", env=env)
    assert env["A_LIME_LLM_BASE_URL"] == "http://localhost:11434/v1"

    env = {"A_LIME_LLM_BACKEND": "openai", "A_LIME_LLM_MODEL": "m", "A_LIME_LLM_BASE_URL": "http://h/v1"}
    assert apply_llm_overrides("openai-compatible", env=env) == []
    assert env == {"A_LIME_LLM_BACKEND": "openai-compatible", "A_LIME_LLM_MODEL": "m",
                   "A_LIME_LLM_BASE_URL": "http://h/v1"}

    env = {"A_LIME_LLM_BACKEND": "ollama", "A_LIME_LLM_BASE_URL": "http://gpu-box:11434"}
    apply_llm_overrides(None, "llama3.1", None, env=env)   # no backend switch: .env URL stays
    assert env["A_LIME_LLM_BASE_URL"] == "http://gpu-box:11434"


def test_ask_error_names_the_endpoint(monkeypatch):
    from rdflib import Graph
    from build_knowledge_graph import run_ask

    monkeypatch.setattr("build_knowledge_graph.open_corpus", lambda *a, **kw: Graph())
    monkeypatch.setattr("build_knowledge_graph.ask", lambda q, g: {
        "sparql": "", "rows": [], "attempts": 1, "error": "SPARQL generation failed: 404 page not found"})
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "openai-compatible")
    monkeypatch.setenv("A_LIME_LLM_MODEL", "gpt-6-sol")
    monkeypatch.setenv("A_LIME_LLM_BASE_URL", "http://localhost:11434")
    with pytest.raises(SystemExit, match="gpt-6-sol at http://localhost:11434: SPARQL generation failed"):
        run_ask("list out all entries with viscosity data collected")


class _Reply:
    def __init__(self, status=200, content="[]", text=""):
        self.status_code, self.text = status, text
        self._body = {"message": {"content": content}, "done_reason": "stop"}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)

    def json(self):
        return self._body


CRASH = _Reply(500, text='{"error":"mlx runner failed: Resource limit (499000) exceeded"}')


@pytest.fixture
def ollama(monkeypatch):
    """Queue Ollama's replies; returns (replies, options of each request, waits)."""
    replies, sent, waits = [], [], []
    monkeypatch.delenv("A_LIME_OLLAMA_RETRIES", raising=False)
    monkeypatch.setattr("time.sleep", waits.append)
    monkeypatch.setattr("libs.llm.client.ollama_model_info", lambda *a, **kw: {})
    monkeypatch.setattr("libs.figure.vlm_digitizer.ollama_model_info", lambda *a, **kw: {})

    def post(url, json, timeout):
        sent.append(json["options"])
        return replies.pop(0)

    monkeypatch.setattr("requests.post", post)
    return replies, sent, waits


@pytest.mark.parametrize("vision", [False, True])
def test_a_crashed_request_is_sent_again_with_a_bounded_answer(ollama, monkeypatch, vision):
    replies, sent, waits = ollama
    replies += [CRASH, _Reply(content="[[2, 'a']]")]
    monkeypatch.setenv("A_LIME_VLM_NUM_PREDICT", "196608")
    if vision:
        answer = _ollama_vlm_chat("qwen4", "Extract data", "b64")
    else:
        answer = OllamaLLM("qwen4", max_tokens=196608).predict("Pick figures")
    assert answer == "[[2, 'a']]"
    # A runaway answer is what crashes the runner; resent as is it would again.
    assert [o["num_predict"] for o in sent] == [196608, 65536]
    assert sent[0]["num_ctx"] == sent[1]["num_ctx"] and waits == [5]


def test_a_small_generation_cap_is_not_raised_by_the_retry(ollama):
    replies, sent, _ = ollama
    replies += [CRASH, _Reply(content="ok")]
    assert OllamaLLM("qwen4", max_tokens=2048).predict("p") == "ok"
    assert [o["num_predict"] for o in sent] == [2048, 2048]


def test_benchmark_settings_survive_the_retry(ollama):
    from libs.figure.vlm_digitizer import OllamaVisionOptions

    replies, sent, _ = ollama
    replies += [CRASH, _Reply(content="ok")]
    options = OllamaVisionOptions(think="low", seed=1, num_ctx=262144, num_predict=196608)
    assert _ollama_vlm_chat("qwen4", "p", "b64", ollama_options=options) == "ok"
    assert sent[0] == sent[1]


@pytest.mark.parametrize("setting, requests_sent", [(None, 3), ("0", 1), ("1", 2)])
def test_retries_end_with_ollamas_own_message(ollama, monkeypatch, setting, requests_sent):
    replies, sent, _ = ollama
    replies += [CRASH] * 5
    if setting is not None:
        monkeypatch.setenv("A_LIME_OLLAMA_RETRIES", setting)
    with pytest.raises(requests.HTTPError, match="Resource limit") as error:
        OllamaLLM("qwen4").predict("p")
    assert error.value.response.status_code == 500
    assert len(sent) == requests_sent


@pytest.mark.parametrize("status", [400, 404])
def test_a_rejected_request_is_not_repeated(ollama, status):
    replies, sent, waits = ollama
    replies += [_Reply(status)] * 3
    with pytest.raises((RuntimeError, requests.HTTPError)):
        OllamaLLM("qwen4").predict("p")
    assert len(sent) == 1 and waits == []


def test_figure_selection_survives_one_ollama_crash(ollama):
    from libs.caption.Caption_miner import CaptionMiner

    replies, _, _ = ollama
    replies += [CRASH, _Reply(content='[["2", "a"]]')]
    miner = CaptionMiner([{"label": "Figure 2", "caption": "(a) Cycling."}], llm=OllamaLLM("qwen4"))
    assert miner.error is None and miner.index == [["2", "a"]]
