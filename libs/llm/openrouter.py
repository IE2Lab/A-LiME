"""OpenRouter backend for text and vision calls.

OpenRouter (https://openrouter.ai) serves many vendors' models behind one
OpenAI-style ``/chat/completions`` endpoint and one key. Both the text miners
(``A_LIME_LLM_BACKEND=openrouter``) and the vision digitizer
(``--vlm-model openrouter/<vendor>/<model>``) call it directly through
``requests``, so neither langchain nor litellm is involved.

Settings:

- ``OPENROUTER_API_KEY``: required. Only this variable is read, never
  ``OPENAI_API_KEY``/``A_LIME_LLM_API_KEY``, so an OpenAI key is not sent to a
  third party by accident.
- ``A_LIME_LLM_MODEL``: text model as OpenRouter names it, e.g.
  ``openai/gpt-5-mini`` or ``anthropic/claude-sonnet-4.5``. An
  ``openrouter/`` prefix (the litellm spelling) is accepted and stripped.
- ``A_LIME_OPENROUTER_REASONING``: optional reasoning effort sent with every
  request (``minimal``, ``low``, ``medium``, ``high``; ``none`` to switch it
  off). Unset leaves each model's own default.
- ``A_LIME_OPENROUTER_MAX_TOKENS``: optional output cap for text and vision.
  Unset leaves each model's own limit.
- ``A_LIME_OPENROUTER_RETRIES``: retries after a rate limit (429) or an
  upstream error (5xx), default ``2``. Failed requests are not billed.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

BACKEND_NAME = "openrouter"
VLM_PREFIX = BACKEND_NAME + "/"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-5-mini"
_RETRY_STATUSES = {408, 429, 500, 502, 503, 504}


class OpenRouterError(RuntimeError):
    pass


def _env(name: str) -> str | None:
    return os.getenv(name) or None


def is_openrouter_vlm(vlm_model: str | None) -> bool:
    return bool(vlm_model) and vlm_model.startswith(VLM_PREFIX)


def vlm_id(model: str) -> str:
    """The ``--vlm-model`` spelling that routes ``model`` through OpenRouter.

    Used where the vision model follows an ``openrouter`` text backend.
    ``openai/gpt-5-mini`` becomes ``openrouter/openai/gpt-5-mini``; ids that
    already pick a direct route (``openrouter/``, ``ollama/``, ``claude-code``)
    are kept, so local or CLI vision can still be paired with it.
    """
    if model.startswith((VLM_PREFIX, "ollama/", "ollama_chat/", "claude-code")):
        return model
    return VLM_PREFIX + model


def model_id(model: str) -> str:
    """``openrouter/openai/gpt-5-mini`` or ``openai/gpt-5-mini`` -> ``openai/gpt-5-mini``.

    OpenRouter ids always name the vendor; a bare id here is almost always an
    Ollama tag or OpenAI id left in ``.env`` for another backend, which
    OpenRouter would reject with a less helpful message.
    """
    model = model.strip()
    if model.startswith(VLM_PREFIX):
        model = model[len(VLM_PREFIX):]
    if "/" not in model:
        raise ValueError(
            f"OpenRouter model ids name the vendor, e.g. '{DEFAULT_OPENROUTER_MODEL}'; "
            f"got '{model}'. Pass --llm-model/--vlm-model or set A_LIME_LLM_MODEL "
            "(see https://openrouter.ai/models).")
    return model


def _api_key() -> str:
    key = _env("OPENROUTER_API_KEY")
    if not key:
        raise OpenRouterError("The OpenRouter backend needs OPENROUTER_API_KEY (in .env or the environment).")
    return key


def _reasoning(minimize: bool) -> dict | None:
    if minimize:
        return {"effort": "low", "exclude": True}
    effort = (_env("A_LIME_OPENROUTER_REASONING") or "").lower()
    if not effort:
        return None
    if effort in {"none", "off", "false", "0"}:
        return {"enabled": False}
    # The answer is read from message.content; the reasoning text is not needed.
    return {"effort": effort, "exclude": True}


def default_max_tokens() -> int | None:
    value = _env("A_LIME_OPENROUTER_MAX_TOKENS")
    return int(value) if value else None


def chat(model: str, content, *, temperature: float | None = 0.0, max_tokens: int | None = None,
         timeout: int = 600, minimize_reasoning: bool = False) -> tuple[str, str | None]:
    """One user message to OpenRouter; returns ``(text, finish_reason)``.

    ``content`` is a string or an OpenAI-style content list (text plus
    ``image_url`` parts). Raises ``OpenRouterError`` on any failure, including
    a response with no answer text.
    """
    import requests

    payload: dict = {"model": model_id(model), "messages": [{"role": "user", "content": content}]}
    if temperature is not None:
        # OpenRouter drops sampling parameters a model does not support, so
        # reasoning models that only accept their default are not an error.
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)
    reasoning = _reasoning(minimize_reasoning)
    if reasoning is not None:
        payload["reasoning"] = reasoning
    headers = {"Authorization": f"Bearer {_api_key()}"}
    retries = int(_env("A_LIME_OPENROUTER_RETRIES") or 2)

    for attempt in range(retries + 1):
        try:
            response = requests.post(f"{OPENROUTER_BASE_URL}/chat/completions", json=payload,
                                     headers=headers, timeout=timeout)
        except requests.exceptions.RequestException as e:
            if attempt < retries:
                time.sleep(2 ** attempt * 5)
                continue
            raise OpenRouterError(f"Could not reach OpenRouter: {e}") from e
        if response.status_code in _RETRY_STATUSES and attempt < retries:
            wait = response.headers.get("Retry-After")
            delay = float(wait) if wait and wait.replace(".", "", 1).isdigit() else 2 ** attempt * 5
            logger.warning("OpenRouter returned %s for %s; retrying in %.0fs.",
                           response.status_code, payload["model"], delay)
            time.sleep(min(delay, 120))
            continue
        break

    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else None
    if response.status_code >= 400 or error:
        message = (error or {}).get("message") if isinstance(error, dict) else error
        raise OpenRouterError(
            f"OpenRouter request for '{payload['model']}' failed "
            f"({response.status_code}): {message or response.text[:300]}")

    choices = body.get("choices") or []
    if not choices:
        raise OpenRouterError(f"OpenRouter returned no choices for '{payload['model']}'.")
    choice = choices[0]
    if choice.get("error"):
        raise OpenRouterError(f"OpenRouter upstream error for '{payload['model']}': {choice['error']}")
    finish = choice.get("finish_reason") or choice.get("native_finish_reason")
    text = (choice.get("message") or {}).get("content")
    if isinstance(text, list):  # Some providers return content parts.
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    if not isinstance(text, str) or not text.strip():
        raise OpenRouterError(
            f"OpenRouter returned no answer text for '{payload['model']}' (finish_reason={finish}). "
            + ("The output cap was reached; raise or unset max_tokens." if finish == "length" else ""))
    return text, finish


@dataclass
class OpenRouterLLM:
    """Text LLM adapter with the miners' ``predict(prompt) -> str`` interface.

    ``model``, ``max_tokens`` and ``timeout`` are plain attributes so the
    repair steps can override them as they do for the other backends.
    """

    model: str = DEFAULT_OPENROUTER_MODEL
    temperature: float = 0.0
    timeout: int = 600
    max_tokens: int | None = None
    minimize_thinking: bool = False

    def __post_init__(self):
        self.model = model_id(self.model)

    def predict(self, prompt: str) -> str:
        text, finish = chat(self.model, prompt, temperature=self.temperature, max_tokens=self.max_tokens,
                            timeout=self.timeout, minimize_reasoning=self.minimize_thinking)
        # Lets a caller that cannot parse the answer tell truncation apart
        # from a malformed answer (as with OllamaLLM).
        self._truncated = finish == "length"
        return text
