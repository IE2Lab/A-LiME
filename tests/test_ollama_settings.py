"""Check the requests sent by both native Ollama extraction paths."""

import pytest

from libs.figure.vlm_digitizer import _ollama_vlm_chat
from libs.llm.client import build_text_llm


@pytest.mark.parametrize("path", ["text", "vision"])
@pytest.mark.parametrize("thinking", [True, False])
@pytest.mark.parametrize("override", [False, True])
def test_ollama_request_settings(monkeypatch, path, thinking, override):
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "ollama")
    monkeypatch.setenv("A_LIME_LLM_MODEL", "qwen3.8:27b")
    for key in ("A_LIME_LLM_NUM_PREDICT", "A_LIME_VLM_NUM_PREDICT",
                "A_LIME_OLLAMA_NUM_CTX", "A_LIME_LLM_TIMEOUT", "A_LIME_VLM_TIMEOUT"):
        monkeypatch.delenv(key, raising=False)
    if override:
        monkeypatch.setenv("A_LIME_LLM_NUM_PREDICT", "48000")
        monkeypatch.setenv("A_LIME_VLM_NUM_PREDICT", "48000")
        monkeypatch.setenv("A_LIME_OLLAMA_NUM_CTX", "131072")
        monkeypatch.setenv("A_LIME_LLM_TIMEOUT", "1800")
        monkeypatch.setenv("A_LIME_VLM_TIMEOUT", "1800")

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
            return Response({"capabilities": ["thinking"] if thinking else []})
        calls.append((json, timeout))
        return Response({"message": {"thinking": "reasoning", "content": '{"ok": true}'},
                         "done_reason": "stop"})

    monkeypatch.setattr("requests.post", post)
    if path == "text":
        result = build_text_llm().predict("Extract data")
    else:
        result = _ollama_vlm_chat("qwen3.8:27b", "Extract data", "image-base64")

    # Downstream parsers must receive the final answer, not the thinking field.
    assert result == '{"ok": true}'
    assert len(calls) == 1
    payload, timeout = calls[0]
    assert payload["model"] == "qwen3.8:27b"
    assert payload["options"]["num_predict"] == (48000 if override else 65536)
    assert payload["options"]["num_ctx"] == (131072 if override else 262144)
    assert timeout == (1800 if override else 3600)
    if thinking:
        assert payload["think"] == "medium"
    else:
        assert "think" not in payload
    if path == "vision":
        assert payload["messages"][0]["images"] == ["image-base64"]
