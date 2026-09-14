"""Find and mine the sentences that state a measured value.

Most numbers a paper reports never reach a figure. "...achieved an improved
ionic conductivity of 3.6 × 10⁻⁴ S cm⁻¹", "...up to 2.3 × 10⁻⁴ S cm⁻¹ at
30 °C", "...a high Li⁺ transference number of 0.56" are measurements with a
material attached, and in a review they may be the only measurements there
are.

Harvesting is deterministic and free: a sentence qualifies when it contains
a number immediately followed by a unit that belongs to a measured property
(S/cm, mAh/g, mPa·s, ...), or a percentage/dimensionless value next to a
property cue. Only the survivors are sent to a model, one batched call for
every ~20 sentences, so the whole step costs a call or two per paper rather
than one per paragraph.

The same shape of record comes back as from a table, including
``cited_reference``: in a review, "Lin et al. developed ... 3.6 × 10⁻⁴
S cm⁻¹" is somebody else's result and must not be attributed to the paper
being read.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from libs.figure.component_names import BATTERY_CHEMISTRIES
from libs.figure.property_names import PROPERTY_FOMS
from libs.figure.property_units import normalize_property_unit
from libs.llm import build_text_llm, parse_llm_json
from libs.monitor import report_issue
from libs.records import annotate_smiles, count_measurements, normalize_records
from libs.text.prompt import PROMPT_TEXT_STATEMENTS

logger = logging.getLogger(__name__)

# Units that only ever belong to a measured property. Temperature, time and
# concentration units are deliberately absent: they state a *condition*, and
# including them selects most of the paper.
TRIGGER_UNITS = frozenset({
    "S/cm", "mS/cm", "µS/cm", "S/m", "mS/m",
    "mAh/g", "Ah/g", "mAh/cm2", "mAh/cm3", "mAh",
    "F/g", "F/cm2", "F/cm3", "mF/cm2",
    "Wh/kg", "Wh/L", "W/kg", "W/L", "mWh/cm2", "mW/cm2",
    "cm2/s", "m2/s", "mPa.s", "Pa.s",
    "ohm", "kohm", "ohm.cm2", "ohm.cm",
    "W/m/K", "m2/g",
})

# Properties with no unit, or only "%", need a cue word to be recognisable.
_CUE_RE = re.compile(
    r"transference\s+number|transport\s+number|\bt\s*\+|\bt_?Li\b|"
    r"capacity\s+retention|capacitance\s+retention|retention\s+of|"
    r"coulombic\s+efficiency|columbic\s+efficiency|energy\s+efficiency|"
    r"initial\s+(?:discharge\s+)?capacity|specific\s+capacity|areal\s+capacity|"
    r"ionic\s+conduct|electronic\s+conduct|activation\s+energy|"
    r"diffusion\s+coefficient|diffusivity|viscosity|dielectric\s+constant|"
    r"electrochemical\s+(?:stability\s+)?window|oxidation\s+potential",
    re.IGNORECASE,
)

_NUMBER = (
    r"[<>≈~∼≥≤]?\s*\d+(?:[.,]\d+)?"
    r"(?:\s*[×x✕]\s*10\s*[\^]?\s*[-−–+]?[\d⁰¹²³⁴⁵⁶⁷⁸⁹]+"
    r"|\s*10\s*[-−–+][\d⁰¹²³⁴⁵⁶⁷⁸⁹]+"
    r"|[eE][-+]?\d+)?"
)
# A number followed by up to three unit-ish tokens; which of them actually
# form the unit is decided by ``normalize_property_unit``, not by the regex.
_NUM_UNIT_RE = re.compile(
    _NUMBER + r"\s*((?:[A-Za-zΩΩµμ%°][A-Za-zΩΩµμ%°0-9·⋅/^⁻⁰¹²³⁴⁵⁶⁷⁸⁹\-−–]*\s*){1,3})"
)
_PERCENT_RE = re.compile(r"\d+(?:[.,]\d+)?\s*%")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[«\"'])")


def _unit_candidates(text: str):
    """Every unit-looking run that directly follows a number in ``text``."""
    for match in _NUM_UNIT_RE.finditer(text):
        tokens = match.group(1).split()
        for count in range(min(3, len(tokens)), 0, -1):
            yield " ".join(tokens[:count])


def statement_score(sentence: str) -> int:
    """How strongly a sentence looks like it reports a measurement.

    One point per distinct property unit found next to a number, plus one for
    a percentage or a dimensionless value sitting beside a property cue.
    Zero means the sentence is not a candidate.
    """
    units = {
        normalised for candidate in _unit_candidates(sentence)
        if (normalised := normalize_property_unit(candidate)) in TRIGGER_UNITS
    }
    score = len(units)
    if _CUE_RE.search(sentence):
        if _PERCENT_RE.search(sentence):
            score += 1
        elif re.search(r"\bof\s+0?\.\d+", sentence):      # "a transference number of 0.56"
            score += 1
    return score


def harvest(texts, max_statements: int = 40, max_chars: int = 500) -> list[str]:
    """Candidate measurement sentences from a paper's paragraphs, in order.

    Sentences are ranked by :func:`statement_score` so that, when a paper has
    more candidates than the budget allows, the ones carrying the most
    measurements survive; the survivors are then returned in document order.
    """
    scored: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for position, text in enumerate(texts or []):
        if not isinstance(text, str):
            continue
        for sentence in _SENTENCE_SPLIT_RE.split(text):
            sentence = re.sub(r"\s+", " ", sentence).strip()
            if not (20 <= len(sentence) <= max_chars):
                continue
            key = sentence.lower()
            if key in seen:
                continue
            score = statement_score(sentence)
            if score <= 0:
                continue
            seen.add(key)
            scored.append((score, position, sentence))

    scored.sort(key=lambda item: (-item[0], item[1]))
    top = sorted(scored[:max_statements], key=lambda item: item[1])
    return [sentence for _score, _position, sentence in top]


def mine_statements(sentences, *, llm=None, openai_api_key: str | None = None,
                    context_text: str = "", batch_size: int = 20,
                    doi: str | None = None) -> dict[str, Any] | None:
    """Turn harvested sentences into measurement records.

    Sentences are sent in batches so a long paper stays within one prompt's
    comfortable size; the batches are merged into a single record set.
    Returns ``None`` when nothing could be mined at all.
    """
    sentences = [s for s in (sentences or []) if isinstance(s, str) and s.strip()]
    if not sentences:
        return None

    llm = llm or build_text_llm(openai_api_key=openai_api_key)
    context_block = ""
    if context_text:
        context_block = (
            "**Experimental context** (use it to complete an electrolyte "
            "composition a sentence only names in shorthand):\n"
            f'"""\n{context_text[:2500]}\n"""'
        )

    merged: dict[str, Any] | None = None
    for start in range(0, len(sentences), batch_size):
        batch = sentences[start:start + batch_size]
        numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(batch))
        prompt = PROMPT_TEXT_STATEMENTS.format(
            statements=numbered, context_block=context_block,
            fom_vocab=", ".join(PROPERTY_FOMS),
            chemistry_vocab=", ".join(BATTERY_CHEMISTRIES),
        )
        try:
            raw_text = llm.predict(prompt)
        except Exception as e:
            logger.error("Text-statement mining call failed: %s", e)
            report_issue("text_statement_mining_failed",
                         f"LLM call failed while mining in-text values: {e}",
                         doi=doi, details={"error": str(e), "batch_start": start})
            continue

        parsed = parse_llm_json(raw_text)
        if not isinstance(parsed, dict):
            logger.error("Text-statement response was not JSON. First 300 chars: %s",
                         str(raw_text)[:300])
            continue

        provenance = {"kind": "text", "label": "In-text statements",
                      "number": None, "caption": None, "footnotes": None,
                      "page": None, "source_kind": "text", "image": None}
        batch_result = normalize_records(parsed, provenance, method="text-llm")
        merged = batch_result if merged is None else _merge(merged, batch_result)

    if merged is None:
        return None
    merged["source"]["statement_count"] = len(sentences)
    annotate_smiles(merged, "in-text statements")
    logger.info("In-text statements: %d record(s), %d measurement(s) from %d sentence(s)",
                len(merged["rows"]), count_measurements(merged), len(sentences))
    return merged


def _merge(left: dict, right: dict) -> dict:
    """Concatenate two batches' rows, re-indexing and pooling their warnings."""
    rows = list(left["rows"])
    for row in right["rows"]:
        row = dict(row, row_index=len(rows))
        rows.append(row)
    left["rows"] = rows
    left["warnings"] = list(dict.fromkeys(left["warnings"] + right["warnings"]))
    return left


__all__ = ["TRIGGER_UNITS", "harvest", "mine_statements", "statement_score"]
