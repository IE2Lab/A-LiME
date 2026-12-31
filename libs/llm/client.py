"""Configurable text LLM backend for A-LiME extraction.

The miners only need a small ``predict(prompt: str) -> str`` interface.  This
module keeps that interface stable while allowing the backend to be selected
from environment variables.
"""

from __future__ import annotations

import json
import logging
import os
import shlex
import subprocess
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value


@dataclass
class CommandLLM:
    """LLM adapter for an external command.

    The command receives ``{"prompt": "..."}`` on stdin and must print either a
    raw model response or JSON with a ``text``, ``output``, ``response``, or
    ``content`` field.  This is intentionally generic so it can wrap OpenClaw's
    native LLM/task command when available without coupling A-LiME to one CLI
    shape.
    """

    command: str
    timeout: int = 300

    def predict(self, prompt: str) -> str:
        payload = json.dumps({"prompt": prompt})
        proc = subprocess.run(
            shlex.split(self.command),
            input=payload,
            text=True,
            capture_output=True,
            timeout=self.timeout,
            check=False,
        )
        if proc.returncode != 0:
            stderr = proc.stderr.strip()
            raise RuntimeError(
                f"LLM command failed with exit code {proc.returncode}: {stderr}"
            )

        output = proc.stdout.strip()
        if not output:
            raise RuntimeError("LLM command returned no output")

        try:
            parsed = json.loads(output)
        except json.JSONDecodeError:
            return output

        if isinstance(parsed, str):
            return parsed
        if isinstance(parsed, dict):
            for key in ("text", "output", "response", "content"):
                value = parsed.get(key)
                if isinstance(value, str):
                    return value

        return output


DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "llama3.1"
DEFAULT_OLLAMA_NUM_CTX = 262144
DEFAULT_OLLAMA_NUM_PREDICT = 65536
DEFAULT_OLLAMA_RETRIES = 2
_OLLAMA_RETRY_STATUSES = {500, 502, 503, 504}


def ollama_model_info(model_tag: str, *, base_url: str | None = None) -> dict:
    import requests

    base = (base_url or os.getenv("OLLAMA_API_BASE", DEFAULT_OLLAMA_BASE_URL)).rstrip("/")
    response = requests.post(f"{base}/api/show", json={"model": model_tag}, timeout=10)
    response.raise_for_status()
    return response.json()


def post_ollama_chat(url: str, payload: dict, *, timeout: int, keep_options: bool = False):
    """POST to Ollama's ``/api/chat``, resending after a server error (5xx).

    A 5xx is usually the model runner crashing, which fails the request being
    answered and every request queued behind it. The queued ones only need
    sending again. The one being answered is typically a runaway: Ollama's MLX
    runner runs out of Metal buffers from about 150k tokens into one answer,
    and would do so again. So a resend is capped at
    ``DEFAULT_OLLAMA_NUM_PREDICT`` tokens, which nearly every complete answer
    fits in and which ends a runaway as a cut-off answer instead of another
    crash. ``keep_options`` resends the request unchanged (benchmarks).

    ``A_LIME_OLLAMA_RETRIES`` sets the number of resends (default 2, 0 turns
    them off). Other statuses are returned for the caller to handle; a 5xx
    that persists raises ``requests.HTTPError`` with Ollama's own message.
    """
    import requests

    retries = max(0, int(_env("A_LIME_OLLAMA_RETRIES", str(DEFAULT_OLLAMA_RETRIES))))
    for attempt in range(retries + 1):
        response = requests.post(url, json=payload, timeout=timeout)
        if response.status_code not in _OLLAMA_RETRY_STATUSES:
            return response
        detail = " ".join((response.text or "").split())[:300]
        message = f"Ollama returned {response.status_code} for '{payload['model']}': {detail or 'no details'}"
        if attempt == retries:
            raise requests.HTTPError(message, response=response)
        options = payload.get("options") or {}
        if not keep_options and options.get("num_predict", 0) > DEFAULT_OLLAMA_NUM_PREDICT:
            payload = {**payload, "options": {**options, "num_predict": DEFAULT_OLLAMA_NUM_PREDICT}}
        delay = 5 * 2 ** attempt               # the runner needs a few seconds to reload
        logger.warning("%s. Retrying in %ds (%d of %d).", message, delay, attempt + 1, retries)
        time.sleep(delay)


