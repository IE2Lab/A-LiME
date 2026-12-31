"""
VLM-based graph digitizer — extracts data from scientific plots using
a Vision-Language Model instead of traditional CV + OCR.

Uses ``litellm`` as a unified API layer so you can choose any
vision-capable model provider (OpenAI, Gemini, Anthropic, etc.) by
simply passing a different ``vlm_model`` string. Ollama
(``ollama/...``), OpenRouter (``openrouter/<vendor>/<model>``) and the
Claude Code CLI (``claude-code``) are called directly instead.

This module is the VLM alternative to ``graph_digitizer.py`` (MatGD).
Its result follows the per-series schema (``schema_version`` 8): every
series carries the battery chemistry, cell components, electrolyte, cell
design and measurement conditions it was recorded under, resolved against a
figure-level ``shared`` block, so curves in one panel that differ by
electrode, electrolyte or condition stay distinguishable. Names are
canonicalised via ``libs.figure.component_names``.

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
from copy import deepcopy
import json
import logging
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from libs.figure.cell_design import (
    CELL_DESIGN_JSON, CELL_DESIGN_RULES, DESIGN_KEYS, VALUE_SOURCES, apply_condition_defaults,
    drop_borrowed_design, empty_cell_design, is_bulk_measurement, normalize_cell_design, resolve_cell_design,
)
from libs.figure.component_names import (
    BATTERY_CHEMISTRIES, CONDITION_PARSERS, normalize_chemistry, normalize_component,
    parse_quantity, reconcile_chemistry_with_anode, split_leading_concentration,
)
from libs.figure.conductivity import CONDUCTIVITY_RULES, label_figure
from libs.figure.property_names import (
    PROPERTY_FOMS, X_QUANTITIES, method_of, normalize_property_fom, normalize_x_quantity,
    statistic_of,
)
from libs.llm import parse_llm_json, repair_truncated_json
from libs.llm.client import DEFAULT_OLLAMA_NUM_CTX, DEFAULT_OLLAMA_NUM_PREDICT, ollama_model_info, ollama_thinking_level, post_ollama_chat
from libs.monitor import report_issue
from libs.figure.electrodes import ELECTRODE_RULES, normalize_electrode
from libs.figure.categorical import CATEGORY_FIELDS, expand_series

logger = logging.getLogger(__name__)

# ── Default VLM extraction prompt ──────────────────────────────────────────

from libs.formulations import FORMULATION_RULES

_EXTRACTION_PROMPT = FORMULATION_RULES + ELECTRODE_RULES + """\
You are a scientific data extraction assistant specialising in reading \
quantitative data from scientific graphs and charts.

Analyse the image of a scientific figure provided below and extract ALL \
data series visible in the plot, together with the battery chemistry, cell \
components, electrolyte and measurement conditions that apply to EACH \
series individually. Use the image, the caption, and the related paper \
text (including any "Electrolyte composition statements" block).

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
4. Report each panel's axis labels and units exactly as shown. On a \
   logarithmic axis (ticks such as 10⁻¹, 10⁰, 10¹ or 0.1, 1, 10) report the \
   plotted value itself, never its exponent: a point on the 10¹ tick is 10, \
   and one a third of the way from 10⁰ to 10¹ is about 2.2 (interpolate in \
   log space between ticks).
5. For each series, record the battery chemistry, the cell components \
   (electrodes, binder, separator, current collector), the electrolyte it \
   was measured in, and the conditions it was measured under. Curves in \
   one panel usually differ by exactly one of these things (a different \
   cathode, salt, solvent, concentration, temperature, rate or voltage \
   window) — that difference is what the per-series fields must capture.
6. Dual y-axis panels: a panel with a second y-axis on the RIGHT side \
   (e.g. capacity on the left, Coulombic efficiency in % on the right) \
   plots TWO curves for every legend entry. Extract BOTH as separate \
   series with the same "label": one with "y_axis": "left" whose y values \
   are read against the left-axis ticks, and one with "y_axis": "right" \
   whose y values are read against the right-axis ticks. The right-axis \
   curve is usually drawn with hollow markers or a lighter shade of the \
   same colour, often as a flat band near the top of the plot. Never skip \
   the right-axis curves: a dual-axis panel with only left-axis series is \
   an incomplete answer.

**Shared vs per-series information**:
- Anything identical for EVERY series in the figure goes in "shared" and \
  is left EMPTY in the individual series (empty lists / null). It will be \
  inherited by every series.
- Anything that differs between series goes in that series' own block. A \
  per-series value always overrides the shared one.

**Categorical x-axes (sample/material/formulation comparisons)**:
- Set x_quantity to "category". Every point has "x": "<exact category label>",
  "x_category": "<exact category label>", and "x_index": <plot position>.
  The index preserves display order only; never use it as a measured quantity.
- Add a "sample" object to EACH categorical point with its battery_chemistry,
  cell_components, electrolyte, conditions and cell_design, using the same
  structures as a series. Include the COMPLETE electrolyte for that sample,
  including common solvents and salts. Never list alternative diluents as
  ingredients of one mixture. Keep unstated concentrations and ratios null.
- Use the same "sample_ref" for the same sample on both y axes. Labels and
  sample references are local to this figure, not universal chemical IDs.
- Shared metadata must apply to every sample, not merely every plotted curve.
- Numeric axes (temperature, concentration, cycle number, etc.) retain numeric x.

**Solubility plots** (property_fom "solubility"): list the dissolved salt \
under "salts" with concentration null (the y value is its concentration) \
and every solvent under "solvents". When the x-axis is the share of one \
solvent in a two-solvent blend ("Molar % of DME in solvent"), use \
x_quantity "composition", leave both solvent amounts null and copy the \
x-axis label exactly: each point's blend is computed from it.

**Battery chemistry** — "battery_chemistry" is a list of strings chosen \
ONLY from this vocabulary (use "other" if none fits; never invent a name):
{chemistry_vocab}

**Cell component naming** — each component is {{"name": ..., "form": ...}}:
- "name" is the bare material identity: an element symbol, a formula, or \
  the standard abbreviation. "Ni" not "Ni-foam"; "Li" not "Li metal foil"; \
  "NCM811" not "LiNi0.8Co0.1Mn0.1O2 cathode"; "PVDF" not "PVDF binder"; \
  "Celgard" not "Celgard 2400 separator". No role words (cathode, anode, \
  electrode, binder, separator) and no morphology in the name.
- "form" holds the morphology if stated: foam, foil, mesh, powder, film, \
  sheet, disk, chip, plate, membrane, cloth, paper, fiber ... else null.
- Electrode active materials, binders, conductive carbon, separators, \
  current collectors and counter/reference electrodes are components, \
  NEVER electrolyte entries. A series whose legend entry is an electrode \
  material (e.g. "PPC-600") gets that material as its cathode/anode AND \
  still gets an "electrolyte" block describing the electrolyte it was \
  tested in. Use "other" for a component whose role you cannot tell.

**Electrolyte amounts — read the paper text, do not leave these null**:
- Solvent ratios, salt concentrations and additive amounts are almost \
  always stated in the paper (experimental section, caption, or the \
  "Electrolyte composition statements" block). Look there when the \
  legend omits them.
- Every amount is a NUMBER plus a separate "unit" string.
- Solvent mixtures: give each solvent its own share of the ratio with the \
  ratio type as the unit. "EC/DMC (1:1 v/v)" -> EC amount 1 unit "v:v", \
  DMC amount 1 unit "v:v". "EC:DEC:EMC = 3:5:2 by weight" -> 3, 5, 2 with \
  unit "w:w". A single solvent has amount 1 and unit "v:v".
- Salt concentration: number + unit, e.g. 1 "M" (molar), 4 "m" (molal), \
  20 "wt%". "1 M LiPF6" -> name "LiPF6", concentration 1, unit "M" — the \
  number never stays inside the name.
- Additives: number + unit, e.g. 2 "wt%", 5 "vol%".
- Fillers: the inorganic phase dispersed in a polymer electrolyte (LLZO, \
  LLZTO, Al2O3, SiO2, LATP in PEO/PAN/PVDF), with its content as number + \
  unit, e.g. 20 "wt%", 12.6 "vol%". A polymer host (PEO, PVDF, PAN) is a \
  SOLVENT, its lithium salt a SALT, the ceramic a FILLER.
- Copy solvent/salt/additive/filler names exactly as printed (e.g. "PC", \
  "DMC", "LiPF6", "EMIMBF4", "LLZO"), without commentary.
- Use null only when the paper genuinely does not state the value.

**What each panel plots** — so nobody has to guess it from the axis text:
- "property_fom": the measured property / figure of merit on the y-axis, \
  as a list chosen ONLY from the PROPERTY vocabulary (a dual-axis panel \
  such as capacity + Coulombic efficiency lists both; use "other" if \
  none fits, never invent a name):
  {fom_vocab}
""" + CONDUCTIVITY_RULES + """\
- Each series' own "property_fom" is the ONE entry its y-axis shows: on a \
  capacity + Coulombic efficiency panel the left-axis series get \
  ["discharge_capacity"] (or whichever capacity it is) and the right-axis \
  series get ["coulombic_efficiency"].
- "x_quantity": what the x-axis varies, chosen ONLY from the X-AXIS \
  vocabulary: {xq_vocab}

**Values printed on the plot** — numbers written INSIDE a panel that report \
a measured value of a series or sample, rather than reading a curve: inset \
lists such as "99.44 / 99.52 / 99.48" coloured like the legend entries, \
annotations such as "avg. Li CE = 99.55%" or an overlined "Li CE = 99.49%" \
next to a curve, or a fitted value written beside a line. Put EACH of them \
in "annotated_values", even when the panel's axes plot something else \
(a voltage profile whose inset lists Coulombic efficiencies):
- "label": the legend entry or category it belongs to, copied exactly; \
match a coloured number to the legend entry of the same colour.
- "panel", "property_fom" (from the PROPERTY vocabulary — what the number \
measures, NOT what the panel's axes show), "property_as_stated" (the printed \
wording, or the caption's name for it), "value" (a JSON number), \
"value_as_stated" (exactly as printed), "unit" ("%" for a percentage even \
when only the number is printed and the caption says it is a percentage).
- "statistic": "average" for an averaged value (an overline or "avg"/"mean" \
marks one, or the caption says it is the average), "median", else null.
- "method": how it was measured when the caption or paper says so (e.g. \
"modified Aurbach method"), else null.
- Do NOT list a bar's printed value here when the bar itself is already a \
data point, nor axis tick labels, panel letters or legend text.

