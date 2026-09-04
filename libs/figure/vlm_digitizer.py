"""
VLM-based graph digitizer — extracts data from scientific plots using
a Vision-Language Model instead of traditional CV + OCR.

Uses ``litellm`` as a unified API layer so you can choose any
vision-capable model provider (OpenAI, Gemini, Anthropic, etc.) by
simply passing a different ``vlm_model`` string.

This module is the VLM alternative to ``graph_digitizer.py`` (MatGD).
Its result follows the per-series schema (``schema_version`` 2): every
series carries the electrolyte and measurement conditions it was recorded
under, resolved against a figure-level ``shared`` block, so curves in one
panel that differ by electrolyte or condition stay distinguishable.

Usage
-----
>>> from libs.figure.vlm_digitizer import digitize_figure_vlm
>>> result = digitize_figure_vlm(
...     image_path="path/to/graph.png",
...     output_dir="path/to/output",
...     vlm_model="openai/gpt-4o",          # or "gemini/gemini-2.0-flash", etc.
...     caption_text="Figure 3a. Cycling ...",
... )
"""

from __future__ import annotations

import base64
import json
import logging
import re
from pathlib import Path
from typing import Any

from libs.llm import parse_llm_json
from libs.monitor import report_issue

logger = logging.getLogger(__name__)

# ── Default VLM extraction prompt ──────────────────────────────────────────