def ollama_thinking_level(info: dict, *, prefer_xhigh: bool, minimize: bool = False) -> str | bool | None:
    """Select the request's think value from the levels advertised by Ollama."""
    if "thinking" not in (info.get("capabilities") or []):
        return None
    values = (info.get("thinking") or {}).get("values")
    if minimize:
        return next((v for v in (False, "low", "medium") if v in (values or [])), None)
    if not prefer_xhigh or values is None:
        return "medium"  # The existing text default and the fallback for older servers.
    for level in ("xhigh", "medium", True):
        if level in values:
            return level
    return None  # Use the model's own default for other sets of levels.


@dataclass
class OllamaLLM:
    """LLM adapter for a local model served by Ollama.

    Talks to Ollama's native ``/api/chat`` endpoint, so it only needs the
    ``requests`` package and a running ``ollama serve``.
    """

    model: str
    base_url: str = DEFAULT_OLLAMA_BASE_URL
    temperature: float = 0.0
    timeout: int = 3600
    # Reasoning and the final JSON share the generation budget. Keep a finite
    # cap to bound repetition while leaving room for reasoning.
    max_tokens: int = DEFAULT_OLLAMA_NUM_PREDICT
    context_length: int = DEFAULT_OLLAMA_NUM_CTX
    minimize_thinking: bool = False
    _thinking_levels: dict[tuple[str, str, bool], str | bool | None] = field(default_factory=dict, init=False,
                                                                      repr=False, compare=False)

    def _thinking_level(self) -> str | bool | None:
        key = (self.base_url, self.model, self.minimize_thinking)
        if key not in self._thinking_levels:
            try:
                info = ollama_model_info(self.model, base_url=self.base_url)
            except Exception:
                return None
            details = info.get("details") or {}
            names = (self.model.rsplit("/", 1)[-1], details.get("family") or "", *(details.get("families") or []))
            is_qwen = any(name.casefold().startswith("qwen") for name in names)
            self._thinking_levels[key] = ollama_thinking_level(
                info, prefer_xhigh=is_qwen, minimize=self.minimize_thinking)
        return self._thinking_levels[key]

    def predict(self, prompt: str) -> str:
        import requests

        url = f"{self.base_url.rstrip('/')}/api/chat"
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {
                "temperature": self.temperature,
                "num_predict": self.max_tokens,
                "num_ctx": self.context_length,
            },
        }
        think = self._thinking_level()
        if think is not None:
            payload["think"] = think
        try:
            response = post_ollama_chat(url, payload, timeout=self.timeout)
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(
                f"Could not reach Ollama at {self.base_url}. "
                "Is `ollama serve` running?"
            ) from e

        if response.status_code == 404:
            raise RuntimeError(
                f"Ollama does not know the model '{self.model}'. "
                f"Pull it first with:  ollama pull {self.model}"
            )
        response.raise_for_status()

        body = response.json()
        # "length" means the answer was cut off at num_predict; a caller that
        # cannot parse it can tell truncation apart from a malformed answer.
        self._truncated = body.get("done_reason") == "length"
        content = (body.get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError(
                f"Ollama returned no final message content for model '{self.model}' "
                f"(done_reason={body.get('done_reason', 'unknown')}, "
                f"generated tokens={body.get('eval_count', 'unknown')})."
            )
        return content


def build_text_llm(openai_api_key: str | None = None, temperature: float = 0.0):
    """Build the configured text LLM.

    Environment variables:
    - ``A_LIME_LLM_BACKEND``: ``openai-compatible`` (default), ``ollama``,
      ``openrouter`` (hosted models of many vendors through one
      ``OPENROUTER_API_KEY`` — see ``libs.llm.openrouter``), ``command``, or
      ``claude-code`` (headless ``claude -p``; no API key, billed to the CLI's
      sign-in — see ``libs.llm.claude_code``).
    - ``A_LIME_LLM_MODEL``: text extraction model, default ``gpt-4``
      (``llama3.1`` when the backend is ``ollama``, ``openai/gpt-5-mini`` for
      ``openrouter``, whose ids name the vendor). Ignored by ``claude-code``,
      which uses ``A_LIME_CLAUDE_MODEL`` or else the CLI's default model.
    - ``A_LIME_LLM_BASE_URL``: optional API base URL (OpenAI-compatible URL,
      or the Ollama server URL — default ``http://localhost:11434``).
    - ``A_LIME_LLM_API_KEY``: API key for the configured backend.
    - ``A_LIME_LLM_COMMAND``: command used when backend is ``command``.
    - ``A_LIME_LLM_TIMEOUT``: command/request timeout in seconds, default
      ``300`` (``3600`` for ``ollama``).
    - ``A_LIME_LLM_NUM_PREDICT``: Ollama generation cap, default ``65536``
      (includes reasoning and the final answer).
    - ``A_LIME_OLLAMA_NUM_CTX``: Ollama context window for text and vision,
      default ``262144``.
    """

    backend = _env("A_LIME_LLM_BACKEND", "openai-compatible").lower()

    if backend == "ollama":
        return OllamaLLM(
            model=_env("A_LIME_LLM_MODEL", DEFAULT_OLLAMA_MODEL),
            base_url=_env("A_LIME_LLM_BASE_URL", DEFAULT_OLLAMA_BASE_URL),
            temperature=temperature,
            timeout=int(_env("A_LIME_LLM_TIMEOUT", "3600")),
            max_tokens=int(_env("A_LIME_LLM_NUM_PREDICT", str(DEFAULT_OLLAMA_NUM_PREDICT))),
            context_length=int(_env("A_LIME_OLLAMA_NUM_CTX", str(DEFAULT_OLLAMA_NUM_CTX))),
        )

    if backend == "command":
        command = _env("A_LIME_LLM_COMMAND")
        if not command:
            raise ValueError(
                "A_LIME_LLM_BACKEND=command requires A_LIME_LLM_COMMAND"
            )
        timeout = int(_env("A_LIME_LLM_TIMEOUT", "300"))
        return CommandLLM(command=command, timeout=timeout)

    if backend == "openrouter":
        from .openrouter import DEFAULT_OPENROUTER_MODEL, OpenRouterLLM, default_max_tokens

        # The Ollama-style A_LIME_LLM_BASE_URL is not used: a .env written for
        # Ollama would otherwise send the OpenRouter key to localhost.
        return OpenRouterLLM(
            model=_env("A_LIME_LLM_MODEL", DEFAULT_OPENROUTER_MODEL),
            temperature=temperature,
            timeout=int(_env("A_LIME_LLM_TIMEOUT", "600")),
            max_tokens=default_max_tokens(),
        )

    if backend == "claude-code":
        from .claude_code import ClaudeCodeLLM

        return ClaudeCodeLLM(
            # Not A_LIME_LLM_MODEL: .env files commonly hold another backend's
            # model there (e.g. an Ollama tag), which the CLI would reject.
            model=_env("A_LIME_CLAUDE_MODEL"),
            timeout=int(_env("A_LIME_LLM_TIMEOUT", "1800")),
        )

    if backend not in {"openai", "openai-compatible", "langchain"}:
        raise ValueError(
            "Unsupported A_LIME_LLM_BACKEND. "
            "Use 'openai-compatible', 'ollama', 'openrouter', 'command', or 'claude-code'."
        )

    # Imported lazily so the other backends work without langchain.
    from langchain_community.chat_models import ChatOpenAI

    model = _env("A_LIME_LLM_MODEL", "gpt-4")
    # A_LIME_LLM_MODEL/--llm-model wants a raw OpenAI model id (e.g. "gpt-5-mini"),
    # unlike --vlm-model which is litellm-style and prefixed (e.g. "openai/gpt-4o").
    # Mixing the two up sends a malformed id straight to the OpenAI API and fails
    # with an opaque "invalid model ID" 400 — strip the prefix and warn instead.
    if "/" in model:
        prefix, _, rest = model.partition("/")
        if prefix in {"openai", "openai-compatible"} and rest:
            print(
                f"Warning: A_LIME_LLM_MODEL/--llm-model was '{model}', which looks like "
                f"the litellm-style prefixed format used by --vlm-model. Using '{rest}' "
                "instead (a raw OpenAI model id is expected here)."
            )
            model = rest
    base_url = _env("A_LIME_LLM_BASE_URL")
    api_key = _env("A_LIME_LLM_API_KEY", openai_api_key or _env("OPENAI_API_KEY"))
    if base_url and not api_key:
        api_key = "not-needed"

    kwargs = {
        "model_name": model,
        "openai_api_key": api_key,
    }
    # OpenAI's reasoning models (o1/o3/o4-*, gpt-5-*, gpt-6-*) reject any temperature
    # other than their fixed default of 1 — langchain's ChatOpenAI otherwise
    # defaults to 0.7 and sends it regardless, so it must be forced explicitly.
    kwargs["temperature"] = 1 if _is_reasoning_model(model) else temperature
    if base_url:
        kwargs["openai_api_base"] = base_url

    return ChatOpenAI(**kwargs)


_REASONING_MODEL_PREFIXES = ("o1", "o3", "o4", "gpt-5", "gpt-6")


def _is_reasoning_model(model: str) -> bool:
    return model.lower().startswith(_REASONING_MODEL_PREFIXES)