**Other field format rules**:
- Every field is a bare value: NO parenthetical explanations, NO \
  qualifiers, NO sentences copied from the caption. \
  Wrong: "0.5 C (for cycling performance and rate capability)". Right: 0.5
- "label": the legend text for the series WITHOUT any panel reference \
  (the panel goes in "panel"). Wrong: "KOH (Panel A)". Right: "KOH".
- Every measurement condition is {{"value": ..., "unit": ...}} — the unit \
  is never written inside the value:
  - "C_rate": {{"value": 0.5, "unit": "C"}} or {{"value": [1, 2, 5], "unit": "C"}}
  - "current_density": {{"value": 1, "unit": "A/g"}} or {{"value": 0.5, "unit": "mA/cm2"}}
  - "voltage_range": {{"value": [<low>, <high>], "unit": "V"}}, e.g. \
    {{"value": [2.0, 4.3], "unit": "V"}}; a single cut-off voltage is a \
    one-element list, {{"value": [3.0], "unit": "V"}}.
  - "temperature": {{"value": 25, "unit": "°C"}} (unit "°C" or "K"); room \
    temperature is {{"value": 25, "unit": "°C"}}.
- Use null for anything not clearly stated; never write "Not specified". \
  A temperature that the paper does not state is left null (the pipeline \
  records it as room temperature itself).

""" + CELL_DESIGN_RULES + """
**Output format** — return valid JSON and nothing else. Write it COMPACT, \
on a single line with no indentation or line breaks: long series with many \
data points must fit in the response, and pretty-printing wastes that room. \
The layout below is indented only for readability:
{{
  "shared": {{
    "battery_chemistry": ["<vocabulary entry>", ...],
    "cell_components": {{
      "cathode": {{"name": "<string>", "form": "<string or null>"}} or null,
      "anode": {{"name": "<string>", "form": "<string or null>"}} or null,
      "binder": {{"name": "<string>", "form": null}} or null,
      "separator": {{"name": "<string>", "form": "<string or null>"}} or null,
      "current_collector": {{"name": "<string>", "form": "<string or null>"}} or null,
      "counter_or_reference_electrode": {{"name": "<string>", "form": "<string or null>"}} or null,
      "other": [{{"name": "<string>", "form": "<string or null>"}}, ...]
    }},
    "electrolyte": {{
      "solvents": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}],
      "salts": [{{"name": "<string>", "concentration": <number or null>, "unit": "<string or null>"}}],
      "additives": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}],
      "fillers": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}]
    }},
    "conditions": {{
      "C_rate": {{"value": <number or list>, "unit": "C"}} or null,
      "current_density": {{"value": <number>, "unit": "<string>"}} or null,
      "voltage_range": {{"value": [<number>, <number>], "unit": "V"}} or null,
      "temperature": {{"value": <number>, "unit": "°C"}} or null
    }},
    """ + CELL_DESIGN_JSON + """
  }},
  "panels": {{
    "<panel key>": {{
      "description": "<what this panel plots, a few words>",
      "property_fom": ["<PROPERTY vocabulary entry>", ...],
      "x_quantity": "<X-AXIS vocabulary entry>",
      "x_label": "<x-axis label as shown>",
      "x_unit": "<x-axis unit or empty string>",
      "y_label": "<left y-axis label as shown>",
      "y_unit": "<left y-axis unit or empty string>",
      "y2_label": "<right y-axis label as shown, or null if there is none>",
      "y2_unit": "<right y-axis unit, or null if there is none>"
    }},
    ...
  }},
  "series": [
    {{
      "label": "<legend label, no panel reference>",
      "panel": "<panel key>",
      "y_axis": "left" or "right",
      "property_fom": ["<the PROPERTY vocabulary entry of this series' y-axis>"],
      "battery_chemistry": ["<vocabulary entry>", ...],
      "cell_components": {{ <same keys as shared.cell_components; null / [] when inherited> }},
      "electrolyte": {{ <same shape as shared.electrolyte; empty lists when inherited> }},
      "conditions": {{ <same keys as shared.conditions; null when inherited> }},
      "cell_design": {{ <same keys as shared.cell_design; null when inherited> }},
      "data_points": [
        {{"x": <number or category label>, "y": <number>}},
        ...
      ]
    }},
    ...
  ],
  "annotated_values": [
    {{"label": "<legend entry or category>", "panel": "<panel key>",
      "property_fom": "<PROPERTY vocabulary entry>", "property_as_stated": "<printed wording>",
      "value": <number>, "value_as_stated": "<as printed>", "unit": "<string>",
      "cycle_number": <200 for "78.9% 200th" or "after 200 cycles", else null>,
      "statistic": "average" or "median" or null, "method": "<string or null>"}},
    ...
  ],
  "warnings": ["<any extraction caveats>"]
}}

If no numeric data is extractable from the image, return:
{{"shared": {{}}, "panels": {{}}, "series": [], "warnings": ["No extractable data found"]}}
"""

# Appended to the prompt when only some panels are wanted. A composite figure
# can hold a dozen panels with hundreds of points each; transcribing all of
# them overruns the output limit and loses the one panel that was asked for.
_PANEL_SCOPE = """
**Scope of this request** — overrides "ALL data series" and "every panel" above:
- Extract ONLY panel(s) {panels}. List only those under "panels" and only \
  their curves under "series". Do not transcribe any other panel, and do not \
  mention the panels you leave out in "warnings".
"""

_CROP_NOTE = """
The image is a crop of the figure the caption describes, around panel(s) \
{panels}. Parts of neighbouring panels may show at its edges: ignore them.
"""

_POINT_CAP = """
**Point limit** — overrides "every data point" above:
- Give at most {cap} data points per series. A series with no more points \
  than that is extracted in full. From a longer one, pick points spread evenly \
  along the x-axis, always including the first, the last, and any abrupt \
  change, read from the plotted positions as usual.
"""


def parse_panel_labels(labels) -> list[str] | None:
    """Panel letters named by CaptionMiner labels, or ``None`` for the whole figure.

    ``["a", "(b)", "c-e", "f, g"]`` gives ``a`` to ``g``. A label that names
    no letter ("", "main") means the figure is not divided, so no limit.
    """
    letters: list[str] = []
    for label in labels:
        parts = re.split(r"\s*(?:,|;|&|/|\band\b)\s*", str(label).strip().lower())
        for part in parts:
            match = re.fullmatch(r"\(?([a-z])\)?(?:\s*[-\u2013]\s*\(?([a-z])\)?)?", part)
            if not match:
                return None
            first, last = match.group(1), match.group(2) or match.group(1)
            letters += [chr(c) for c in range(ord(first), ord(last) + 1)]
    return list(dict.fromkeys(letters)) or None


def _limit_to_panels(parsed: dict, wanted: list[str]) -> None:
    """Drop panels outside ``wanted`` from a raw response, in place.

    When nothing would be left (a panel key such as "main" that cannot be
    matched) the response is kept as it is and says so.
    """
    def panel_of(series):
        label = series.get("label")
        suffix = _PANEL_SUFFIX_RE.search(label) if isinstance(label, str) else None
        panel = series.get("panel") or (suffix.group(1) if suffix else "")
        return re.sub(r"^panel\s+", "", str(panel).strip().lower()).strip("() ")

    series = [s for s in parsed.get("series") or [] if isinstance(s, dict)]
    kept = [s for s in series if panel_of(s) in wanted]
    annotated = parsed.get("annotated_values")
    if isinstance(annotated, list):
        # A printed value with no panel named stays: in a crop it is the crop's.
        parsed["annotated_values"] = [a for a in annotated if isinstance(a, dict)
                                      and (not a.get("panel") or panel_of(a) in wanted)]
    if not series or len(kept) == len(series):
        return
    warnings = parsed.get("warnings")
    if not isinstance(warnings, list):
        warnings = parsed["warnings"] = [str(warnings)] if warnings else []
    names = ", ".join(wanted)
    if not kept:
        warnings.append(f"Panel(s) {names} were requested but no series is labelled with them; "
                        "everything returned was kept")
        return
    parsed["series"] = kept
    if isinstance(parsed.get("panels"), dict):
        parsed["panels"] = {k: v for k, v in parsed["panels"].items()
                            if panel_of({"panel": k}) in wanted}
    warnings.append(f"{len(series) - len(kept)} series outside the requested panel(s) {names} were dropped")


def _name_cropped_panel(parsed: dict, letter: str) -> None:
    """Give the one panel of a crop its letter when the model called it "main"."""
    panels = parsed.get("panels")
    keys = list(panels) if isinstance(panels, dict) else []
    series = [s for s in parsed.get("series") or [] if isinstance(s, dict)]
    named = {str(s.get("panel") or "").strip().lower() for s in series}
    if len(keys) <= 1 and named <= {"", "main", "none"}:
        if keys:
            parsed["panels"] = {letter: panels[keys[0]]}
        for s in series:
            s["panel"] = letter
        for a in parsed.get("annotated_values") or []:
            if isinstance(a, dict) and str(a.get("panel") or "").strip().lower() in {"", "main", "none"}:
                a["panel"] = letter


# Extra margin around a model-drawn panel box, as fractions of the box's own
# width/height: (left, top, right, bottom). Models tend to box just the plot
# frame, leaving out the tick labels and axis titles on the left, right (a
# dual-axis panel's second y-axis) and bottom. Neighbouring panels showing at
# the edges are covered by _CROP_NOTE.
AXIS_TEXT_PAD = (0.15, 0.03, 0.15, 0.12)


def _pad_for_axis_text(box, image_path) -> tuple[int, int, int, int]:
    """Widen a model's panel box so the crop keeps its axis text."""
    from PIL import Image

    with Image.open(image_path) as img:
        width, height = img.size
    left, top, right, bottom = box
    w, h = right - left, bottom - top
    pl, pt, pr, pb = AXIS_TEXT_PAD
    return (max(0, left - int(pl * w)), max(0, top - int(pt * h)),
            min(width, right + int(pr * w)), min(height, bottom + int(pb * h)))