_EXTRACTION_PROMPT = """\
You are a scientific data extraction assistant specialising in reading \
quantitative data from scientific graphs and charts.

Analyse the image of a scientific figure provided below and extract ALL \
data series visible in the plot, together with the electrolyte and \
measurement conditions that apply to EACH series individually. Use the \
image, the caption, and the related paper text.

{caption_block}

{context_block}

**Instructions**:
1. Identify every panel (sub-plot) in the figure, keyed by its letter \
   (A, B, C ... or a, b, c ...). A figure with a single plot has one panel \
   with key "main".
2. Identify every distinct data series in every panel (different markers, \
   colours, line styles, or legend entries). One legend entry in one \
   panel is one series.
3. For each data series, extract every data point you can resolve from \
   the plotted positions. Use axis tick marks and gridlines as reference \
   and interpolate between neighbouring ticks. Do NOT snap values to \
   "nice numbers" (multiples of 5, 10, 50, etc.) unless the point clearly \
   lies exactly on such a value.
4. Report each panel's axis labels and units exactly as shown.
5. For each series, record the electrolyte it was measured in and the \
   conditions it was measured under. Curves in one panel usually differ \
   by exactly these things (a different salt, solvent, concentration, \
   temperature, rate or voltage window) — that difference is what the \
   per-series fields must capture.

**Shared vs per-series information**:
- Anything that is identical for EVERY series in the figure goes in \
  "shared" (electrolyte and/or conditions) and is left EMPTY in the \
  individual series (empty lists / null). It will be inherited.
- Anything that differs between series goes in that series' own \
  "electrolyte" / "conditions". A per-series value always overrides the \
  shared one.
- "cell_components" (electrodes, binder, separator, ...) is figure-level.

**Component classification rules — read carefully**:
- "electrolyte" is ONLY for chemicals that are part of the electrolyte \
  itself: solvents the salt is dissolved in, the dissolved salts (e.g. \
  LiPF6, LiTFSI, NaClO4, KOH), ionic liquids, and electrolyte additives \
  (e.g. FEC, VC).
- Electrode active materials (e.g. NCM811, LFP, NFMO, graphite, sulfur, \
  activated carbon), binders (e.g. PVDF, PTFE, CMC), conductive carbon, \
  separators, current collectors, interlayers, and counter/reference \
  electrodes (e.g. Li metal, Li-In alloy, Na metal) are NEVER electrolyte \
  components. Put them under "cell_components". A series whose legend \
  entry is an electrode material (e.g. "PPC-600") still gets an \
  "electrolyte" block describing the electrolyte it was tested in.
- If you cannot tell what role a chemical plays, put it in \
  "cell_components.other" rather than guessing an electrolyte role.
- For solvent/salt/additive names, copy the exact acronym or name as \
  printed (e.g. "PC", "DMC", "LiPF6", "EMIMBF4"), without commentary. \
  Put concentrations/amounts in their own field, not in the name: \
  "1 M LiPF6 in EC/DMC (1:1)" -> salts [{{"name": "LiPF6", \
  "concentration": "1 M"}}], solvents [{{"name": "EC", "amount": "1:1 v/v"}}, \
  {{"name": "DMC", "amount": "1:1 v/v"}}].

**Field format rules**:
- Every field is a bare value: NO parenthetical explanations, NO \
  qualifiers, NO sentences copied from the caption. \
  Wrong: "0.5 C (for cycling performance and rate capability)". Right: 0.5
- "label": the legend text for the series WITHOUT any panel reference \
  (the panel goes in "panel"). Wrong: "KOH (Panel A)". Right: "KOH".
- "C_rate": a number (or list of numbers if several apply), e.g. 0.5 or [1, 2, 5].
- "current_density": "<number> <unit>", e.g. "1 A/g" or "0.5 mA/cm2".
- "voltage_range": "<low>-<high> V", e.g. "2.0-4.3 V" (a single cut-off \
  voltage is fine, e.g. "3.0 V").
- "temperature": "<number> <unit>", e.g. "25 °C".
- Use null for anything not clearly stated; never write "Not specified" \
  or restate the question.

**Output format** — return valid JSON and nothing else:
{{
  "cell_components": {{
    "cathode": "<string or null>",
    "anode": "<string or null>",
    "binder": "<string or null>",
    "separator": "<string or null>",
    "counter_or_reference_electrode": "<string or null>",
    "other": ["<string>", ...]
  }},
  "shared": {{
    "electrolyte": {{
      "solvents": [{{"name": "<string>", "amount": "<string or null>"}}],
      "salts": [{{"name": "<string>", "concentration": "<string or null>"}}],
      "additives": [{{"name": "<string>", "amount": "<string or null>"}}]
    }},
    "conditions": {{
      "C_rate": <number, list of numbers, or null>,
      "current_density": "<string or null>",
      "voltage_range": "<string or null>",
      "temperature": "<string or null>"
    }}
  }},
  "panels": {{
    "<panel key>": {{
      "description": "<what this panel plots, a few words>",
      "x_label": "<x-axis label as shown>",
      "x_unit": "<x-axis unit or empty string>",
      "y_label": "<y-axis label as shown>",
      "y_unit": "<y-axis unit or empty string>"
    }},
    ...
  }},
  "series": [
    {{
      "label": "<legend label, no panel reference>",
      "panel": "<panel key>",
      "electrolyte": {{
        "solvents": [{{"name": "<string>", "amount": "<string or null>"}}],
        "salts": [{{"name": "<string>", "concentration": "<string or null>"}}],
        "additives": [{{"name": "<string>", "amount": "<string or null>"}}]
      }},
      "conditions": {{
        "C_rate": <number, list of numbers, or null>,
        "current_density": "<string or null>",
        "voltage_range": "<string or null>",
        "temperature": "<string or null>"
      }},
      "data_points": [
        {{"x": <number>, "y": <number>}},
        ...
      ]
    }},
    ...
  ],
  "warnings": ["<any extraction caveats>"]
}}

If no numeric data is extractable from the image, return:
{{"cell_components": {{}}, "shared": {{}}, "panels": {{}}, "series": [], \
"warnings": ["No extractable data found"]}}
"""


