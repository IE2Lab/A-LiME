"""Configurable text LLM backend for A-LiME extraction.

The miners only need a small ``predict(prompt: str) -> str`` interface.  This
module keeps that interface stable while allowing the backend to be selected
from environment variables.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass

from langchain_community.chat_models import ChatOpenAI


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


def build_text_llm(openai_api_key: str | None = None, temperature: float = 0.0):
    """Build the configured text LLM.

    Environment variables:
    - ``A_LIME_LLM_BACKEND``: ``openai-compatible`` (default) or ``command``.
    - ``A_LIME_LLM_MODEL``: text extraction model, default ``gpt-4``.
    - ``A_LIME_LLM_BASE_URL``: optional OpenAI-compatible API base URL.
    - ``A_LIME_LLM_API_KEY``: API key for the configured backend.
    - ``A_LIME_LLM_COMMAND``: command used when backend is ``command``.
    - ``A_LIME_LLM_TIMEOUT``: command timeout in seconds, default ``300``.
    """

    backend = _env("A_LIME_LLM_BACKEND", "openai-compatible").lower()

    if backend == "command":
        command = _env("A_LIME_LLM_COMMAND")
        if not command:
            raise ValueError(
                "A_LIME_LLM_BACKEND=command requires A_LIME_LLM_COMMAND"
            )
        timeout = int(_env("A_LIME_LLM_TIMEOUT", "300"))
        return CommandLLM(command=command, timeout=timeout)

    if backend not in {"openai", "openai-compatible", "langchain"}:
        raise ValueError(
            "Unsupported A_LIME_LLM_BACKEND. Use 'openai-compatible' or 'command'."
        )

    model = _env("A_LIME_LLM_MODEL", "gpt-4")
    base_url = _env("A_LIME_LLM_BASE_URL")
    api_key = _env("A_LIME_LLM_API_KEY", openai_api_key or _env("OPENAI_API_KEY"))
    if base_url and not api_key:
        api_key = "not-needed"

    kwargs = {
        "temperature": temperature,
        "model_name": model,
        "openai_api_key": api_key,
    }
    if base_url:
        kwargs["openai_api_base"] = base_url

    return ChatOpenAI(**kwargs)