def _merge_crops(results: list[dict]) -> dict:
    """One figure result out of the results of its separately read panels.

    Every series already carries its own full metadata, so only what all
    crops agree on stays in ``shared``, and ``inherited`` no longer names
    fields that are not.
    """
    merged = deepcopy(results[0])
    if len(results) == 1:
        return merged
    for other in results[1:]:
        merged["panels"].update(deepcopy(other["panels"]))
        merged["series"] += deepcopy(other["series"])
        merged["warnings"] += [w for w in other["warnings"] if w not in merged["warnings"]]
    shared = merged["shared"]
    blocks = [r["shared"] for r in results[1:]]
    dropped = set()
    if any(b["battery_chemistry"] != shared["battery_chemistry"] for b in blocks):
        shared["battery_chemistry"], shared["battery_chemistry_as_stated"] = [], []
        dropped.add("battery_chemistry")
    for part in ("cell_components", "electrolyte", "conditions", "cell_design"):
        for key, value in shared[part].items():
            if any(b[part].get(key) != value for b in blocks):
                shared[part][key] = [] if isinstance(value, list) else None
                dropped.add(key)
    for series in merged["series"]:
        if isinstance(series.get("inherited"), list):
            series["inherited"] = [name for name in series["inherited"]
                                   if name.split(".")[0] not in dropped]
    return merged


@dataclass(frozen=True)
class OllamaVisionOptions:
    """Fixed generation settings for a controlled extraction run."""

    think: str
    seed: int
    num_ctx: int
    num_predict: int
    temperature: float = 0.1


