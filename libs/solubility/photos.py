"""Solubility bounds from vial photographs, read through their captions.

A paper often shows that a salt dissolves at one concentration and not at
the next with a photograph instead of a number: a clear vial at 2 M, a
sediment at 3 M. Each such photograph is a bound on the solubility, stored
as an ordinary measurement record (``property_fom`` "solubility", value =
the concentration shown, ``qualifier`` "minimum" if it dissolved and
"maximum" if it did not).

The outcome is taken from what the authors *wrote* (the caption and the
sentences citing the figure), never from the picture: a 300-pixel vial is
not something to measure from. A vision model then looks at the photograph
only to cross-check that outcome, and a disagreement is recorded as a
warning (which flags the value for review) without changing it.

Photographs are everywhere in a paper and almost none are of this kind, so
nothing here costs a model call until a caption has passed a deterministic
gate:

1. the caption says it is a photograph (photo, optical/digital image, ...);
2. the caption, or a sentence citing that figure, speaks of dissolving
   (soluble, dissolved, precipitate, saturated, miscible, turbid, ...);
3. the same text contains a concentration to attach the outcome to.

Per paper that leaves: no call at all when no caption passes (the usual
case); otherwise ONE text-model call for all passing captions together
(at most ``A_LIME_SOLUBILITY_PHOTO_MAX``, default 3), and one small
vision-model call per figure for which that call found a stated outcome.
The CLIP figure classifier is never run for these.

``A_LIME_SOLUBILITY_PHOTOS`` selects the mode: ``check`` (default: caption
plus the vision cross-check), ``caption`` (no vision call) or ``off``.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from libs.llm import build_text_llm, parse_llm_json
from libs.monitor import report_issue
from libs.records import annotate_smiles, normalize_records
from libs.solubility.prompt import PROMPT_PHOTO_CAPTIONS, PROMPT_PHOTO_CHECK
from libs.text.statements import split_sentences

logger = logging.getLogger(__name__)

MODES = ("off", "caption", "check")
DEFAULT_MODE = "check"
DEFAULT_MAX_FIGURES = 3
_NOT_DISSOLVED = frozenset({"undissolved", "turbid", "phase_separated"})
APPEARANCES = frozenset({"clear", "unclear"}) | _NOT_DISSOLVED

_PHOTO_RE = re.compile(
    r"\bphoto(?:graph)?s?\b|\b(?:optical|digital)\s+(?:image|photo|photograph|picture)s?\b|"
    r"\bpictures?\b|\bsnapshots?\b|\bvisual\s+(?:appearance|observation|inspection)\b",
    re.IGNORECASE)
# "dissolution" is left out on purpose: in a battery paper it is metal or
# polysulfide dissolution far more often than a salt going into a solvent.
_DISSOLVE_RE = re.compile(
    r"solubilit|\b(?:un|in)?dissolv(?:e|es|ed|ing)\b|\b(?:in)?soluble\b|\bsaturat|"
    r"\bprecipitat|\b(?:im)?miscib|phase[-\s]separat|\bturbid|\bcloudy\b|"
    r"\b(?:clear|transparent|homogeneous)\s+(?:solution|liquid|electrolyte)s?\b",
    re.IGNORECASE)
_CONCENTRATION_RE = re.compile(
    r"\d(?:[.,]\d+)?\s*(?:M\b|m\b|mM\b|mol\s*(?:/|per)?\s*(?:L|l|dm|kg)|"
    r"g\s*(?:/|per)?\s*(?:100\s*)?(?:mL|ml|g|L)\b|g\s*L|mg\s*(?:/|per)?\s*mL|"
    r"wt\.?\s*%|mol\.?\s*%|vol\.?\s*%)")


def photo_mode() -> str:
    mode = (os.getenv("A_LIME_SOLUBILITY_PHOTOS") or DEFAULT_MODE).strip().lower()
    return mode if mode in MODES else DEFAULT_MODE


def max_figures() -> int:
    try:
        return max(0, int(os.getenv("A_LIME_SOLUBILITY_PHOTO_MAX", DEFAULT_MAX_FIGURES)))
    except ValueError:
        return DEFAULT_MAX_FIGURES


def figure_number(label) -> str | None:
    """``"Figure S3"`` -> ``"S3"``, the key the image file is named after."""
    found = re.findall(r"[Ss]?\d+", str(label or ""))
    return found[0].upper() if found else None


def _citing_sentences(texts, number: str, limit: int = 4, max_chars: int = 400) -> list[str]:
    """Sentences of the body that cite this figure and speak of dissolving."""
    supplementary = number.upper().startswith("S")
    digits = number.lstrip("Ss")
    prefix = r"(?:Supplementary\s+|Supporting\s+)?Fig(?:ure|s)?\.?\s*"
    pattern = re.compile(
        prefix + (r"S\s*" if supplementary else r"(?<![Ss])") + re.escape(digits) + r"(?!\d)",
        re.IGNORECASE)
    found = []
    for text in texts or []:
        if not isinstance(text, str) or not pattern.search(text):
            continue
        for sentence in split_sentences(text):  # keeps "Fig. S4" in one piece
            sentence = re.sub(r"\s+", " ", sentence).strip()
            if pattern.search(sentence) and _DISSOLVE_RE.search(sentence) and sentence not in found:
                found.append(sentence[:max_chars])
                if len(found) >= limit:
                    return found
    return found


def find_candidates(captions, texts=None, limit: int | None = None) -> list[dict]:
    """Figures whose caption passes the gate. No model call.

    ``captions`` is the ``captions.json`` list (``label``, ``caption``).
    """
    limit = max_figures() if limit is None else limit
    candidates = []
    for entry in captions or []:
        if len(candidates) >= limit:
            break
        if not isinstance(entry, dict):
            continue
        caption = entry.get("caption")
        number = figure_number(entry.get("label"))
        if not isinstance(caption, str) or number is None or not _PHOTO_RE.search(caption):
            continue
        sentences = _citing_sentences(texts, number)
        evidence = " ".join([caption, *sentences])
        if not (_DISSOLVE_RE.search(caption) or sentences):
            continue
        if not _CONCENTRATION_RE.search(evidence):
            continue
        candidates.append({"figure": number, "label": str(entry.get("label")),
                           "caption": caption.strip(), "sentences": sentences})
    return candidates


def _figures_block(candidates) -> str:
    blocks = []
    for candidate in candidates:
        lines = [f"Figure {candidate['figure']} caption: {candidate['caption'][:1500]}"]
        lines += [f"  Text citing it: {sentence}" for sentence in candidate["sentences"]]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _keep_row(row: dict, raw: dict, by_figure: dict) -> bool:
    """Keep a row only if it is a stated outcome on one of the gated figures."""
    figure = figure_number(raw.get("figure"))
    if figure not in by_figure:
        return False
    kept = []
    for measurement in row.get("measurements") or []:
        if measurement.get("property_fom") != "solubility":
            continue
        observation = str(measurement.get("observation") or "").lower()
        qualifier = measurement.get("qualifier")
        if observation in ("dissolved", "undissolved"):
            # The outcome word is the less ambiguous of the two fields.
            qualifier = "minimum" if observation == "dissolved" else "maximum"
        if qualifier not in ("minimum", "maximum"):
            continue
        measurement["qualifier"] = qualifier
        measurement["observation"] = "dissolved" if qualifier == "minimum" else "undissolved"
        kept.append(measurement)
    if not kept:
        return False
    row["measurements"] = kept
    panel = raw.get("panel")
    panel = panel.strip() if isinstance(panel, str) and panel.strip().lower() not in ("", "null", "none") else None
    row["figure_evidence"] = {"kind": "figure_photo", "figure": figure, "panel": panel,
                              "image": f"Figure{figure}.png",
                              "caption": by_figure[figure]["caption"], "photo_check": None}
    return True


def mine_captions(candidates, *, llm=None, openai_api_key: str | None = None,
                  context_text: str = "", doi: str | None = None) -> dict[str, Any] | None:
    """One text-model call for every gated caption -> a measurement-record set."""
    if not candidates:
        return None
    llm = llm or build_text_llm(openai_api_key=openai_api_key)
    context_block = ""
    if context_text:
        context_block = ("**Experimental context** (only to complete a solvent blend the "
                         f'caption names in shorthand):\n"""\n{context_text[:1500]}\n"""')
    prompt = PROMPT_PHOTO_CAPTIONS.format(figures=_figures_block(candidates),
                                          context_block=context_block)
    try:
        parsed = parse_llm_json(llm.predict(prompt))
    except Exception as e:
        logger.error("Solubility-photo caption call failed: %s", e)
        report_issue("solubility_photo_failed",
                     f"Caption reading for solubility photographs failed: {e}",
                     doi=doi, details={"error": str(e)})
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("rows"), list):
        return None
    provenance = {"kind": "text", "label": "In-text statements", "number": None,
                  "caption": None, "footnotes": None, "page": None,
                  "source_kind": "figure_caption", "image": None}
    result = normalize_records(parsed, provenance, method="caption-llm")
    by_figure = {c["figure"]: c for c in candidates}
    rows = []
    for row in result["rows"]:
        raw = parsed["rows"][row["row_index"]]
        if _keep_row(row, raw, by_figure):
            row["row_index"] = len(rows)
            rows.append(row)
    if not rows:
        return None
    result["rows"] = rows
    result["warnings"] = [w for w in result["warnings"] if "No stated dissolution" not in w]
    annotate_smiles(result, "solubility photographs")
    return result


def _agreement(observation: str, appearance: str | None) -> bool | None:
    if appearance not in APPEARANCES or appearance == "unclear":
        return None
    return (appearance == "clear") == (observation == "dissolved")


def cross_check(result: dict, paper_image_dir, vlm_model: str, *, vlm=None) -> int:
    """Look at each photographed figure once; record agreement, warn on conflict.

    ``vlm(prompt, image_path) -> raw text`` can be injected (tests). Returns
    the number of vision calls made. A failed or unusable answer leaves
    ``photo_check`` with ``agrees: null``; it never removes a record.
    """
    paper_image_dir = Path(paper_image_dir)
    by_figure: dict[str, list[dict]] = {}
    for row in result.get("rows") or []:
        evidence = row.get("figure_evidence") or {}
        if evidence.get("kind") == "figure_photo":
            by_figure.setdefault(evidence["figure"], []).append(row)
    calls = 0
    for figure, rows in by_figure.items():
        image_path = paper_image_dir / f"Figure{figure}.png"
        if not image_path.exists():
            for row in rows:
                row["figure_evidence"]["photo_check"] = {"appearance": None, "agrees": None,
                                                         "note": "image not found"}
            continue
        panels = sorted({(row["figure_evidence"].get("panel") or "main") for row in rows})
        prompt = PROMPT_PHOTO_CHECK.format(panels=", ".join(panels))
        calls += 1
        try:
            raw = vlm(prompt, image_path) if vlm is not None else _ask_vlm(prompt, image_path, vlm_model)
            parsed = parse_llm_json(raw) if raw else None
        except Exception as e:
            logger.warning("Solubility-photo check failed for Figure %s: %s", figure, e)
            parsed = None
        seen = parsed.get("panels") if isinstance(parsed, dict) else None
        seen = {str(k).strip().lower(): str(v).strip().lower()
                for k, v in seen.items()} if isinstance(seen, dict) else {}
        for row in rows:
            evidence = row["figure_evidence"]
            panel = (evidence.get("panel") or "main").lower()
            appearance = seen.get(panel)
            if appearance is None and len(seen) == 1 and len(panels) == 1:
                appearance = next(iter(seen.values()))
            appearance = appearance if appearance in APPEARANCES else None
            for measurement in row["measurements"]:
                agrees = _agreement(measurement["observation"], appearance)
                evidence["photo_check"] = {"model": vlm_model, "appearance": appearance,
                                           "agrees": agrees}
                if agrees is False:
                    stated = ("dissolved" if measurement["observation"] == "dissolved"
                              else "did not dissolve")
                    measurement["warnings"].append(
                        f"Photo cross-check disagrees: the text says the mixture {stated}, "
                        f"but the vision model read Figure {figure}"
                        f"{' panel ' + evidence['panel'] if evidence.get('panel') else ''} "
                        f"as {appearance.replace('_', ' ')}. The stated outcome was kept.")
    return calls


def _ask_vlm(prompt: str, image_path, vlm_model: str) -> str | None:
    from libs.figure.vlm_digitizer import call_vlm, encode_image_b64, normalize_vlm_model

    # A verdict per vial needs far less resolution than digitizing a curve.
    encoded = encode_image_b64(image_path, max_image_side=1024)
    if encoded is None:
        return None
    return call_vlm(normalize_vlm_model(vlm_model), prompt, encoded[0], encoded[1],
                    label=f"solubility photo {Path(image_path).name}")


def load_captions(paper_image_dir) -> list[dict]:
    path = Path(paper_image_dir) / "captions.json"
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return loaded if isinstance(loaded, list) else []


def mine_photo_solubility(paper_image_dir, texts=None, *, llm=None, openai_api_key=None,
                          vlm_model: str | None = None, mode: str | None = None,
                          context_text: str = "", doi: str | None = None,
                          captions=None, vlm=None) -> dict[str, Any] | None:
    """Gate, read the captions, cross-check. ``None`` when there is nothing.

    The returned record set carries ``source["photo_solubility"]`` with the
    figures considered and the number of model calls spent.
    """
    mode = mode if mode in MODES else photo_mode()
    if mode == "off":
        return None
    captions = captions if captions is not None else load_captions(paper_image_dir)
    candidates = find_candidates(captions, texts)
    if not candidates:
        return None
    result = mine_captions(candidates, llm=llm, openai_api_key=openai_api_key,
                           context_text=context_text, doi=doi)
    if result is None:
        return None
    vision_calls = 0
    if mode == "check" and vlm_model:
        vision_calls = cross_check(result, paper_image_dir, vlm_model, vlm=vlm)
    result["source"]["photo_solubility"] = {
        "mode": mode, "figures_considered": [c["figure"] for c in candidates],
        "text_calls": 1, "vision_calls": vision_calls}
    return result


__all__ = ["MODES", "cross_check", "find_candidates", "mine_captions", "mine_photo_solubility",
           "photo_mode"]