def digitize_figure_vlm(
    image_path: str | Path,
    output_dir: str | Path,
    vlm_model: str = "openai/gpt-4o",
    caption_text: str = "",
    context_text: str = "",
    max_image_side: int = 1600,
    max_context_chars: int = 6000,
) -> dict[str, Any] | None:
    """Run a VLM on a single figure image and return extracted data.

    Parameters
    ----------
    image_path : str or Path
        Path to the PNG/JPEG figure image.
    output_dir : str or Path
        Directory where the JSON result will be written.
    vlm_model : str
        ``litellm``-compatible model identifier.  Examples:
        ``"openai/gpt-4o"``, ``"openai/gpt-4o-mini"``,
        ``"gemini/gemini-2.0-flash"``, ``"anthropic/claude-sonnet-4-20250514"``,
        or a local Ollama model such as ``"ollama/llama3.2-vision"``
        (server URL taken from ``OLLAMA_API_BASE``, default
        ``http://localhost:11434``).
    caption_text : str
        Optional figure caption to give the VLM extra context.
    context_text : str
        Optional related paper text (paragraphs mentioning this figure,
        experimental/electrolyte descriptions) so metadata is grounded in
        the article body rather than only the legend/caption.
    max_image_side : int
        Resize images with a side larger than this before encoding
        (to stay within model token/pixel limits).
    max_context_chars : int
        Truncate ``context_text`` to this many characters before prompting.

    Returns
    -------
    dict or None
        The per-series result (``schema_version`` 2): ``cell_components``,
        ``shared`` (electrolyte/conditions common to every curve), ``panels``
        (axes per sub-plot), ``series`` (each with its own resolved
        ``electrolyte``, ``conditions``, ``inherited`` list and
        ``data_points``), ``warnings``, ``method`` and ``model`` — or ``None``
        if the call or JSON parsing fails. See ``normalize_vlm_result``.
    """
    image_path = Path(image_path)
    output_dir = Path(output_dir)

    if not image_path.exists():
        logger.warning("Image file does not exist: %s", image_path)
        return None

    # ── Encode the image to base64 ─────────────────────────────────────
    try:
        from PIL import Image as PILImage
        import io

        img = PILImage.open(image_path).convert("RGB")

        # Resize if too large
        w, h = img.size
        if max(w, h) > max_image_side:
            scale = max_image_side / max(w, h)
            img = img.resize((int(w * scale), int(h * scale)), PILImage.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        b64_image = base64.b64encode(buf.getvalue()).decode("utf-8")
        mime_type = "image/jpeg"
    except Exception as e:
        logger.warning("Could not open/encode image %s: %s", image_path, e)
        return None

    # ── Build the prompt ───────────────────────────────────────────────
    if caption_text:
        caption_block = f'**Figure caption**: "{caption_text}"'
    else:
        caption_block = ""

    if context_text:
        trimmed = context_text[:max_context_chars]
        context_block = (
            "**Related paper text** (use it to identify cell components, "
            "electrolyte composition, and cycling conditions):\n"
            f'"""\n{trimmed}\n"""'
        )
    else:
        context_block = ""

    prompt_text = _EXTRACTION_PROMPT.format(
        caption_block=caption_block, context_block=context_block
    )

    # ── Call the VLM ───────────────────────────────────────────────────
    vlm_model = normalize_vlm_model(vlm_model)

    if vlm_model.startswith(("ollama/", "ollama_chat/")):
        # Ollama is called natively rather than through litellm: litellm's
        # ollama_chat provider maps no parameter to Ollama's `think` flag
        # (only reasoning_effort -> think=True), so a thinking model spends
        # its whole num_predict budget on reasoning and returns empty
        # content. Going direct also means a local-only run does not need
        # litellm installed at all.
        try:
            raw_text = _ollama_vlm_chat(
                vlm_model.split("/", 1)[1], prompt_text, b64_image
            ).strip()
        except Exception as e:
            logger.error("VLM call failed for %s: %s", image_path, e)
            return None
    else:
        try:
            import litellm
            litellm.drop_params = True
        except ImportError:
            logger.error("litellm is not installed.  Run:  pip install litellm")
            return None

        try:
            response = litellm.completion(
                model=vlm_model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt_text},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:{mime_type};base64,{b64_image}"
                                },
                            },
                        ],
                    }
                ],
                temperature=0.1,
                drop_params=True,
            )
            raw_text = response.choices[0].message.content.strip()
        except Exception as e:
            logger.error("VLM call failed for %s: %s", image_path, e)
            return None

    if not raw_text:
        logger.error("VLM returned an empty response for %s", image_path)
        return None

    # ── Parse the JSON response ────────────────────────────────────────
    parsed = _parse_vlm_json(raw_text)

    if parsed is None:
        logger.error(
            "Could not parse VLM JSON response for %s. "
            "First 500 chars: %s",
            image_path,
            raw_text[:500],
        )
        return None

    # ── Normalise into the per-series schema and resolve SMILES ────────
    result = normalize_vlm_result(parsed)
    result["method"] = "vlm"
    result["model"] = vlm_model
    _annotate_smiles(result, image_path.name)

    # ── Write JSON to output directory ─────────────────────────────────
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = image_path.stem
    json_path = output_dir / f"{stem}_vlm.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    logger.info(
        "VLM extracted %d series from %s (model: %s)",
        len(result["series"]),
        image_path.name,
        vlm_model,
    )

    return result


