"""Tolerant JSON extraction from LLM text output.

Models are inconsistent about the "return JSON and nothing else" instruction:
some wrap the object in ``` fences, some prepend a sentence, some leave a
``<think>`` block in the content. A bare ``json.loads`` on that text fails
with ``Expecting value: line 1 column 1 (char 0)``, which reads like an empty
response and hides the fact that the payload itself was fine.

``parse_llm_json`` peels those wrappers off. It is deliberately shared by
every miner so switching models does not break one call site at a time.
"""

from __future__ import annotations

import json
import re

_FENCE_RE = re.compile(r"^\s*(?:```|~~~)[ \t]*[A-Za-z0-9_+-]*[ \t]*\r?\n")
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def parse_llm_json(raw, default=None):
    """Return the JSON value embedded in ``raw``, or ``default`` if none.

    Handles, in order: a clean payload, a ``<think>`` preamble, markdown code
    fences, and finally the outermost ``{...}`` or ``[...]`` span in the text.
    """
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return default

    candidate = raw.strip()
    if not candidate:
        return default

    parsed = _try_load(candidate)
    if parsed is not None:
        return parsed

    # Reasoning models sometimes leave their scratchpad in the content.
    without_think = _THINK_RE.sub("", candidate).strip()
    if without_think != candidate:
        parsed = _try_load(without_think)
        if parsed is not None:
            return parsed
        candidate = without_think

    stripped = _strip_fences(candidate)
    if stripped != candidate:
        parsed = _try_load(stripped)
        if parsed is not None:
            return parsed
        candidate = stripped

    # Last resort: the outermost balanced-looking object or array in the text,
    # which also covers a leading "Here is the JSON:" sentence.
    for opener, closer in (("{", "}"), ("[", "]")):
        start = candidate.find(opener)
        end = candidate.rfind(closer)
        if start != -1 and end > start:
            parsed = _try_load(candidate[start:end + 1])
            if parsed is not None:
                return parsed

    return default


def _try_load(text):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None


def _strip_fences(text):
    """Remove a leading ```/``` ```json fence and its trailing counterpart."""
    without_open = _FENCE_RE.sub("", text, count=1)
    if without_open == text:
        return text
    return re.sub(r"(?:```|~~~)\s*$", "", without_open).strip()