def digitize_figure_vlm(
    image_path: str | Path,
    output_dir: str | Path,
    vlm_model: str = "openai/gpt-4o",
    caption_text: str = "",
    context_text: str = "",
    max_image_side: int = 1600,
    max_context_chars: int = 6000,
    recover_right_axis: bool = True,
    target_panels: list[str] | None = None,
    max_points: int | None = None,
    panel_inventory: bool = False,
    cycling_only: bool = False,
    calibrated: bool = False,
    ollama_options: OllamaVisionOptions | None = None,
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
        ``http://localhost:11434``), or any OpenRouter vision model
        such as ``"openrouter/google/gemini-2.5-flash"`` (``OPENROUTER_API_KEY``).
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
    recover_right_axis : bool
        When a dual y-axis panel (capacity + Coulombic efficiency) comes back
        with only its left-axis curves, ask the model once more for just the
        right-axis ones. Costs one extra VLM call for such figures only.
    target_panels : list of str, optional
        Panel letters to extract (see ``parse_panel_labels``). ``None``
        extracts the whole figure. Panels that can be located (see
        ``libs.figure.panels``) are cropped and read one per call; the rest
        are read from the whole figure. ``A_LIME_PANEL_CROP=off`` disables
        cropping.
    max_points : int, optional
        Ask for at most this many points per series. ``None`` sets no limit.
    ollama_options : OllamaVisionOptions, optional
        Apply the supplied settings to every Ollama call, including retries.
        Server errors propagate so a failed experiment can be resumed.

    Returns
    -------
    dict or None
        The per-series result (``schema_version`` 8): ``shared`` (chemistry,
        cell components, electrolyte and conditions common to every curve),
        ``panels`` (axes, ``property_fom`` and ``x_quantity`` per sub-plot),
        ``series`` (each with its own resolved
        ``battery_chemistry``, ``cell_components``, ``electrolyte``,
        ``conditions``, ``inherited`` list and ``data_points``), ``warnings``,
        ``method`` and ``model`` — or ``None`` if the call or JSON parsing
        fails. See ``normalize_vlm_result``.
    """
    image_path = Path(image_path)
    output_dir = Path(output_dir)

    if not image_path.exists():
        logger.warning("Image file does not exist: %s", image_path)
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
        caption_block=caption_block,
        context_block=context_block,
        chemistry_vocab=", ".join(BATTERY_CHEMISTRIES),
        fom_vocab=", ".join(PROPERTY_FOMS),
        xq_vocab=", ".join(X_QUANTITIES),
    )
    wanted = [str(p).strip().lower() for p in target_panels or []]
    point_cap = _POINT_CAP.format(cap=max_points) if max_points else ""
    vlm_model = normalize_vlm_model(vlm_model)

    from .panel_inventory import inventory, inventory_prompt, series_key
    panel_inventory = panel_inventory or calibrated
    plan = inventory(image_path, caption_text, vlm_model, wanted, cycling_only, ollama_options) if panel_inventory else {}
    if panel_inventory and not wanted:
        from .panels import caption_letters
        wanted = list(plan) or caption_letters(caption_text) or ["main"]

    def read(panels: list[str], region=None, entries=()) -> dict[str, Any] | None:
        """One call for ``panels``, on their crop or on the whole figure."""
        encoded = encode_image_b64(image_path, max_image_side=0 if region and panel_inventory else max_image_side, region=region)
        if encoded is None:
            return None
        b64_image, mime_type = encoded
        prompt = prompt_text
        if panels:
            prompt += _PANEL_SCOPE.format(panels=", ".join(panels))
        if region:
            prompt += _CROP_NOTE.format(panels=", ".join(panels))
        prompt += point_cap + inventory_prompt(entries)
        if panel_inventory:
            prompt += ("\nRead all distinguishable markers. For crowded traces include both endpoints, "
                       "both sides of rate changes, sharp drops and the onset of failure. "
                       "For each numeric point give source=visual_reading or interpolated. "
                       "Do not manufacture intermediate cycles. Copy the plotted unit and charge/discharge "
                       "wording from the axis and legend; leave direction unknown when unstated.")
        label = f"{image_path} ({', '.join(panels)})" if region else str(image_path)

        raw_text = call_vlm(vlm_model, prompt, b64_image, mime_type=mime_type, label=label,
                            ollama_options=ollama_options)
        if not raw_text:
            return None
        parsed = _parse_vlm_json(raw_text)
        if parsed is None:
            logger.error(
                "Could not parse VLM JSON response for %s (%d chars). "
                "First 300 chars: %s ... last 200 chars: %s",
                label, len(raw_text), raw_text[:300], raw_text[-200:],
            )
            return None
        # One panel asked for and an undivided answer: the plot read is that
        # panel. A single-plot figure the classifier calls "a" otherwise comes
        # back as "main" and every series is dropped as outside panel a.
        if len(panels) == 1:
            _name_cropped_panel(parsed, panels[0])
        if panels:
            _limit_to_panels(parsed, panels)

        # ── Normalise into the per-series schema ───────────────────────
        result = normalize_vlm_result(parsed, caption_text or "")
        if panel_inventory:
            result["series"] = [s for s in result["series"] if
                                str(s.get("panel") or "main").lower().removeprefix("panel ").strip(" ()") in panels]
        missing = panels_missing_right_axis(result) if recover_right_axis else []
        if missing:
            added = _recover_right_axis(vlm_model, parsed, result, missing, b64_image,
                                        mime_type, caption_block, label, point_cap=point_cap, ollama_options=ollama_options)
            if added:
                result = normalize_vlm_result(parsed, caption_text or "")
                result["warnings"].append(
                    f"{added} right-axis series of dual y-axis panel(s) {', '.join(missing)} "
                    "recovered by a follow-up VLM call")
        return result

    # ── Call the VLM: once per located panel, once for whatever is left ─
    regions: dict[str, Any] = {}
    use_crops = os.getenv("A_LIME_PANEL_CROP", "on").strip().lower() not in ("off", "0", "false")
    own_regions: set[str] = set()
    if wanted and use_crops:
        from libs.figure.panels import caption_letters, locate_panels
        letters = caption_letters(caption_text)
        located_all = locate_panels(image_path, caption_text, list(dict.fromkeys(letters + wanted)))
        regions = {p: located_all[p] for p in wanted if p in located_all}
        # With every printed letter found, a region no other panel shares is
        # that panel and nothing else, whatever the model's box says.
        if letters and set(letters) <= set(located_all):
            boxes = list(located_all.values())
            own_regions = {p for p, r in located_all.items() if boxes.count(r) == 1}
    if panel_inventory:
        shared_regions = {r for r in regions.values() if list(regions.values()).count(r) > 1}
        for panel, item in plan.items():
            candidate, located = item["region"], regions.get(panel)
            # "main" is an undivided figure: the whole image is the panel, and
            # the model's box is often just the plot frame, so cropping to it
            # cuts off the tick labels and axis titles the readings depend on.
            if candidate and use_crops and panel != "main":
                area = (candidate[2] - candidate[0]) * (candidate[3] - candidate[1])
                if (not located or located in shared_regions or (panel not in own_regions and
                        (located[2]-located[0])*(located[3]-located[1]) > 2 * area)):
                    regions[panel] = _pad_for_axis_text(candidate, image_path)
        requests = [([p], regions.get(p)) for p in wanted]
    else:
        requests = [([p for p in wanted if regions.get(p) == r], r) for r in dict.fromkeys(regions.values())]
        rest = [p for p in wanted if p not in regions]
        if rest or not wanted:
            requests.append((rest, None))

    results, failed = [], []
    for panels, region in requests:
        entries = plan.get(panels[0], {}).get("series", []) if panel_inventory else []
        part = read(panels, region, entries)
        if panel_inventory:
            seen = {series_key(s) for s in (part or {}).get("series", []) if s.get("data_points") and not s.get("annotation")}
            missing = [e for e in entries if series_key(e) not in seen]
            truncated = TRUNCATED_WARNING in (part or {}).get("warnings", [])
            if truncated and entries and part and part["series"]:
                last = series_key(part["series"][-1])
                missing += [e for e in entries if series_key(e) == last and e not in missing]
            retries = [[e] for e in missing]
            if not retries and (not seen or truncated):
                retries = [entries]
            for batch in retries:
                extra = read(panels, region, batch)
                if not extra or not extra["series"]:
                    continue
                if part is None:
                    part = extra
                    continue
                requested = {series_key(e) for e in batch}
                replacements = [s for s in extra["series"] if s.get("data_points") and not s.get("annotation") and
                                (not requested or series_key(s) in requested)]
                keys = {series_key(s) for s in replacements}
                part["series"] = [s for s in part["series"] if s.get("annotation") or series_key(s) not in keys] + replacements
                # A retry may read printed values the first answer missed.
                known = {(_loose_key(s["label"]), s["data_points"][0].get("y")) for s in part["series"] if s.get("annotation")}
                part["series"] += [s for s in extra["series"] if s.get("annotation")
                                   and (_loose_key(s["label"]), s["data_points"][0].get("y")) not in known]
                part["panels"].update(extra["panels"])
            if part:
                seen = {series_key(s) for s in part["series"] if s.get("data_points") and not s.get("annotation")}
                absent = [series_key(e) for e in entries if series_key(e) not in seen]
                if absent or not seen:
                    part["warnings"].append(f"Panel {panels[0]} incomplete after retry: {absent or 'no readings'}")
        if part is None:
            failed += panels
        else:
            results.append(part)
    if not results:
        return None
    result = _merge_crops(results)
    if panel_inventory:
        for series in result["series"]:
            for point in series["data_points"]:
                if isinstance(point, dict):
                    point.setdefault("source", "vlm_estimate")
        result["panel_inventory"] = plan
        if not plan:
            result["warnings"].append("Panel inventory unavailable or empty; used the request or caption to locate panels")
        for panel, item in plan.items():
            extracted = {series_key(s) for s in result["series"]
                         if str(s.get("panel") or "main").lower().removeprefix("panel ").strip(" ()") == panel
                         and s.get("data_points") and not s.get("annotation")}
            item["missing_series"] = [s for s in item["series"] if series_key(s) not in extracted]
        from .cycling_axes import attribute_capacity
        attribute_capacity(result)
    if failed:
        result["warnings"].append(f"Panel(s) {', '.join(failed)} could not be read: the VLM call failed")
    if regions:
        result["panel_regions"] = {p: list(regions[p]) for p in wanted if p in regions}
    result["method"] = "vlm"
    result["model"] = vlm_model
    if max_points:
        result["max_points_per_series"] = max_points
    if calibrated:
        from .calibrated_trace import trace_figure
        result = trace_figure(image_path, result, output_dir)
    _annotate_smiles(result, image_path.name)

    # ── Write JSON to output directory ─────────────────────────────────
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = image_path.stem
    json_path = output_dir / f"{stem}_vlm.json"
    from libs.supplementary.manifest import save
    save(json_path, result)

    logger.info(
        "VLM extracted %d series from %s (model: %s)",
        len(result["series"]),
        image_path.name,
        vlm_model,
    )

    return result


# ── Shared VLM plumbing (also used by libs.table.miner) ───────────────────

def encode_image_b64(image_path, max_image_side: int = 1600, region=None) -> tuple[str, str] | None:
    """Open an image, bound its longest side, and return ``(base64, mime)``.

    ``region`` (x0, y0, x1, y1) encodes that part only, enlarged up to twice
    when it is small, so that closely set markers stay apart.

    Returns ``None`` (after logging) when the file cannot be read, so callers
    can bail out without a try/except of their own.
    """
    try:
        import io

        from PIL import Image as PILImage

        img = PILImage.open(image_path).convert("RGB")
        if region is not None:
            img = img.crop(tuple(region))
        width, height = img.size
        scale = max_image_side / max(width, height) if max_image_side else 1.0
        if region is not None:
            scale = min(scale, 2.0)
        if scale < 1 or (region is not None and scale > 1):
            img = img.resize((int(width * scale), int(height * scale)), PILImage.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return base64.b64encode(buf.getvalue()).decode("utf-8"), "image/jpeg"
    except Exception as e:
        logger.warning("Could not open/encode image %s: %s", image_path, e)
        return None


VLM_TEMPERATURE = 0.1
# litellm model ids whose provider refused VLM_TEMPERATURE this process, so
# later calls skip it instead of failing once per figure first.
_FIXED_TEMPERATURE_MODELS: set[str] = set()


def _rejects_temperature(exc: Exception) -> bool:
    """True for a provider's 400 saying the temperature value is not allowed."""
    text = str(exc).lower()
    return "temperature" in text and any(
        word in text for word in ("unsupported", "not support", "only the default", "invalid"))


def call_vlm(vlm_model: str, prompt_text: str, b64_image: str,
             mime_type: str = "image/jpeg", label: str = "",
             ollama_options: OllamaVisionOptions | None = None) -> str | None:
    """One image + prompt to a vision model; the raw text back, or ``None``.

    ``vlm_model`` is expected to have been through ``normalize_vlm_model``.
    ``claude-code`` (or ``claude-code/<model>``) sends the image through the
    local Claude Code CLI instead of an API, so no key is needed.
    ``openrouter/<vendor>/<model>`` goes to OpenRouter with
    ``OPENROUTER_API_KEY``.
    """
    from libs.llm.claude_code import complete as claude_code_complete
    from libs.llm.claude_code import is_claude_code_vlm, model_from_vlm_id
    from libs.llm.openrouter import chat as openrouter_chat
    from libs.llm.openrouter import default_max_tokens as openrouter_max_tokens
    from libs.llm.openrouter import is_openrouter_vlm

    if is_claude_code_vlm(vlm_model):
        try:
            raw_text = claude_code_complete(
                prompt_text, image_b64=b64_image, mime_type=mime_type,
                model=model_from_vlm_id(vlm_model),
                timeout=int(os.getenv("A_LIME_VLM_TIMEOUT") or 1800),
            ).strip()
        except Exception as e:
            logger.error("VLM call failed for %s: %s", label, e)
            return None
    elif vlm_model.startswith(("ollama/", "ollama_chat/")):
        # Ollama is called natively rather than through litellm: litellm's
        # ollama_chat provider does not preserve our named `think` level.
        # Going direct also means a local-only run does not need litellm.
        try:
            raw_text = _ollama_vlm_chat(
                vlm_model.split("/", 1)[1], prompt_text, b64_image, ollama_options=ollama_options
            ).strip()
        except Exception as e:
            if ollama_options is not None:
                raise
            logger.error("VLM call failed for %s: %s", label, e)
            return None
    elif is_openrouter_vlm(vlm_model):
        # Called directly (libs/llm/openrouter.py), like the text backend, so
        # the reasoning/output settings match and litellm is not needed.
        content = [{"type": "text", "text": prompt_text},
                   {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64_image}"}}]
        try:
            raw_text, finish = openrouter_chat(
                vlm_model, content, temperature=VLM_TEMPERATURE, max_tokens=openrouter_max_tokens(),
                timeout=int(os.getenv("A_LIME_VLM_TIMEOUT") or 600))
            raw_text = raw_text.strip()
        except Exception as e:
            logger.error("VLM call failed for %s: %s", label, e)
            return None
        if finish == "length":
            logger.warning("VLM response for %s hit the model's output limit and is "
                           "truncated; the JSON will be incomplete.", label)
    else:
        try:
            import litellm
            litellm.drop_params = True
        except ImportError:
            logger.error("litellm is not installed.  Run:  pip install litellm")
            return None

        request = {
            "model": vlm_model,
            "messages": [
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
            "drop_params": True,
        }
        if vlm_model not in _FIXED_TEMPERATURE_MODELS:
            request["temperature"] = VLM_TEMPERATURE
        try:
            try:
                response = litellm.completion(**request)
            except Exception as e:
                # drop_params only strips what litellm knows a model rejects, so
                # a model newer than litellm's table (one that accepts only the
                # default temperature) fails here; retry once without it.
                if "temperature" not in request or not _rejects_temperature(e):
                    raise
                logger.info("%s rejects temperature=%s; using the provider default.",
                            vlm_model, VLM_TEMPERATURE)
                _FIXED_TEMPERATURE_MODELS.add(vlm_model)
                del request["temperature"]
                response = litellm.completion(**request)
            choice = response.choices[0]
            raw_text = (choice.message.content or "").strip()
            if getattr(choice, "finish_reason", None) == "length":
                logger.warning(
                    "VLM response for %s hit the model's output limit and is "
                    "truncated; the JSON will be incomplete.", label)
        except Exception as e:
            logger.error("VLM call failed for %s: %s", label, e)
            return None

    if not raw_text:
        logger.error("VLM returned an empty response for %s", label)
        return None
    return raw_text


# ── Per-series result schema ──────────────────────────────────────────────

SCHEMA_VERSION = 8
# "fillers" is the ceramic/inorganic phase of a composite polymer electrolyte
# (LLZO in PEO, Al2O3 in PAN). Its content is the variable such studies
# sweep, so it carries an amount like a salt carries a concentration; that
# is also what lets ``cell_hash`` keep "PEO/LLZO 20 wt%" and "50 wt%" apart.
ELECTROLYTE_CATEGORIES = ("solvents", "salts", "additives", "fillers")
CONDITION_KEYS = ("C_rate", "current_density", "voltage_range", "temperature")
COMPONENT_KEYS = ("cathode", "anode", "binder", "separator", "current_collector",
                  "counter_or_reference_electrode")
_NULL_STRINGS = {"", "null", "none", "n/a", "na", "not specified", "not stated",
                 "unknown", "not given"}
_PANEL_SUFFIX_RE = re.compile(
    r"\s*[\(\[]\s*panel\s+([A-Za-z0-9]+)\s*[\)\]]\s*$", re.IGNORECASE
)
_QUANTITY_FIELD = {"solvents": "amount", "salts": "concentration", "additives": "amount",
                   "fillers": "amount"}


def empty_electrolyte() -> dict[str, list]:
    return {cat: [] for cat in ELECTROLYTE_CATEGORIES}


def empty_conditions() -> dict[str, Any]:
    return {key: None for key in CONDITION_KEYS}


def empty_components() -> dict[str, Any]:
    components: dict[str, Any] = {key: None for key in COMPONENT_KEYS}
    components["other"] = []
    return components


def _clean_value(value):
    if isinstance(value, str) and value.strip().lower() in _NULL_STRINGS:
        return None
    return value


def _normalize_item(item, category: str) -> dict | None:
    """One solvent/salt/additive entry -> {name, <amount|concentration>, unit}."""
    if isinstance(item, str):
        item = {"name": item}
    if not isinstance(item, dict):
        return None
    name = _clean_value(item.get("name"))
    if not isinstance(name, str) or not name.strip():
        return None
    field = _QUANTITY_FIELD[category]
    # Accept either key so a salt given as "amount" (or a solvent as
    # "concentration") is not dropped.
    raw_quantity = item.get(field)
    if raw_quantity is None:
        raw_quantity = item.get("concentration" if field == "amount" else "amount")
    name, embedded_value, embedded_unit = split_leading_concentration(name.strip())
    value, unit = parse_quantity(_clean_value(raw_quantity), _clean_value(item.get("unit")))
    if value is None and embedded_value is not None:
        value, unit = embedded_value, embedded_unit or unit
    entry = {"name": name, field: value, "unit": unit}
    from libs.unit.repair_state import preserve_quantity
    if (os.getenv('A_LIME_UNIT_REPAIR', 'off') != 'off' and not item.get('unit_repair')) or item.get('quantity_as_extracted'):
        entry['quantity_as_extracted'] = preserve_quantity({**item, field: raw_quantity}, field)
        if raw_quantity is None and embedded_value is not None:
            entry['quantity_as_extracted'] = {'value': embedded_value, 'unit': embedded_unit}
    if item.get('unit_repair'):
        entry['unit_repair'] = deepcopy(item['unit_repair'])
    for key in ("SMILES", "pubchem_cid", "mol_fraction", "unit_inspection"):
        if key in item:
            entry[key] = item[key]
    return entry


def _distribute_ratio(solvents: list[dict]) -> None:
    """Spread one 'a:b:c' ratio string across the solvents it describes."""
    ratios = [(i, s) for i, s in enumerate(solvents)
              if isinstance(s.get("amount"), str) and ":" in s["amount"]]
    if len(ratios) != 1:
        return
    index, holder = ratios[0]
    parts = holder["amount"].split(":")
    if len(parts) != len(solvents):
        return
    others = [s for i, s in enumerate(solvents) if i != index]
    if any(s.get("amount") is not None for s in others):
        return
    unit = holder.get("unit") or "v:v"
    for solvent, part in zip(solvents, parts):
        try:
            solvent["amount"] = float(part)
        except ValueError:
            return
        solvent["unit"] = unit
        if holder.get('quantity_as_extracted'):
            solvent['quantity_as_extracted'] = deepcopy(holder['quantity_as_extracted'])


def _apply_single_solvent_rule(electrolyte: dict) -> None:
    """A lone solvent with no stated amount is the whole solvent: 1 v:v."""
    solvents = electrolyte["solvents"]
    if len(solvents) == 1 and solvents[0].get("amount") is None:
        solvents[0]["amount"] = 1.0
        solvents[0]["unit"] = solvents[0].get("unit") or "v:v"


def _normalize_electrolyte(raw) -> dict[str, list]:
    electrolyte = empty_electrolyte()
    if isinstance(raw, dict):
        for cat in ELECTROLYTE_CATEGORIES:
            items = raw.get(cat) or []
            if isinstance(items, dict):
                items = [items]
            electrolyte[cat] = [e for e in (_normalize_item(i, cat) for i in items) if e]
    _distribute_ratio(electrolyte["solvents"])
    return electrolyte


def _normalize_conditions(raw) -> dict[str, Any]:
    """Every condition becomes ``{"value": ..., "unit": ...}`` or ``None``.

    The model is asked for that shape directly, but strings such as
    ``"0.0-3.2 V"``, ``"70 °C"``, ``"1 A/g"`` or ``"C/10"`` are parsed too, so
    older outputs and models that ignore the schema still normalise.
    """
    conditions = empty_conditions()
    if isinstance(raw, dict):
        for key in CONDITION_KEYS:
            item = _clean_value(raw.get(key))
            conditions[key] = CONDITION_PARSERS[key](item)
            # A default filled in earlier stays marked as one when a result is
            # normalised again.
            if (conditions[key] is not None and isinstance(item, dict)
                    and item.get("source") in VALUE_SOURCES):
                conditions[key]["source"] = item["source"]
    return conditions


def _normalize_components(raw) -> dict[str, Any]:
    components = empty_components()
    if not isinstance(raw, dict):
        return components
    for key in COMPONENT_KEYS:
        components[key] = normalize_component(raw.get(key), role=key)
        if key in {"cathode", "anode"}:
            normalize_electrode(components[key], key)
    other = raw.get("other") or []
    if not isinstance(other, list):
        other = [other]
    components["other"] = [c for c in (normalize_component(o) for o in other) if c]
    return components


PANEL_AXIS_KEYS = ("description", "x_label", "x_unit", "y_label", "y_unit",
                   "y2_label", "y2_unit")
Y_AXES = ("left", "right")


def _normalize_y_axis(value) -> str:
    """``"right"`` for any spelling of a secondary y-axis, else ``"left"``."""
    if isinstance(value, str):
        key = value.strip().lower()
        if "right" in key or "second" in key or key in ("y2", "r"):
            return "right"
    return "left"


def _axis_property(panel: dict, y_axis: str) -> str | None:
    """The single concept a panel's left or right y-axis label names, if any."""
    prefix = "y2" if y_axis == "right" else "y"
    label, unit = panel.get(f"{prefix}_label"), panel.get(f"{prefix}_unit")
    if not label and not unit:
        return None
    fom, _ = normalize_property_fom(None, label, unit)
    return fom[0] if len(fom) == 1 and fom[0] != "other" else None


# "1000/T", "10³ T⁻¹", "1/T": a reciprocal temperature axis.
_RECIPROCAL_T_RE = re.compile(r"/\s*\(?\s*T\b|\bT\s*(?:⁻¹|\^?\s*[-−]1)")
# "s¹²" or "s⁻¹²" for s^1/2, the exponent of a Warburg coefficient.
_HALF_POWER_RE = re.compile(r"(?<![A-Za-z])s([⁻⁺]?)¹²(?![⁰¹²³⁴⁵⁶⁷⁸⁹])")


def _repair_axis_text(panel: dict) -> None:
    """Undo two misreadings of axis text that change what the numbers mean.

    A 1000/T axis printed or read as "(K)" would make 3.14 a temperature of
    3.14 K, and a superscript 1/2 copied without its slash reads as a power
    of twelve.
    """
    for key, text in panel.items():
        if isinstance(text, str):
            panel[key] = _HALF_POWER_RE.sub(lambda m: f"s^{'-' if m[1] == '⁻' else ''}1/2", text)
    if panel.get("x_unit") == "K" and _RECIPROCAL_T_RE.search(panel.get("x_label") or ""):
        panel["x_unit"] = "K⁻¹"


def _normalize_panel(raw) -> dict[str, Any]:
    """One panel -> axes text plus canonical ``property_fom`` / ``x_quantity``."""
    raw = raw if isinstance(raw, dict) else {}
    panel: dict[str, Any] = {key: _clean_value(raw.get(key)) for key in PANEL_AXIS_KEYS}
    _repair_axis_text(panel)
    fom, fom_as_stated = normalize_property_fom(
        raw.get("property_fom"), panel["y_label"], panel["y_unit"]
    )
    # A right axis the model described but left out of property_fom still
    # names what its curves measure.
    right = _axis_property(panel, "right")
    if right and right not in fom:
        fom = [c for c in fom if c != "other"] + [right]
        fom_as_stated = fom_as_stated + [panel["y2_label"] or panel["y2_unit"]]
    panel["x_quantity"] = normalize_x_quantity(
        raw.get("x_quantity"), panel["x_label"], panel["x_unit"]
    )
    if isinstance(raw.get("x_categories"), dict):
        panel["x_categories"] = deepcopy(raw["x_categories"])
    # A Ragone plot's x-axis (power density) is not also a y-property: drop a
    # y entry that names the x-quantity, as long as something else remains.
    if len(fom) > 1 and panel["x_quantity"] in fom:
        fom = [c for c in fom if c != panel["x_quantity"]]
    panel["property_fom"] = fom
    panel["property_fom_as_stated"] = fom_as_stated
    return panel


def _resolve_against_shared(series: dict, shared: dict) -> list[str]:
    """Fill a series' empty fields from ``shared``; return the fields filled."""
    inherited: list[str] = []
    if not series["battery_chemistry"] and shared["battery_chemistry"]:
        series["battery_chemistry"] = list(shared["battery_chemistry"])
        series["battery_chemistry_as_stated"] = list(shared["battery_chemistry_as_stated"])
        inherited.append("battery_chemistry")
    for key in COMPONENT_KEYS:
        if key in {"cathode", "anode"}:
            # Inherit reported figure/table metadata before filling reference
            # defaults. A default must not mask an explicit shared structure.
            for block in (series, shared):
                normalize_electrode(block["cell_components"][key], key, fill_crystal_defaults=False)
        if series["cell_components"][key] is None and shared["cell_components"][key] is not None:
            series["cell_components"][key] = deepcopy(shared["cell_components"][key])
            inherited.append(key)
        elif key in {"cathode", "anode"}:
            own, common = series["cell_components"][key], shared["cell_components"][key]
            if isinstance(own, dict) and isinstance(common, dict) and own.get("name") == common.get("name"):
                for field, value in common.items():
                    if own.get(field) is None and value is not None:
                        own[field] = deepcopy(value)
                        inherited.append(f"{key}.{field}")
        if key in {"cathode", "anode"}:
            for block in (series, shared):
                normalize_electrode(block["cell_components"][key], key)
    if not series["cell_components"]["other"] and shared["cell_components"]["other"]:
        series["cell_components"]["other"] = [dict(c) for c in shared["cell_components"]["other"]]
        inherited.append("other")
    for cat in (() if series.get("electrolyte_is_complete") else ELECTROLYTE_CATEGORIES):
        if not series["electrolyte"][cat] and shared["electrolyte"][cat]:
            series["electrolyte"][cat] = [dict(item) for item in shared["electrolyte"][cat]]
            inherited.append(cat)
    for key in CONDITION_KEYS:
        if series["conditions"][key] is None and shared["conditions"][key] is not None:
            series["conditions"][key] = shared["conditions"][key]
            inherited.append(key)
    design = series.setdefault("cell_design", empty_cell_design())
    shared_design = shared.get("cell_design") or {}
    for key in DESIGN_KEYS:
        if design.get(key) is None and shared_design.get(key) is not None:
            design[key] = dict(shared_design[key])
            inherited.append(key)
    return inherited


def finalize_block(block: dict, property_fom=None, x_quantity=None,
                   paper_scan=None) -> list[str]:
    """Fill what a result's own source left unstated; return the fields filled.

    The cell configuration is inferred from the electrodes, other cell-design
    fields come from the paper's experimental section (``paper_scan``, see
    ``libs.figure.cell_design.scan_cell_design``) when it states one value,
    and an unstated temperature becomes 25 °C. Every value filled here is
    marked with ``"source"``, so it is never mistaken for a stated one.
    Idempotent: a field already filled is left alone.

    A bulk property of the electrolyte (viscosity, conductivity) takes nothing
    from the paper's battery build, and loses what an earlier version filled in.
    """
    design = block.get("cell_design")
    if not isinstance(design, dict):
        design = block["cell_design"] = empty_cell_design()
    if is_bulk_measurement(block, property_fom, x_quantity):
        paper_scan = None
        drop_borrowed_design(block)
    filled = resolve_cell_design(design, block.get("cell_components"), paper_scan)
    conditions = block.get("conditions")
    if isinstance(conditions, dict):
        filled += apply_condition_defaults(conditions, property_fom, x_quantity)
    return filled


# Fields a printed-value series carries beyond an ordinary one (see
# ``_annotation_series``).
ANNOTATION_FIELDS = ("annotation", "y_label", "y_unit", "statistic", "method")
_SAMPLE_KEYS = ("battery_chemistry", "cell_components", "electrolyte", "conditions", "cell_design")


def _loose_key(label) -> str:
    """A legend label compared without case, spacing or punctuation."""
    return re.sub(r"[^\w.]+", "", _label_key(label))


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"[-+]?\d+(?:\.\d+)?", value) if isinstance(value, str) else None
    return float(match.group()) if match else None


def _annotation_series(parsed: dict, panels: dict) -> list[dict]:
    """One raw single-point category series per value printed on the plot.

    An inset listing each electrolyte's Li CE on a voltage-profile panel, or
    an "avg. Li CE = 99.55%" written beside a curve, is a measurement the
    axes do not show. Each becomes a series of its own (``"annotation":
    true``) with its own property and unit (``y_label`` / ``y_unit``), so it
    reaches the records and the knowledge graph like a bar does. Cell and
    electrolyte metadata are copied from the curve with the same legend entry.
    A value that only repeats an extracted bar is skipped.
    """
    from libs.records.cycles import measurement_cycle_number  # libs.records imports this module
    curves = [s for s in parsed.get("series") or []
              if isinstance(s, dict) and not s.get("annotation")]
    out: list[dict] = []
    for item in parsed.get("annotated_values") or []:
        if not isinstance(item, dict):
            continue
        label = item.get("label").strip() if isinstance(item.get("label"), str) else ""
        value = _number(item.get("value"))
        if value is None:
            value = _number(item.get("value_as_stated"))
        if not label or value is None:
            continue
        panel = item.get("panel")
        panel = str(panel).strip() if panel not in (None, "") else None
        if panel is None and len(panels) == 1:
            panel = next(iter(panels))
        key = _loose_key(label)
        same_panel = [s for s in curves if panel is None or str(s.get("panel")) == panel]
        # Only a bar can be repeated by its printed label: a curve point that
        # happens to equal an "avg. = 99.49%" annotation is a different value.
        if any(abs((_number(p.get("y")) or float("inf")) - value) < 1e-9
               and key in (_loose_key(s.get("label")), _loose_key(p.get("x_category") or p.get("x")))
               for s in same_panel for p in s.get("data_points") or []
               if isinstance(p, dict) and (p.get("x_category") is not None
                                           or s.get("x_quantity") == "category")):
            continue
        source = (next((s for s in same_panel if _loose_key(s.get("label")) == key), None)
                  or next((s for s in curves if _loose_key(s.get("label")) == key), None))
        raw = {k: deepcopy(source[k]) for k in _SAMPLE_KEYS if source and k in source}
        stated = item.get("property_as_stated") if isinstance(item.get("property_as_stated"), str) else None
        raw.update(
            label=label, panel=panel, y_axis="left", annotation=True, x_quantity="category",
            property_fom=item.get("property_fom") or stated,
            y_label=stated, y_unit=_clean_value(item.get("unit")),
            statistic=statistic_of(item.get("statistic"), stated),
            method=method_of(item.get("method"), stated),
            data_points=[{"x": label, "x_category": label, "x_index": len(out), "y": value,
                          "value_as_stated": item.get("value_as_stated"),
                          "source": "printed_value"}],
        )
        cycle_number = measurement_cycle_number({
            "cycle_number": item.get("cycle_number"), "property_as_stated": stated,
            "property_fom": item.get("property_fom"), "value_as_stated": item.get("value_as_stated")})
        if cycle_number is not None:
            raw["data_points"][0]["cycle_number"] = cycle_number
        out.append(raw)
    return out


def normalize_vlm_result(parsed: dict, caption_text: str | None = None) -> dict[str, Any]:
    """Coerce a raw VLM response into the per-series result schema.

    Every series ends up self-contained: its ``battery_chemistry``,
    ``cell_components``, ``electrolyte`` and ``conditions`` are the values it
    stated itself, filled in from the figure-level ``shared`` block wherever
    it left them empty. The fields filled in that way are listed in the
    series' ``inherited`` so a consumer can tell a stated value from an
    inherited one.

    Names are canonicalised: chemistries against ``BATTERY_CHEMISTRIES``
    (the model's wording is kept in ``battery_chemistry_as_stated``),
    components via ``normalize_component`` (raw text kept in ``as_stated``),
    and every amount split into a number plus a normalised ``unit``. A lone
    solvent without a stated amount becomes ``1 v:v``.

    Responses in the earlier layouts (top-level ``cell_components`` /
    ``metadata`` + ``axes``) are mapped onto this one, so a model that
    ignores the schema still yields usable output.

    ``caption_text`` is given for a new reading only: a conductivity the
    figure calls electrical is then labelled so (``libs.figure.conductivity``).
    A stored result normalised again keeps the label it has.
    """
    parsed = parsed if isinstance(parsed, dict) else {}
    legacy = parsed.get("metadata") if isinstance(parsed.get("metadata"), dict) else {}
    shared_raw = parsed.get("shared") if isinstance(parsed.get("shared"), dict) else {}

    chemistry, chemistry_as_stated = normalize_chemistry(
        shared_raw.get("battery_chemistry") or parsed.get("battery_chemistry")
    )
    shared = {
        "battery_chemistry": chemistry,
        "battery_chemistry_as_stated": chemistry_as_stated,
        "cell_components": _normalize_components(
            shared_raw.get("cell_components") or parsed.get("cell_components")
            or legacy.get("cell_components")
        ),
        "electrolyte": _normalize_electrolyte(
            shared_raw.get("electrolyte") or legacy.get("electrolyte_details")
        ),
        "conditions": _normalize_conditions(
            shared_raw.get("conditions") or legacy.get("cycling_conditions")
        ),
        "cell_design": normalize_cell_design(shared_raw.get("cell_design")),
    }
    corrections = reconcile_chemistry_with_anode(shared)

    panels_raw = parsed.get("panels") if isinstance(parsed.get("panels"), dict) else {}
    if not panels_raw and isinstance(parsed.get("axes"), dict) and parsed["axes"]:
        panels_raw = {"main": dict(parsed["axes"])}
    panels = {str(key): _normalize_panel(value) for key, value in panels_raw.items()}
    # A shared solvent in a categorical comparison is only the common part
    # of each recipe, not evidence that every sample is a pure solvent.
    if not any(p["x_quantity"] == "category" for p in panels.values()):
        _apply_single_solvent_rule(shared["electrolyte"])

    series_out = []
    expanded = []
    raw_series = list(parsed.get("series") or []) + _annotation_series(parsed, panels)
    for index, original in enumerate(raw_series):
        if not isinstance(original, dict):
            continue
        raw = deepcopy(original)
        panel_key = raw.get("panel")
        suffix = _PANEL_SUFFIX_RE.search(raw.get("label") or "")
        if panel_key is None and suffix:
            panel_key = suffix.group(1)
        if isinstance(panel_key, str):
            panel_key = panel_key.strip() or None
        if panel_key is None and len(panels) == 1:
            panel_key = next(iter(panels))
        raw["panel"] = panel_key
        expanded.extend(expand_series(raw, panels.get(panel_key) or {}, index))
    for raw in expanded:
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

        chemistry, chemistry_as_stated = normalize_chemistry(raw.get("battery_chemistry"))
        series = {
            "label": label,
            "panel": panel,
            "battery_chemistry": chemistry,
            "battery_chemistry_as_stated": chemistry_as_stated,
            "cell_components": _normalize_components(raw.get("cell_components")),
            "electrolyte": _normalize_electrolyte(raw.get("electrolyte")),
            "conditions": _normalize_conditions(raw.get("conditions")),
            "cell_design": normalize_cell_design(raw.get("cell_design")),
            "inherited": [],
            "data_points": raw.get("data_points") or [],
        }
        for key in CATEGORY_FIELDS:
            if key in raw:
                series[key] = deepcopy(raw[key])
        annotation = bool(raw.get("annotation"))
        if annotation:
            for key in ANNOTATION_FIELDS:
                series[key] = deepcopy(raw.get(key))
        series["inherited"] = _resolve_against_shared(series, shared)
        if raw.get("sample_ref"):
            series["inherited"] = list(dict.fromkeys(
                [k for k in raw.get("inherited") or [] if isinstance(k, str)] + series["inherited"]))
        corrections += reconcile_chemistry_with_anode(series)
        _apply_single_solvent_rule(series["electrolyte"])
        # What this curve measures comes from its panel; copied so every
        # series is a complete record on its own.
        panel_info = panels.get(panel) if panel is not None else None
        series["y_axis"] = _normalize_y_axis(raw.get("y_axis"))
        series["property_fom"] = _own_property(raw.get("property_fom"), label,
                                               series["y_axis"], panel_info)
        series["x_quantity"] = ("category" if raw.get("x_quantity") == "category"
                                else panel_info["x_quantity"] if panel_info else None)
        # The original legend still disambiguates properties on dual axes.
        if series.get("source_series_label"):
            series["property_fom"] = _own_property(raw.get("property_fom"),
                series["source_series_label"], series["y_axis"], panel_info)
        if annotation:
            # A printed value measures what its own wording says, not what
            # the panel's axes show (an inset Li CE on a voltage profile).
            fom, _ = normalize_property_fom(raw.get("property_fom"), series["y_label"],
                                            series["y_unit"])
            series["property_fom"] = fom or ["other"]
            series["x_quantity"] = "category"
        series_out.append(series)
    _narrow_dual_axis_properties([s for s in series_out if not s.get("annotation")], panels)
    if caption_text is not None:
        label_figure(panels, series_out, caption_text)
    for series in series_out:
        finalize_block(series, series["property_fom"], series["x_quantity"])
        if series["x_quantity"] == "category":
            temperature = series["conditions"].get("temperature") or {}
            if temperature.get("source") == "default":
                series.setdefault("sample_warnings", []).append(
                    "Temperature is a pipeline assumption (source=default), not a reported condition.")
            series["sample_warnings"] = list(dict.fromkeys(series.get("sample_warnings") or []))

    warnings = deepcopy(parsed.get("warnings") or [])
    if not isinstance(warnings, list):
        warnings = [str(warnings)]
    warnings.extend(dict.fromkeys(corrections))
    unmapped = sorted({
        stated for block in [shared, *series_out]
        for stated, canon in zip(block["battery_chemistry_as_stated"],
                                 _canon_per_stated(block))
        if canon == "other"
    })
    if unmapped:
        warnings.append(
            "battery_chemistry not in the controlled vocabulary, recorded as "
            f"'other': {', '.join(unmapped)}"
        )
    # Only a panel that has an axis label and still could not be classified is
    # worth a warning; a schematic with no axes is legitimately "other".
    unclassified = [f"{key} ({panel['y_label']})" for key, panel in panels.items()
                    if panel["property_fom"] == ["other"] and panel.get("y_label")]
    if unclassified:
        warnings.append(
            "property_fom could not be classified from the axis label, recorded as "
            f"'other': {', '.join(unclassified)}"
        )

    missing = panels_missing_right_axis({"panels": panels, "series": series_out})
    if missing:
        warnings.append(
            "dual y-axis panel(s) with no right-axis series extracted: " + ", ".join(missing)
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "shared": shared,
        "panels": panels,
        "series": series_out,
        "warnings": warnings,
    }


def _own_property(raw_fom, label: str, y_axis: str, panel: dict | None) -> list[str] | None:
    """The concept(s) this series measures, or ``None`` when it is unclear.

    The model's per-series choice wins. Failing that, on a panel plotting
    several properties, a legend label that names one of them ("... CE")
    decides, then the right axis' label for a right-axis series. A left-axis
    series is not narrowed by the left axis' label alone: a Coulombic
    efficiency curve the model forgot to mark "right" would be stamped as
    capacity. A single-property panel's concept is simply copied.
    """
    panel_fom = list(panel["property_fom"]) if panel else []
    if raw_fom:
        prefix = "y2" if y_axis == "right" else "y"
        fom, _ = normalize_property_fom(raw_fom, None, (panel or {}).get(f"{prefix}_unit"))
        fom = [c for c in fom if c != "other"]
        if fom:
            return fom
    if len(panel_fom) <= 1:
        return panel_fom
    named = [c for c in normalize_property_fom([label])[0] if c in panel_fom] if label else []
    if named:
        return named
    axis = _axis_property(panel, "right") if y_axis == "right" else None
    return [axis] if axis in panel_fom else None


def _narrow_dual_axis_properties(series_list: list[dict], panels: dict) -> None:
    """Give each unresolved series its panel's properties minus the other axis'.

    Once the right-axis curves of a capacity + Coulombic efficiency panel are
    known to be ``coulombic_efficiency``, the left-axis curves are whatever
    the panel plots besides that, and vice versa. A series with nothing to
    go on keeps the panel's full list.
    """
    resolved = [s for s in series_list if s["property_fom"] is not None]
    for series in series_list:
        if series["property_fom"] is not None:
            continue
        panel_fom = panels[series["panel"]]["property_fom"]
        taken = {c for other in resolved
                 if other["panel"] == series["panel"] and other["y_axis"] != series["y_axis"]
                 for c in other["property_fom"]}
        rest = [c for c in panel_fom if c not in taken]
        series["property_fom"] = rest or list(panel_fom)


# ── Dual y-axis recovery ──────────────────────────────────────────────────

_EFFICIENCIES = {"coulombic_efficiency", "energy_efficiency", "voltage_efficiency"}


def _right_axis_properties(panel: dict) -> set[str]:
    """What a panel's right y-axis plots, if the panel has one."""
    right = _axis_property(panel, "right")
    if right:
        return {right}
    fom = set(panel["property_fom"])
    # capacity + Coulombic efficiency is the usual dual-axis pairing even when
    # the model reported only the left axis' label.
    return fom & _EFFICIENCIES if fom - _EFFICIENCIES - {"other"} else set()


def panels_missing_right_axis(result: dict) -> list[str]:
    """Keys of dual-axis panels whose right-axis curves were not extracted.

    A panel counts as dual-axis when it has a right-axis label/unit, or when
    it plots an efficiency next to something else. It is satisfied by any
    series marked ``y_axis: "right"`` or measuring only right-axis
    properties (a separately labelled "... CE" curve).
    """
    missing = []
    for key, panel in result["panels"].items():
        in_panel = [s for s in result["series"] if s["panel"] == key]
        right = _right_axis_properties(panel)
        if not in_panel or not right:
            continue
        if any(s["y_axis"] == "right" or (s["property_fom"] and set(s["property_fom"]) <= right)
               for s in in_panel):
            continue
        missing.append(key)
    return missing


_RIGHT_AXIS_PROMPT = """You are reading quantitative data from a scientific figure.

{caption_block}

The panel(s) listed below have a second y-axis on the RIGHT side. Their \
left-axis curves were already extracted; the curves read against the RIGHT \
axis are still missing:
{panel_block}

For each listed panel, extract every curve that is read against the RIGHT \
y-axis (typically Coulombic efficiency in %, drawn with hollow markers or a \
lighter shade of the same colour, often as a flat band near the top of the \
plot). Read the y values against the RIGHT-axis tick marks, NOT the left \
ones. Give each curve the legend label of the left-axis curve it belongs to \
(same colour / marker shape). Extract every data point you can resolve and \
do not snap values to "nice numbers".
For categorical x-axes, copy the category label into x and x_category;
keep its plot position separately as x_index. Never replace labels by numbers.

"property_fom" is chosen ONLY from this vocabulary: {fom_vocab}

Return valid JSON and nothing else, compact on a single line:
{{"panels": {{"<panel key>": {{"y2_label": "<right y-axis label as shown>", \
"y2_unit": "<right y-axis unit>", "property_fom": "<vocabulary entry>"}}}}, \
"series": [{{"label": "<legend label>", "panel": "<panel key>", \
"data_points": [{{"x": <number or category label>, "y": <number>}}, ...]}}]}}

A listed panel that turns out to have no right y-axis is left out and gets \
no series.
"""


def _label_key(label) -> str:
    text = label if isinstance(label, str) else ""
    match = _PANEL_SUFFIX_RE.search(text)
    return (text[: match.start()] if match else text).strip().lower()


def _right_axis_panel_block(result: dict, keys: list[str]) -> str:
    lines = []
    for key in keys:
        panel = result["panels"][key]
        labels = list(dict.fromkeys(s.get("source_series_label", s["label"]) for s in result["series"]
                                    if s["panel"] == key and s["label"]))
        parts = [f'- panel "{key}"']
        if panel.get("description"):
            parts.append(str(panel["description"]))
        if panel.get("y_label"):
            parts.append(f'left y-axis "{panel["y_label"]}"')
        if panel.get("y2_label"):
            parts.append(f'right y-axis "{panel["y2_label"]}"')
        if panel.get("x_label"):
            parts.append(f'x-axis "{panel["x_label"]}"')
        if labels:
            parts.append("legend labels: " + ", ".join(labels))
        lines.append("; ".join(parts))
    return "\n".join(lines)


def _merge_right_axis(parsed: dict, extra: dict, result: dict, keys: list[str]) -> int:
    """Add the recovered right-axis series to the raw response; return how many.

    Each recovered curve is a copy of its left-axis twin (same panel, same
    legend label) so it keeps that curve's cell, electrolyte and conditions;
    only the axis, the property and the points differ. The twin's own
    ``property_fom`` is dropped so normalisation assigns it the panel's
    remaining (left-axis) property.
    """
    extra_panels = extra.get("panels") if isinstance(extra.get("panels"), dict) else {}
    raw_panels = parsed.get("panels") if isinstance(parsed.get("panels"), dict) else {}
    fom_by_panel = {}
    for key, info in extra_panels.items():
        key = str(key).strip()
        if key not in keys or not isinstance(info, dict):
            continue
        if isinstance(raw_panels.get(key), dict):
            for field in ("y2_label", "y2_unit"):
                if not _clean_value(raw_panels[key].get(field)) and _clean_value(info.get(field)):
                    raw_panels[key][field] = info[field]
        if _clean_value(info.get("property_fom")):
            fom_by_panel[key] = info["property_fom"]

    # Categorical comparisons expand to several sample series. Match the
    # original panel/legend rather than zipping lists of different lengths.
    raw_series = [s for s in parsed.get("series") or [] if isinstance(s, dict)]
    twins = {}
    for raw in raw_series:
        label = raw.get("source_series_label", raw.get("label")) or ""
        suffix = _PANEL_SUFFIX_RE.search(label)
        panel = raw.get("panel") or (suffix.group(1) if suffix else None)
        if panel is None and len(result["panels"]) == 1:
            panel = next(iter(result["panels"]))
        twins[(str(panel).strip(), _label_key(label))] = raw
    added = []
    for rec in extra.get("series") or []:
        if not isinstance(rec, dict):
            continue
        panel = str(rec.get("panel") or (keys[0] if len(keys) == 1 else "")).strip()
        points = [pt for pt in rec.get("data_points") or []
                  if isinstance(pt, dict) and "x" in pt and "y" in pt]
        if panel not in keys or not points:
            continue
        twin = twins.get((panel, _label_key(rec.get("label"))))
        new = json.loads(json.dumps(twin)) if twin else {"label": rec.get("label") or "", "panel": panel}
        new.pop("property_fom", None)
        if twin:
            twin.pop("property_fom", None)
            twin["y_axis"] = "left"
            # The second axis measures the same categorical samples.
            originals = {str(p.get("x_category", p.get("x"))): p
                         for p in twin.get("data_points") or [] if isinstance(p, dict)}
            for point in points:
                original = originals.get(str(point.get("x_category", point.get("x")))) or {}
                for field in ("sample", "sample_ref", "x_category", "x_index"):
                    if field in original and field not in point:
                        point[field] = deepcopy(original[field])
        new.update(panel=panel, y_axis="right", data_points=points)
        if panel in fom_by_panel:
            new["property_fom"] = fom_by_panel[panel]
        else:
            right_property = _axis_property(result["panels"].get(panel) or {}, "right")
            if right_property:
                new["property_fom"] = [right_property]
        added.append(new)
    if added:
        parsed["series"] = raw_series + added
    return len(added)


def _recover_right_axis(vlm_model: str, parsed: dict, result: dict, keys: list[str],
                        b64_image: str, mime_type: str, caption_block: str,
                        label: str, point_cap: str = "",
                        ollama_options: OllamaVisionOptions | None = None) -> int:
    """One follow-up call asking only for the missing right-axis curves.

    Some models (qwen3.8 in particular) return one series per legend entry
    on a capacity + Coulombic efficiency panel however the main prompt is
    worded. A narrow second question about just the right axis is answered
    far more reliably than the full extraction.
    """
    prompt_text = _RIGHT_AXIS_PROMPT.format(
        caption_block=caption_block,
        panel_block=_right_axis_panel_block(result, keys),
        fom_vocab=", ".join(PROPERTY_FOMS),
    ) + point_cap
    raw_text = call_vlm(vlm_model, prompt_text, b64_image, mime_type=mime_type,
                        label=f"{label} (right y-axis)", ollama_options=ollama_options)
    extra = _parse_vlm_json(raw_text) if raw_text else None
    if not isinstance(extra, dict):
        logger.warning("Right-axis follow-up for %s returned nothing usable.", label)
        return 0
    return _merge_right_axis(parsed, extra, result, keys)


def _canon_per_stated(block: dict) -> list[str]:
    """Canonical chemistry for each as-stated entry (parallel lists)."""
    return [normalize_chemistry([stated])[0][0] if normalize_chemistry([stated])[0] else "other"
            for stated in block["battery_chemistry_as_stated"]]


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
        from libs.SMILES.get_smiles import Get_smiles, component_roles

        helper = Get_smiles(names, roles=component_roles(
            block["electrolyte"] for block in [result["shared"], *result["series"]]))
        cids = getattr(helper, "cid_dict", {}) or {}
        for item in _iter_electrolyte_items(result):
            item["SMILES"] = helper.smiles_dict.get(item["name"])
            if getattr(helper, "source_dict", {}).get(item["name"]):
                item["smiles_source"] = helper.source_dict[item["name"]]
            # Only present when PubChem was the source; the knowledge graph
            # turns it into a link to the PubChem record.
            if cids.get(item["name"]) is not None:
                item["pubchem_cid"] = cids[item["name"]]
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

    if "/" in vlm_model or vlm_model == "claude-code":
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

# Generation cap for the native Ollama vision call. A full-figure answer is
# `shared` + panels + every data point of every series; with four cycling
# curves that runs well past 8k tokens, and a response cut off by the cap is
# unparseable JSON. Override with A_LIME_VLM_NUM_PREDICT.
DEFAULT_VLM_NUM_PREDICT = DEFAULT_OLLAMA_NUM_PREDICT


def _ollama_vlm_chat(
    model_tag: str,
    prompt_text: str,
    b64_image: str,
    temperature: float = 0.1,
    num_predict: int | None = None,
    timeout: int | None = None,
    ollama_options: OllamaVisionOptions | None = None,
) -> str:
    """Send one image + prompt to Ollama's ``/api/chat`` and return the text.

    Mirrors ``libs.llm.client.OllamaLLM`` (the proven text path) but attaches
    an image. Ollama takes raw base64 in ``messages[].images`` — not a
    ``data:`` URI, which it rejects as "illegal base64 data at input byte 4".
    Vision requests prefer xhigh when the model advertises it. Reasoning and
    the answer share the generation budget. A response that
    Ollama stopped at ``num_predict`` (``done_reason == "length"``) is
    returned as-is but logged, since it is the usual cause of "could not
    parse" errors downstream.
    """
    import os

    import requests

    if timeout is None:
        timeout = int(os.getenv("A_LIME_VLM_TIMEOUT", "3600"))
    if ollama_options is None:
        if num_predict is None:
            num_predict = int(os.getenv("A_LIME_VLM_NUM_PREDICT", DEFAULT_VLM_NUM_PREDICT))
        options = {"temperature": temperature, "num_predict": num_predict,
                   "num_ctx": int(os.getenv("A_LIME_OLLAMA_NUM_CTX", DEFAULT_OLLAMA_NUM_CTX))}
        think = _default_ollama_vision_thinking(model_tag)
    else:
        options = asdict(ollama_options)
        think = options.pop("think")
    base = os.getenv("OLLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    payload: dict[str, Any] = {
        "model": model_tag,
        "messages": [
            {"role": "user", "content": prompt_text, "images": [b64_image]}
        ],
        "stream": False,
        "options": options,
    }
    if think is not None:
        payload["think"] = think

    try:
        response = post_ollama_chat(f"{base}/api/chat", payload, timeout=timeout,
                                    keep_options=ollama_options is not None)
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

    body = response.json()
    if body.get("done_reason") == "length":
        logger.warning(
            "Ollama stopped %s after num_predict=%d tokens; the response is "
            "truncated. Raise A_LIME_VLM_NUM_PREDICT if this recurs.",
            model_tag, body.get("eval_count") or options["num_predict"])
    return (body.get("message") or {}).get("content") or ""


# ── Helper: Ollama model capabilities ─────────────────────────────────────

def _default_ollama_vision_thinking(model_tag: str) -> str | bool | None:
    """Choose a supported vision thinking level from Ollama's model metadata."""
    try:
        info = ollama_model_info(model_tag)
    except Exception as e:
        logger.warning("Could not query Ollama capabilities for %s: %s",
                       model_tag, e)
        return None
    return ollama_thinking_level(info, prefer_xhigh=True)


# ── Helper: robust JSON extraction from LLM text ──────────────────────────

TRUNCATED_WARNING = ("VLM response was cut off at the model's output limit; "
                     "series after the cut are missing and the last one may "
                     "be incomplete")


def _parse_vlm_json(raw: str) -> dict | None:
    """Extract the JSON object from possibly fenced or prefixed VLM output.

    A response the model could not finish is repaired to its complete leading
    part rather than thrown away: the shared metadata and the first series
    are usually intact, and the caller is told via ``warnings``.
    """
    parsed = parse_llm_json(raw)
    if isinstance(parsed, dict):
        return parsed
    repaired = repair_truncated_json(raw)
    if not isinstance(repaired, dict):
        return None
    logger.warning("VLM JSON response was truncated; recovered its leading "
                   "part (%d series).", len(repaired.get("series") or []))
    for series in repaired.get("series") or []:
        if isinstance(series, dict) and isinstance(series.get("data_points"), list):
            # The cut usually lands inside a point, leaving {"x": 3} behind.
            series["data_points"] = [
                pt for pt in series["data_points"]
                if not isinstance(pt, dict) or ("x" in pt and "y" in pt)
            ]
    warnings = repaired.get("warnings")
    if not isinstance(warnings, list):
        warnings = [str(warnings)] if warnings else []
    repaired["warnings"] = warnings + [TRUNCATED_WARNING]
    return repaired