# ── Per-series result schema ──────────────────────────────────────────────

SCHEMA_VERSION = 2
ELECTROLYTE_CATEGORIES = ("solvents", "salts", "additives")
CONDITION_KEYS = ("C_rate", "current_density", "voltage_range", "temperature")
_NULL_STRINGS = {"", "null", "none", "n/a", "na", "not specified", "not stated",
                 "unknown", "not given"}
_PANEL_SUFFIX_RE = re.compile(
    r"\s*[\(\[]\s*panel\s+([A-Za-z0-9]+)\s*[\)\]]\s*$", re.IGNORECASE
)


def empty_electrolyte() -> dict[str, list]:
    return {cat: [] for cat in ELECTROLYTE_CATEGORIES}


def empty_conditions() -> dict[str, Any]:
    return {key: None for key in CONDITION_KEYS}


def _clean_value(value):
    if isinstance(value, str) and value.strip().lower() in _NULL_STRINGS:
        return None
    return value


def _clean_items(items) -> list[dict]:
    """Keep only entries with a real name; accept bare strings as names."""
    cleaned = []
    for item in items or []:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            continue
        name = _clean_value(item.get("name"))
        if not isinstance(name, str) or not name.strip():
            continue
        entry = dict(item)
        entry["name"] = name.strip()
        cleaned.append(entry)
    return cleaned


def _normalize_electrolyte(raw) -> dict[str, list]:
    electrolyte = empty_electrolyte()
    if isinstance(raw, dict):
        for cat in ELECTROLYTE_CATEGORIES:
            electrolyte[cat] = _clean_items(raw.get(cat))
    return electrolyte


def _normalize_conditions(raw) -> dict[str, Any]:
    conditions = empty_conditions()
    if isinstance(raw, dict):
        for key in CONDITION_KEYS:
            conditions[key] = _clean_value(raw.get(key))
    return conditions


