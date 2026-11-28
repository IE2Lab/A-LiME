"""Check the requests sent by both native Ollama extraction paths."""

import pytest

from libs.figure.vlm_digitizer import _default_ollama_vision_thinking, _ollama_vlm_chat
from libs.llm.client import build_text_llm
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
