"""The OpenRouter backend: requests sent by every extraction path, and wiring."""

import pytest

from libs.figure.vlm_digitizer import call_vlm
from libs.llm import OpenRouterLLM, build_text_llm
from libs.llm.openrouter import OpenRouterError, model_id, vlm_id
from libs.repair.pipeline import _repair_llm
from libs.repair.units.pipeline import _model as unit_repair_llm

_ENV = ("A_LIME_LLM_MODEL", "A_LIME_LLM_TIMEOUT", "A_LIME_VLM_TIMEOUT", "A_LIME_REPAIR_MODEL",
        "A_LIME_UNIT_REPAIR_MODEL", "A_LIME_OPENROUTER_REASONING", "A_LIME_OPENROUTER_MAX_TOKENS",
        "A_LIME_OPENROUTER_RETRIES", "A_LIME_LLM_BASE_URL")


class Response:
    def __init__(self, body, status_code=200, headers=None):
        self.body, self.status_code, self.headers = body, status_code, headers or {}
        self.text = str(body)

    def json(self):
        return self.body


def _answer(content='{"ok": true}', finish="stop"):
    return Response({"choices": [{"message": {"content": content}, "finish_reason": finish}]})


@pytest.fixture
def openrouter(monkeypatch):
    monkeypatch.setenv("A_LIME_LLM_BACKEND", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-must-not-be-sent")
    for key in _ENV:
        monkeypatch.delenv(key, raising=False)
    calls, replies = [], []

    def post(url, json, headers, timeout):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return replies.pop(0) if replies else _answer()

    monkeypatch.setattr("requests.post", post)
    monkeypatch.setattr("time.sleep", lambda s: None)
    return calls, replies


@pytest.mark.parametrize("path", ["text", "name_repair", "unit_repair", "vision"])
def test_every_path_sends_an_openrouter_request(openrouter, monkeypatch, path):
    calls, _ = openrouter
    monkeypatch.setenv("A_LIME_LLM_MODEL", "anthropic/claude-sonnet-4.5")
    if path == "name_repair":
        monkeypatch.setenv("A_LIME_REPAIR_MODEL", "qwen/qwen3-235b-a22b")
    if path == "unit_repair":
        monkeypatch.setenv("A_LIME_UNIT_REPAIR_MODEL", "openrouter/openai/gpt-5-mini")

    if path == "vision":
        result = call_vlm("openrouter/google/gemini-2.5-flash", "Extract data", "aW1n", mime_type="image/png")
    else:
        factory = {"text": build_text_llm, "name_repair": _repair_llm, "unit_repair": unit_repair_llm}[path]
        result = factory().predict("Extract data")

    assert result == '{"ok": true}'
    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"] == {"Authorization": "Bearer sk-or-test"}
    payload = call["json"]
    assert payload["model"] == {"text": "anthropic/claude-sonnet-4.5", "name_repair": "qwen/qwen3-235b-a22b",
                                "unit_repair": "openai/gpt-5-mini", "vision": "google/gemini-2.5-flash"}[path]
    assert "reasoning" not in payload
    if path == "vision":
        text, image = payload["messages"][0]["content"]
        assert text == {"type": "text", "text": "Extract data"}
        assert image["image_url"]["url"] == "data:image/png;base64,aW1n"
        assert payload["temperature"] == 0.1 and "max_tokens" not in payload
    else:
        assert payload["messages"] == [{"role": "user", "content": "Extract data"}]
        assert payload["temperature"] == 0.0
    if path == "unit_repair":
        assert payload["max_tokens"] == 2048 and call["timeout"] == 60
    elif path != "vision":
        assert "max_tokens" not in payload and call["timeout"] == 600


def test_reasoning_cap_and_truncation(openrouter, monkeypatch):
    calls, replies = openrouter
    monkeypatch.setenv("A_LIME_OPENROUTER_REASONING", "high")
    monkeypatch.setenv("A_LIME_OPENROUTER_MAX_TOKENS", "32000")
    replies.append(_answer('{"partial', finish="length"))
    llm = build_text_llm()
    assert isinstance(llm, OpenRouterLLM) and llm.model == "openai/gpt-5-mini"
    assert llm.predict("p") == '{"partial'
    assert llm._truncated is True
    assert calls[0]["json"]["reasoning"] == {"effort": "high", "exclude": True}
    assert calls[0]["json"]["max_tokens"] == 32000
    monkeypatch.setenv("A_LIME_OPENROUTER_REASONING", "none")
    llm.predict("p")
    assert calls[1]["json"]["reasoning"] == {"enabled": False}
    assert llm._truncated is False


def test_retries_rate_limits_then_reports_errors(openrouter, monkeypatch):
    calls, replies = openrouter
    replies.extend([Response({"error": {"message": "rate limited"}}, 429, {"Retry-After": "1"}), _answer()])
    assert build_text_llm().predict("p") == '{"ok": true}'
    assert len(calls) == 2

    replies.append(Response({"error": {"message": "invalid model"}}, 400))
    with pytest.raises(OpenRouterError, match="invalid model"):
        build_text_llm().predict("p")
    replies.append(Response({"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}))
    with pytest.raises(OpenRouterError, match="output cap"):
        build_text_llm().predict("p")
    # A vision failure is logged and returns None, as for the other providers.
    replies.append(Response({"error": {"message": "no image support"}}, 404))
    assert call_vlm("openrouter/x/y", "p", "aW1n") is None


def test_key_and_model_checks(monkeypatch, openrouter):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(OpenRouterError, match="OPENROUTER_API_KEY"):
        build_text_llm().predict("p")
    # An Ollama tag left in .env is caught before any request.
    monkeypatch.setenv("A_LIME_LLM_MODEL", "qwen3.8:27b")
    with pytest.raises(ValueError, match="vendor"):
        build_text_llm()
    assert model_id("openrouter/openai/gpt-5-mini") == "openai/gpt-5-mini"
    assert vlm_id("openai/gpt-5-mini") == "openrouter/openai/gpt-5-mini"
    for kept in ("openrouter/openai/gpt-5-mini", "ollama/qwen3.8:27b", "claude-code/sonnet"):
        assert vlm_id(kept) == kept


def test_minimized_reasoning_for_short_queries(openrouter):
    # libs/kg/ask.py sets this for its one-SELECT requests.
    calls, _ = openrouter
    llm = build_text_llm()
    llm.minimize_thinking = True
    llm.predict("p")
    assert calls[0]["json"]["reasoning"] == {"effort": "low", "exclude": True}