def normalize_vlm_result(parsed: dict) -> dict[str, Any]:
    """Coerce a raw VLM response into the per-series result schema.

    Every series ends up self-contained: its ``electrolyte`` and
    ``conditions`` are the values it stated itself, filled in from the
    figure-level ``shared`` block wherever it left them empty. The fields
    filled in that way are listed in the series' ``inherited`` so a consumer
    can tell a stated value from an inherited one.

    A response in the previous figure-level layout (``metadata`` + ``axes``)
    is mapped onto this one, so a model that ignores the schema still yields
    usable output: its electrolyte block becomes ``shared`` and every series
    inherits it.
    """
    parsed = parsed if isinstance(parsed, dict) else {}

    legacy = parsed.get("metadata") if isinstance(parsed.get("metadata"), dict) else {}
    cell_components = parsed.get("cell_components") or legacy.get("cell_components") or {}

    shared_raw = parsed.get("shared") if isinstance(parsed.get("shared"), dict) else {}
    shared = {
        "electrolyte": _normalize_electrolyte(
            shared_raw.get("electrolyte") or legacy.get("electrolyte_details")
        ),
        "conditions": _normalize_conditions(
            shared_raw.get("conditions") or legacy.get("cycling_conditions")
        ),
    }

    panels = parsed.get("panels") if isinstance(parsed.get("panels"), dict) else {}
    if not panels and isinstance(parsed.get("axes"), dict) and parsed["axes"]:
        panels = {"main": dict(parsed["axes"])}

    series_out = []
    for raw in parsed.get("series") or []:
        if not isinstance(raw, dict):
            continue
        label = raw.get("label")
        label = label.strip() if isinstance(label, str) else ""
        panel = raw.get("panel")
        match = _PANEL_SUFFIX_RE.search(label)
        if match:
            label = label[: match.start()].strip()
            panel = panel or match.group(1)
        if isinstance(panel, str):
            panel = panel.strip() or None
        if panel is None and len(panels) == 1:
            panel = next(iter(panels))

        electrolyte = _normalize_electrolyte(raw.get("electrolyte"))
        conditions = _normalize_conditions(raw.get("conditions"))
        inherited = []
        for cat in ELECTROLYTE_CATEGORIES:
            if not electrolyte[cat] and shared["electrolyte"][cat]:
                electrolyte[cat] = [dict(item) for item in shared["electrolyte"][cat]]
                inherited.append(cat)
        for key in CONDITION_KEYS:
            if conditions[key] is None and shared["conditions"][key] is not None:
                conditions[key] = shared["conditions"][key]
                inherited.append(key)

        series_out.append({
            "label": label,
            "panel": panel,
            "electrolyte": electrolyte,
            "conditions": conditions,
            "inherited": inherited,
            "data_points": raw.get("data_points") or [],
        })

    warnings = parsed.get("warnings") or []
    if not isinstance(warnings, list):
        warnings = [str(warnings)]

    return {
        "schema_version": SCHEMA_VERSION,
        "cell_components": cell_components,
        "shared": shared,
        "panels": panels,
        "series": series_out,
        "warnings": warnings,
    }


def _iter_electrolyte_items(result: dict):
    for cat in ELECTROLYTE_CATEGORIES:
        yield from result["shared"]["electrolyte"][cat]
    for series in result["series"]:
        for cat in ELECTROLYTE_CATEGORIES:
            yield from series["electrolyte"][cat]


def _annotate_smiles(result: dict, image_name: str) -> None:
    """Resolve every distinct chemical name once, then stamp SMILES on each item.

    Names recur across series (the same salt in five curves, an inherited
    solvent in all of them), so the lookup is deduplicated before any
    PubChem call is made.
    """
    names: list[str] = []
    for item in _iter_electrolyte_items(result):
        if item["name"] not in names:
            names.append(item["name"])
    if not names:
        return
    try:
        from SMILES.get_smiles import Get_smiles

        helper = Get_smiles(names)
        for item in _iter_electrolyte_items(result):
            item["SMILES"] = helper.smiles_dict.get(item["name"])
        if helper.none_smiles_list:
            logger.warning(
                "%d of %d distinct chemical name(s) in %s have no SMILES: %s",
                len(helper.none_smiles_list), len(names), image_name,
                ", ".join(helper.none_smiles_list),
            )
    except Exception as e:
        logger.warning("Could not fetch SMILES for electrolyte details: %s", e)
        report_issue(
            "smiles_lookup_unavailable",
            f"SMILES lookup step failed for {image_name}: {e}",
            details={"figure": image_name, "error": str(e)},
        )


