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
_CLOSER = {"{": "}", "[": "]"}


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
    # which also covers a leading "Here is the JSON:" sentence. Only the
    # opener that comes first is tried: a truncated object still contains
    # complete inner arrays, and returning one of those as "the answer" is
    # worse than returning nothing.
    starts = [(candidate.find(o), o) for o in _CLOSER]
    starts = [(i, o) for i, o in starts if i != -1]
    if starts:
        start, opener = min(starts)
        end = candidate.rfind(_CLOSER[opener])
        if end > start:
            parsed = _try_load(candidate[start:end + 1])
            if parsed is not None:
                return parsed

    return default


def parse_last_llm_json(raw, accept, default=None):
    """Return the final answer of a reply in which the model corrected itself.

    Some models answer, reconsider in prose and then answer again, although
    only JSON was asked for. ``parse_llm_json`` cannot load such a reply: the
    outermost span covers both answers and the prose between them. Here the
    reply is scanned for complete JSON values instead, and the last one that
    ``accept`` approves and that starts its own line is the answer.

    A value quoted inside a sentence ("I dropped [[...]]") is not an answer,
    so one that comes after the last answer makes the reply ambiguous, as does
    an answer cut off mid-way: both give ``default`` rather than a guess. A
    reply whose only acceptable value is inline ("Answer: [[...]]") is fine.

    Only for callers that expect a single answer. Where a reply may hold
    several values that all count, taking the last one would lose data.
    """
    value = parse_llm_json(raw, default=None)
    if value is not None:
        return value if accept(value) else default
    if not isinstance(raw, str):
        return default

    text = _THINK_RE.sub("", raw)
    found = []  # (starts its own line, value)
    position = 0
    while True:
        starts = [i for i in (text.find(o, position) for o in _CLOSER) if i != -1]
        if not starts:
            break
        start = min(starts)
        own_line = not text[text.rfind("\n", 0, start) + 1:start].strip()
        end = _balanced_end(text, start)
        if end is None:
            if own_line:
                return default  # cut off mid-answer
            position = start + 1  # a stray bracket in prose
            continue
        value = _try_load(text[start:end])
        if value is not None and accept(value):
            found.append((own_line, value))
        position = end

    if len(found) == 1 or (found and found[-1][0]):
        return found[-1][1]
    return default


def _balanced_end(text, start):
    """Index just past the bracket closing ``text[start]``, or ``None`` if it never closes."""
    stack = []
    in_string = escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in _CLOSER:
            stack.append(_CLOSER[ch])
        elif ch in ("}", "]"):
            if stack.pop() != ch:
                return None
            if not stack:
                return i + 1
    return None


def repair_truncated_json(raw):
    """Best-effort parse of JSON that was cut off mid-stream.

    A model that hits its output cap (Ollama ``num_predict``, ``max_tokens``)
    stops in the middle of a value, so nothing in ``parse_llm_json`` can load
    it. This drops the trailing partial element and closes every open object
    and array, returning the parsed leading part — or ``None`` when the text is
    not truncated JSON at all. Only for callers that can use a partial payload;
    whatever came after the cut is gone, so they should say so in their output.
    """
    if not isinstance(raw, str):
        return None
    text = _strip_fences(_THINK_RE.sub("", raw).strip())
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        return None
    text = text[min(starts):]

    stack = []
    cuts = []  # (index of a ',', open containers at that point)
    in_string = escaped = False
    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in _CLOSER:
            stack.append(ch)
        elif ch in ("}", "]"):
            if not stack:
                return None  # malformed rather than truncated
            stack.pop()
            if not stack:
                # The top-level value is complete; anything after it is noise.
                return _try_load(text[:i + 1])
        elif ch == ",":
            cuts.append((i, tuple(stack)))
    if not stack:
        return None

    def closed(prefix, open_stack):
        return prefix + "".join(_CLOSER[c] for c in reversed(open_stack))

    candidates = []
    # Only trust the tail as-is when it ends on a closed container. A trailing
    # number or literal may itself be cut short ("3.14" from "3.14159"), and a
    # wrong point is worse than one point fewer.
    if not in_string and text.rstrip()[-1:] in ("}", "]"):
        candidates.append(closed(text.rstrip(), stack))
    for i, open_stack in reversed(cuts[-200:]):
        candidates.append(closed(text[:i], open_stack))
    for candidate in candidates:
        parsed = _try_load(candidate)
        if parsed is not None:
            return parsed
    return None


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
