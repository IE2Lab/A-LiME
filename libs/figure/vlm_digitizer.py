"""
VLM-based graph digitizer — extracts data from scientific plots using
a Vision-Language Model instead of traditional CV + OCR.

Uses ``litellm`` as a unified API layer so you can choose any
vision-capable model provider (OpenAI, Gemini, Anthropic, etc.) by
simply passing a different ``vlm_model`` string.

This module is a drop-in alternative to ``graph_digitizer.py`` (MatGD)
and returns a compatible dict structure so the rest of the A-LiME
pipeline can consume either output identically.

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
from pathlib import Path
from typing import Any

from libs.monitor import report_issue

logger = logging.getLogger(__name__)

# ── Default VLM extraction prompt ──────────────────────────────────────────

_EXTRACTION_PROMPT = """\
You are a scientific data extraction assistant specialising in reading \
quantitative data from scientific graphs and charts.

Analyse the image of a scientific figure provided below and extract ALL \
data series visible in the plot. Also, extract any contextual metadata \
such as cycling conditions and electrolyte details from the image and caption.

{caption_block}

**Instructions**:
1. Identify every distinct data series in the plot (different markers, \
   colours, line styles, or legend entries).
2. For each data series, extract every data point you can resolve from \
   the plotted positions.
3. Use the axis tick marks and gridlines as reference. Interpolate \
   between neighbouring ticks for points that fall between labels.
4. Do NOT snap values to "nice numbers" (multiples of 5, 10, 50, etc.) \
   unless the point clearly lies exactly on such a value.
5. Report axis labels and units exactly as shown on the axes.
6. Extract contextual metadata. Check the legend, text within the plot, \
   and the caption for cycling conditions (C-rate, voltage range, temperature) \
   and electrolyte details (solvents, salts, additives with their amounts/concentrations).

**Output format** — return valid JSON and nothing else:
{{
  "metadata": {{
    "cycling_conditions": {{
      "C_rate": "<number or string>",
      "voltage_range": "<string>",
      "temperature": "<string>"
    }},
    "electrolyte_details": {{
      "solvents": [{{"name": "<string>", "amount": "<string>"}}],
      "salts": [{{"name": "<string>", "concentration": "<string>"}}],
      "additives": [{{"name": "<string>", "amount": "<string>"}}]
    }}
  }},
  "axes": {{
    "x_label": "<x-axis label as shown>",
    "x_unit": "<x-axis unit or empty string>",
    "y_label": "<y-axis label as shown>",
    "y_unit": "<y-axis unit or empty string>"
  }},
  "series": [
    {{
      "label": "<legend label or descriptive name>",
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
{{"metadata": {{}}, "axes": {{}}, "series": [], "warnings": ["No extractable data found"]}}
"""


def digitize_figure_vlm(
    image_path: str | Path,
    output_dir: str | Path,
    vlm_model: str = "openai/gpt-4o",
    caption_text: str = "",
    max_image_side: int = 1600,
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
    max_image_side : int
        Resize images with a side larger than this before encoding
        (to stay within model token/pixel limits).

    Returns
    -------
    dict or None
        A dict with keys ``axes``, ``series``, ``warnings``, and
        ``method`` (always ``"vlm"``), or ``None`` if extraction fails.
    """
    image_path = Path(image_path)
    output_dir = Path(output_dir)

    if not image_path.exists():
        logger.warning("Image file does not exist: %s", image_path)
        return None

    # ── Lazy-import litellm ────────────────────────────────────────────
    try:
        import litellm
        litellm.drop_params = True
    except ImportError:
        logger.error(
            "litellm is not installed.  "
            "Run:  pip install litellm"
        )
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

    prompt_text = _EXTRACTION_PROMPT.format(caption_block=caption_block)

    # ── Ollama-specific adjustments ────────────────────────────────────
    completion_kwargs: dict[str, Any] = {}
    if vlm_model.startswith(("ollama/", "ollama_chat/")):
        tag = vlm_model.split("/", 1)[1]
        # litellm's legacy "ollama/" provider goes through /api/generate,
        # which stalls on multimodal chat; /api/chat handles it correctly.
        vlm_model = f"ollama_chat/{tag}"
        if _ollama_model_thinks(tag):
            # Local thinking models reason unboundedly on this prompt and
            # time out unless thinking is switched off.
            completion_kwargs["think"] = False
        # Cap generation: small local models can fall into endless
        # repetition loops and otherwise never return.
        completion_kwargs["max_tokens"] = 8192

    # ── Call the VLM ───────────────────────────────────────────────────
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
            **completion_kwargs,
        )
        raw_text = response.choices[0].message.content.strip()
    except Exception as e:
        logger.error("VLM call failed for %s: %s", image_path, e)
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

    # Ensure expected top-level keys exist with sensible defaults
    metadata = parsed.get("metadata", {})
    
    # ── Fetch SMILES for extracted chemicals ───────────────────────────
    try:
        from SMILES.get_smiles import Get_smiles
        ed = metadata.get("electrolyte_details", {})
        names_to_lookup = []
        for cat in ["solvents", "salts", "additives"]:
            for item in ed.get(cat, []):
                if isinstance(item, dict) and item.get("name"):
                    names_to_lookup.append(item["name"])

        if names_to_lookup:
            smiles_helper = Get_smiles(names_to_lookup)
            smiles_dict = smiles_helper.smiles_dict
            for cat in ["solvents", "salts", "additives"]:
                for item in ed.get(cat, []):
                    if isinstance(item, dict) and item.get("name"):
                        item["SMILES"] = smiles_dict.get(item["name"])
            if smiles_helper.none_smiles_list:
                logger.warning(
                    "%d of %d chemical name(s) in %s have no SMILES: %s",
                    len(smiles_helper.none_smiles_list), len(names_to_lookup),
                    image_path.name, ", ".join(smiles_helper.none_smiles_list),
                )
    except Exception as e:
        logger.warning("Could not fetch SMILES for electrolyte details: %s", e)
        report_issue(
            "smiles_lookup_unavailable",
            f"SMILES lookup step failed for {image_path.name}: {e}",
            details={"figure": image_path.name, "error": str(e)},
        )

    result: dict[str, Any] = {
        "metadata": metadata,
        "axes": parsed.get("axes", {}),
        "series": parsed.get("series", []),
        "warnings": parsed.get("warnings", []),
        "method": "vlm",
        "model": vlm_model,
    }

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
    """Try to extract a JSON dict from potentially messy VLM output."""

    # 1. Direct parse
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # 2. Strip markdown code fences
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        # Remove opening fence (with optional language tag)
        first_newline = cleaned.index("\n") if "\n" in cleaned else len(cleaned)
        cleaned = cleaned[first_newline + 1:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # 3. Brace search — find the outermost { ... }
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            pass

    return None