# ── Helper: litellm model id normalisation ────────────────────────────────

def normalize_vlm_model(vlm_model: str) -> str:
    """Add the provider prefix litellm requires when it is obviously missing.

    ``--vlm-model`` is litellm-style and needs a provider prefix
    (``ollama/qwen3-vl:32b``), while ``--llm-model`` takes a bare model name.
    Passing the same string to both — the natural thing to do when running
    everything against one local model — makes litellm fail with
    "LLM Provider NOT provided". Ollama tags carry a ``:size`` suffix that no
    bare OpenAI/Anthropic model id uses, so an unprefixed name with a colon
    (or any unprefixed name while the text backend is Ollama) is routed to
    Ollama. Anything else is left untouched: litellm resolves well-known bare
    ids such as ``gpt-4o`` by itself.
    """
    import os

    if "/" in vlm_model:
        return vlm_model

    backend_is_ollama = (os.getenv("A_LIME_LLM_BACKEND") or "").lower() == "ollama"
    if ":" in vlm_model or backend_is_ollama:
        prefixed = f"ollama/{vlm_model}"
        logger.info(
            "vlm_model '%s' has no litellm provider prefix; treating it as "
            "'%s'. Pass the prefixed form to select a different provider.",
            vlm_model, prefixed,
        )
        return prefixed

    return vlm_model


# ── Helper: native Ollama vision chat ─────────────────────────────────────

def _ollama_vlm_chat(
    model_tag: str,
    prompt_text: str,
    b64_image: str,
    temperature: float = 0.1,
    num_predict: int = 8192,
    timeout: int = 900,
) -> str:
    """Send one image + prompt to Ollama's ``/api/chat`` and return the text.

    Mirrors ``libs.llm.client.OllamaLLM`` (the proven text path) but attaches
    an image. Ollama takes raw base64 in ``messages[].images`` — not a
    ``data:`` URI, which it rejects as "illegal base64 data at input byte 4".
    ``think`` is switched off for thinking-capable models so the generation
    budget produces an answer instead of reasoning tokens.
    """
    import os

    import requests

    base = os.getenv("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    payload: dict[str, Any] = {
        "model": model_tag,
        "messages": [
            {"role": "user", "content": prompt_text, "images": [b64_image]}
        ],
        "stream": False,
        # Cap generation: small local models can fall into endless repetition
        # loops and otherwise never return.
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    if _ollama_model_thinks(model_tag):
        payload["think"] = False

    try:
        response = requests.post(f"{base}/api/chat", json=payload, timeout=timeout)
    except requests.exceptions.ConnectionError as e:
        raise RuntimeError(
            f"Could not reach Ollama at {base}. Is `ollama serve` running?"
        ) from e

    if response.status_code == 404:
        raise RuntimeError(
            f"Ollama does not know the model '{model_tag}'. "
            f"Pull it first with:  ollama pull {model_tag}"
        )
    response.raise_for_status()

    return (response.json().get("message") or {}).get("content") or ""


# ── Helper: Ollama model capabilities ─────────────────────────────────────

def _ollama_model_thinks(model_tag: str) -> bool:
    """Return True if the local Ollama model supports thinking mode."""
    import os

    import requests

    base = os.getenv("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    try:
        resp = requests.post(
            f"{base}/api/show", json={"model": model_tag}, timeout=10
        )
        resp.raise_for_status()
        return "thinking" in (resp.json().get("capabilities") or [])
    except Exception as e:
        logger.warning("Could not query Ollama capabilities for %s: %s",
                       model_tag, e)
        return False


# ── Helper: robust JSON extraction from LLM text ──────────────────────────

def _parse_vlm_json(raw: str) -> dict | None:
    """Extract the JSON object from possibly fenced or prefixed VLM output."""
    parsed = parse_llm_json(raw)
    return parsed if isinstance(parsed, dict) else None
