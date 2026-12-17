"""Text and vision completions through a headless Claude Code CLI (``claude -p``).

This backend lets A-LiME run without an LLM API key of its own: every call is
billed to whatever account the local ``claude`` CLI is signed in with, so a
pipeline launched from Claude Code (for example through ``mcp_server.py``)
uses the same login as the session that launched it.

Each call is one isolated, tool-less turn:

- ``--tools ""`` and ``--strict-mcp-config`` give the model no tools and no
  MCP servers. A-LiME only wants text back, and without them a nested CLI
  cannot start the A-LiME MCP server again.
- ``--system-prompt`` replaces Claude Code's agentic system prompt with a
  short extraction one, which is cheaper and keeps answers to the requested
  JSON.
- ``--no-session-persistence`` keeps the thousands of calls a corpus run
  makes out of the user's session history.

``--bare`` is deliberately not used: it disables OAuth/keychain sign-in, and
using that sign-in is the point of this backend.

The prompt goes in as one ``stream-json`` user message, so an image is just
another content block and text and vision share one code path.

Environment variables:

- ``A_LIME_CLAUDE_BIN``: path to the ``claude`` executable. Otherwise
  ``claude`` on ``PATH``, then ``~/.claude/local/claude``, then the binary
  bundled with the newest Claude Code VS Code extension.
- ``A_LIME_CLAUDE_MODEL``: model alias or id (``sonnet``, ``haiku``,
  ``opus``, a full id). Unset means the CLI's own default model.
- ``A_LIME_CLAUDE_EFFORT``: thinking effort passed as ``--effort`` (``low``,
  ``medium``, ``high``, ``xhigh``, ``max``). Unset means the CLI default.
- ``A_LIME_CLAUDE_SYSTEM_PROMPT``: overrides the extraction system prompt.

A model may also carry its effort as a suffix, ``claude-sonnet-5-5:high``, so
callers that only pass a model string (the MCP tools' ``model`` argument)
can choose it too; the suffix wins over ``A_LIME_CLAUDE_EFFORT``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

BACKEND_NAME = "claude-code"

DEFAULT_SYSTEM_PROMPT = (
    "You are a precise scientific data-extraction engine used inside an automated "
    "pipeline. Follow the instructions in the user message exactly. When a JSON "
    "answer is requested, reply with that JSON only: no prose, no explanation, and "
    "no Markdown code fences unless the instructions ask for them. Never invent "
    "values that are not supported by the provided text or image."
)


class ClaudeCodeError(RuntimeError):
    """The Claude Code CLI could not be run or returned no usable answer."""


def _env(name: str) -> str | None:
    value = os.getenv(name)
    return value or None


def find_claude_cli() -> str:
    """Return the path of a usable ``claude`` executable, or raise."""
    explicit = _env("A_LIME_CLAUDE_BIN")
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
        raise ClaudeCodeError(f"A_LIME_CLAUDE_BIN={explicit!r} is not an executable file")

    on_path = shutil.which("claude")
    if on_path:
        return on_path

    candidates = [Path.home() / ".claude" / "local" / "claude"]
    # The VS Code / Cursor extensions ship their own binary without putting it
    # on PATH; prefer the newest installed version.
    for ext_root in (Path.home() / ".vscode" / "extensions",
                     Path.home() / ".cursor" / "extensions"):
        bundled = sorted(ext_root.glob("anthropic.claude-code-*/resources/native-binary/claude"),
                         key=lambda p: p.parent.parent.parent.name, reverse=True)
        candidates.extend(bundled)
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)

    raise ClaudeCodeError(
        "Could not find the Claude Code CLI. Install it (https://claude.com/claude-code), "
        "put `claude` on PATH, or set A_LIME_CLAUDE_BIN to its path."
    )


def build_command(cli: str, model: str | None = None,
                  system_prompt: str | None = None) -> list[str]:
    command = [
        cli, "-p",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--verbose",  # required by the CLI for stream-json output
        "--tools", "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--setting-sources", "",
        "--system-prompt", system_prompt or _env("A_LIME_CLAUDE_SYSTEM_PROMPT") or DEFAULT_SYSTEM_PROMPT,
    ]
    model, effort = split_effort(model or _env("A_LIME_CLAUDE_MODEL"))
    effort = effort or _env("A_LIME_CLAUDE_EFFORT")
    if model:
        command += ["--model", model]
    if effort:
        command += ["--effort", effort]
    return command


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def split_effort(model: str | None) -> tuple[str | None, str | None]:
    """``claude-sonnet-5-5:high`` -> (``claude-sonnet-5-5``, ``high``).

    Only a known effort level counts as a suffix, so ids with other colons
    (Bedrock's ``...-v1:0``) pass through unchanged.
    """
    if not model:
        return model, None
    base, sep, suffix = model.rpartition(":")
    if sep and base and suffix.lower() in EFFORT_LEVELS:
        return base, suffix.lower()
    return model, None


def build_message(prompt: str, image_b64: str | None = None,
                  mime_type: str = "image/jpeg") -> str:
    """The single stream-json user message the CLI reads from stdin."""
    content: list[dict] = [{"type": "text", "text": prompt}]
    if image_b64:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": mime_type, "data": image_b64},
        })
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def parse_stream(stdout: str) -> str:
    """Pull the final answer out of the CLI's stream-json output."""
    result_event = None
    assistant_text: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "result":
            result_event = event
        elif event.get("type") == "assistant":
            for block in (event.get("message") or {}).get("content") or []:
                if block.get("type") == "text" and block.get("text"):
                    assistant_text.append(block["text"])

    if result_event is None:
        raise ClaudeCodeError("Claude Code CLI produced no result event")
    if result_event.get("is_error") or result_event.get("subtype") not in (None, "success"):
        detail = result_event.get("result") or result_event.get("subtype") or "unknown error"
        raise ClaudeCodeError(f"Claude Code CLI reported an error: {detail}")

    text = result_event.get("result")
    if not isinstance(text, str) or not text.strip():
        text = "\n".join(assistant_text)
    if not text.strip():
        raise ClaudeCodeError("Claude Code CLI returned an empty answer")
    return text.strip()


def complete(prompt: str, image_b64: str | None = None, mime_type: str = "image/jpeg",
             model: str | None = None, timeout: int = 1800) -> str:
    """One prompt (and optionally one image) in, the model's text answer out."""
    command = build_command(find_claude_cli(), model=model)
    try:
        proc = subprocess.run(
            command,
            input=build_message(prompt, image_b64, mime_type),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise ClaudeCodeError(f"Claude Code CLI timed out after {timeout}s") from e
    except OSError as e:
        raise ClaudeCodeError(f"Could not start the Claude Code CLI: {e}") from e

    try:
        return parse_stream(proc.stdout)
    except ClaudeCodeError as e:
        if proc.returncode == 0:
            raise
        # The useful message (e.g. "Not logged in") is usually in the result
        # event rather than on stderr, so keep both.
        stderr = (proc.stderr or "").strip()[-2000:]
        detail = f"{e}; stderr: {stderr}" if stderr else str(e)
        raise ClaudeCodeError(
            f"Claude Code CLI exited with code {proc.returncode}: {detail}") from None


def model_from_vlm_id(vlm_model: str) -> str | None:
    """``claude-code`` -> CLI default model; ``claude-code/sonnet`` -> ``sonnet``."""
    _, _, model = vlm_model.partition("/")
    return model or None


def is_claude_code_vlm(vlm_model: str | None) -> bool:
    return bool(vlm_model) and (vlm_model == BACKEND_NAME or vlm_model.startswith(BACKEND_NAME + "/"))


@dataclass
class ClaudeCodeLLM:
    """Text LLM adapter with the ``predict(prompt) -> str`` interface the miners use."""

    model: str | None = None
    timeout: int = 1800

    def predict(self, prompt: str) -> str:
        return complete(prompt, model=self.model, timeout=self.timeout)
