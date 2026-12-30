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
from libs.figure.conductivity import label_records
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
    r"(?:coulombic|columbic)\s+efficienc(?:y|ies)|energy\s+efficienc(?:y|ies)|(?-i:\b(?:I|IC)?CEs?\b)|"
    r"initial\s+(?:discharge\s+)?capacity|specific\s+capacity|areal\s+capacity|"
    r"ionic\s+conduct|electronic\s+conduct|activation\s+energy|"
    r"diffusion\s+coefficient|diffusivity|viscosity|dielectric\s+constant|"
    r"electrochemical\s+(?:stability\s+)?window|oxidation\s+potential",
    re.IGNORECASE,
)

# °C, V and energies usually state a condition ("cycled at 25 °C", "between 2.5
# and 4.2 V") or some other quantity (a binding energy), so they count only
# right after a cue for a property measured in them: a characteristic
# temperature, a stability limit or window, an overpotential, or an activation
# energy.
_CONDITION_CUE_SPAN = 80
_OVERPOTENTIAL_CUE = r"\bover-?potentials?\b"
_ACTIVATION_CUE_RE = re.compile(
    r"\bactivation\s+(?:energ(?:y|ies)|barriers?)|\bdiffusion\s+(?:energy\s+)?barriers?",
    re.IGNORECASE)
_CONDITION_UNIT_CUES = {
    "°C": re.compile(
        r"(?:melting|boiling|flash|freezing|pour|cloud)\s+points?|glass\s+transition|\bT_?[gm]\b|"
        r"decomposition\s+temperatures?|decompos\w*|thermal(?:ly)?\s+stab\w*|"
        r"(?:thermal\s+)?runaway|onset\s+temperatures?|self-heating",
        re.IGNORECASE),
    "V": re.compile(
        r"(?:electrochemical|voltage|potential|stability|electrochemical\s+stability)\s+windows?|"
        r"window\s+(?:stability\s+)?(?:of|over|up\s+to|above)|\bESWs?\b|"
        r"(?:anodic|cathodic|oxidative|reductive|oxidation|reduction)\s+(?:stability|limit|potential)s?|"
        r"(?:oxidation|reduction)\s+onset|stable\s+(?:up\s+)?to|" + _OVERPOTENTIAL_CUE,
        re.IGNORECASE),
    "mV": re.compile(_OVERPOTENTIAL_CUE, re.IGNORECASE),
    "meV": _ACTIVATION_CUE_RE,
    "eV": _ACTIVATION_CUE_RE,
    "kJ/mol": _ACTIVATION_CUE_RE,
}

# A solubility is stated in a concentration unit, which is deliberately not a
# trigger unit (every "1 M LiPF6" recipe would qualify). It needs both a
# phrase that is about solubility and a concentration beside it.
_SOLUBILITY_CUE_RE = re.compile(
    r"solubilit(?:y|ies)|saturat(?:ion|ed)\s+(?:concentration|limit)|"
    r"\b(?:in)?soluble\s+(?:up\s+to|at|only)|\bdissolv\w*\s+(?:up\s+to|only)|"
    r"(?:not|n[’']t|hardly|barely|incompletely|only\s+partially)\s+(?:be\s+)?"
    r"(?:fully\s+|completely\s+)?dissolv|"
    # "The maximum concentration of NaBOB in TMP, that is 0.5 M", but not the
    # top of a tested range ("the highest concentration (3.4 M)").
    r"\bmaximum\s+(?:(?:achievable|attainable|possible|salt|molar)\s+){0,2}concentration\b"
    r"(?!\s+(?:investigated|used|tested|studied|measured|examined))|"
    # "a 0.6 M sample remained turbid", but not "turned turbid" on adding a reagent.
    r"\b(?:remain\w*|stay\w*|still|is|are|was|were|appear\w*)\s+(?:\w+\s+)?(?:turbid|cloudy|hazy)\b|"
    r"\bundissolved\b|"
    r"\b(?:requir|need)\w*\b[^.;]{0,40}\bto\s+(?:fully\s+|completely\s+)?dissolve\b",
    re.IGNORECASE,
)
_CONCENTRATION_RE = re.compile(
    r"\d(?:[.,]\d+)?\s*(?:M\b|m\b|mM\b|mol\s*(?:/|per)?\s*(?:L|l|dm|kg)|"
    r"g\s*(?:/|per)?\s*(?:100\s*)?(?:mL|ml|g|L)\b|g\s*L|mg\s*(?:/|per)?\s*mL|"
    r"wt\.?\s*%|mol\.?\s*%)"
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
# A full stop after these does not end a sentence: "... in Note S3 and
# Fig. S17)" must not be cut at "Fig." and lose the value that follows.
_ABBREVIATION_END_RE = re.compile(
    r"(?:\b(?:Figs?|Eqs?|Refs?|Nos?|Tab|Suppl|Ref|vs|ca|approx|al|resp|i\.e|e\.g|cf))\.$",
    re.IGNORECASE,
)


# A sentence ending in a superscript citation, "... than DFETHF.13 The next",
# which PDF text flattens so no whitespace follows the full stop. The letter
# before the stop keeps decimals ("1.2 M") and formulas ("Ni0.8Mn") intact.
_CITATION_END_RE = re.compile(r"(?<=[A-Za-z)][.!?])(\d{1,3}(?:[,–−-]\d{1,3})*)\s+(?=[A-Z])")

# The bracketed form, "... 10 mS cm−1.[15] According to ...", where the
# bracket rather than whitespace follows the stop. "Zhou et al.[25] The" is
# left alone: the stop there belongs to the abbreviation, not the sentence.
_BRACKET_CITATION_END_RE = re.compile(
    r"(?<=[.!?])(?<!\bal\.)(\[\d{1,3}(?:\s*[,–−-]\s*\d{1,3})*\])\s+(?=[A-Z])")


def split_sentences(text: str) -> list[str]:
    """Split ``text`` into sentences, keeping abbreviations like "Fig." inside."""
    sentences: list[str] = []
    marked = _BRACKET_CITATION_END_RE.sub("\\1\x00", _CITATION_END_RE.sub("\\1\x00", text))
    pieces = [piece
              for chunk in marked.split("\x00")
              for piece in _SENTENCE_SPLIT_RE.split(chunk)]
    for piece in pieces:
        if sentences and _ABBREVIATION_END_RE.search(sentences[-1]):
            sentences[-1] = f"{sentences[-1]} {piece}"
        else:
            sentences.append(piece)
    return sentences


def _unit_candidates(text: str):
    """Every unit-looking run that directly follows a number in ``text``."""
    for match in _NUM_UNIT_RE.finditer(text):
        tokens = match.group(1).split()
        for count in range(min(3, len(tokens)), 0, -1):
            yield " ".join(tokens[:count])


def _cued_condition_units(sentence: str) -> set[str]:
    """°C, V and energy values that a nearby cue marks as a property.

    "a melting point of 36.4 °C" and "a voltage window over 4.5 V" are
    measurements; "cycled at 25 °C between 2.5 and 4.2 V" is not. The cue
    must sit in the ``_CONDITION_CUE_SPAN`` characters before the number.
    """
    found: set[str] = set()
    for match in _NUM_UNIT_RE.finditer(sentence):
        tokens = match.group(1).split()
        before = sentence[max(0, match.start() - _CONDITION_CUE_SPAN):match.start()]
        # One token ("mV") or two ("kJ mol−1").
        for count in range(1, min(2, len(tokens)) + 1):
            unit = normalize_property_unit(" ".join(tokens[:count]))
            cue = _CONDITION_UNIT_CUES.get(unit)
            if cue and cue.search(before):
                found.add(unit)
    return found


def statement_score(sentence: str) -> int:
    """How strongly a sentence looks like it reports a measurement.

    One point per distinct property unit found next to a number (°C, V and
    energies only after a property cue), plus one for a percentage or a dimensionless
    value sitting beside a property cue, plus one for a concentration in a
    sentence about solubility. Zero means the sentence is not a candidate.
    """
    units = {
        normalised for candidate in _unit_candidates(sentence)
        if (normalised := normalize_property_unit(candidate)) in TRIGGER_UNITS
    }
    units |= _cued_condition_units(sentence)
    score = len(units)
    if _CUE_RE.search(sentence):
        if _PERCENT_RE.search(sentence):
            score += 1
        elif re.search(r"\bof\s+0?\.\d+", sentence):      # "a transference number of 0.56"
            score += 1
    if _SOLUBILITY_CUE_RE.search(sentence) and _CONCENTRATION_RE.search(sentence):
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
        for sentence in split_sentences(text):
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


# A sentence opening like this leans on the one before it for its subject:
# "The increase in average Li CE from 99.49% to 99.55% ..." names no cell.
_REFERS_BACK_RE = re.compile(
    r"^(?:the|this|these|those|such|its|their|specifically|correspondingly|accordingly|"
    r"consequently|similarly|in\s+(?:contrast|parallel|comparison|addition)|by\s+contrast|"
    r"moreover|furthermore|meanwhile|however|as\s+a\s+result|therefore|thus|here|"
    r"under\s+(?:this|these)|in\s+(?:this|these|both)\s+cases?)\b",
    re.IGNORECASE,
)


def antecedents(texts, sentences, max_chars: int = 400) -> dict[str, str]:
    """The text right before each harvested sentence that refers back to it.

    The harvester keeps only sentences with a number, so the sentence naming
    the cells or protocols ("we compared Cu||LFP pouch cells cycled under
    continuous operation and under a discharge-aging protocol") is not among
    them. For a sentence that opens by referring back, return up to the two
    sentences before it in the same paragraph, trimmed to ``max_chars``.
    """
    wanted = {s for s in sentences or [] if isinstance(s, str) and _REFERS_BACK_RE.match(s)}
    found: dict[str, str] = {}
    for text in texts or []:
        if not isinstance(text, str):
            continue
        clean = [re.sub(r"\s+", " ", s).strip() for s in split_sentences(text)]
        for index, sentence in enumerate(clean):
            if sentence in wanted and sentence not in found and index:
                before = " ".join(clean[max(0, index - 2):index])
                found[sentence] = before[-max_chars:]
    return found


# "Fig. 4b", "Figure 4", "Figs. 2c", "Supplementary Fig. 50", "Fig. S12a". Case
# matters for the panel letter only: "Fig. 4b" names panel b, "Fig. 4 B" none.
_FIGURE_REF_RE = re.compile(
    r"(?P<supp>(?:[Ss]upplementary|[Ss]uppl\.)\s+)?[Ff]ig(?:ure)?s?\.?\s*(?P<s>S)?(?P<num>\d+)"
    r"(?:\s*\(?(?P<panel>[a-z])\)?(?![A-Za-z]))?"
)


def _panel_part(caption: str, panel: str | None, max_chars: int) -> str:
    """The caption's title plus the description of ``panel``, within ``max_chars``.

    Captions read "Title. a First panel at 25 °C. b Second panel at −60 °C. c ...";
    a long caption cut at ``max_chars`` would lose a late panel's conditions.
    """
    caption = re.sub(r"\s+", " ", caption).strip()
    if len(caption) <= max_chars or not panel:
        return caption[:max_chars]
    marker = re.compile(rf"(?:(?<=[.;])\s+|\s\(?)\(?{panel}\)?\s+(?=[A-Z])")
    match = marker.search(caption)
    if not match:
        return caption[:max_chars]
    title = re.split(r"(?<=\.)\s", caption, maxsplit=1)[0][:200]
    following = re.compile(rf"(?:(?<=[.;])\s+|\s\(?)\(?{chr(ord(panel) + 1)}\)?\s+(?=[A-Z])")
    end = following.search(caption, match.end())
    part = caption[match.start():end.start() if end else len(caption)].strip()
    return f"{title} [...] {part}"[:max_chars]


def cited_captions(sentences, captions, *, supplementary: bool = False,
                   max_chars: int = 600) -> dict[str, str]:
    """The caption of each figure a sentence points to ("as shown in Fig. 4b").

    A sentence often reports a value and leaves its test conditions to the
    figure: "As shown in Fig. 4b, ... an average CE of 99.56%", while the
    caption says "b ... at 0.2 mA cm−2 ... at −60 °C". ``captions`` is the
    document's ``captions.json`` list (labels "Figure 4"). In an SI document
    (``supplementary``) only "Supplementary Fig. N"/"Fig. SN" references are
    its own figures; in the main text only plain "Fig. N" ones are.
    """
    by_number: dict[str, str] = {}
    for entry in captions or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("caption"), str):
            continue
        number = re.search(r"\d+", str(entry.get("label") or ""))
        if number and entry["caption"].strip():
            by_number.setdefault(number.group(0), entry["caption"])
    found: dict[str, str] = {}
    for sentence in sentences or []:
        if not isinstance(sentence, str) or sentence in found:
            continue
        parts, seen = [], set()
        for match in _FIGURE_REF_RE.finditer(sentence):
            if bool(match["supp"] or match["s"]) != supplementary:
                continue
            number, panel = match["num"], match["panel"]
            if (number, panel) in seen or number not in by_number:
                continue
            seen.add((number, panel))
            name = f"{'Supplementary ' if supplementary else ''}Fig. {number}{panel or ''}"
            parts.append(f"{name}: {_panel_part(by_number[number], panel, max_chars)}")
            if len(parts) == 2:
                break
        if parts:
            found[sentence] = " | ".join(parts)
    return found


def mine_statements(sentences, *, llm=None, openai_api_key: str | None = None,
                    context_text: str = "", batch_size: int = 5,
                    doi: str | None = None,
                    preceding: dict[str, str] | None = None,
                    captions: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Turn harvested sentences into measurement records.

    Sentences go to the model a few at a time: every record is a sizeable
    JSON object, and a sentence naming four electrolytes returns four of
    them, so a large batch overruns the model's output cap and comes back
    cut off mid-object. A batch whose answer cannot be parsed is split in
    half and retried, down to single sentences. Each batch after the first
    also sees the sentence before it, so "Among these electrolytes, ..."
    keeps its antecedent. ``preceding`` (see :func:`antecedents`) adds the
    paper's own text before a sentence that refers back, shown under it as
    context. ``captions`` (see :func:`cited_captions`) adds the caption of the
    figure a sentence cites, for test conditions the sentence leaves to it.
    Returns ``None`` when nothing could be mined.
    """
    preceding = preceding or {}
    captions = captions or {}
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
    pending = [(start, min(start + batch_size, len(sentences)))
               for start in range(0, len(sentences), batch_size)]
    while pending:
        start, end = pending.pop(0)
        batch = sentences[start:end]
        numbered = "\n".join(
            f"{i + 1}. {s}" + (f'\n   (context only -- the text before it: "{preceding[s]}")'
                               if preceding.get(s) else "")
            + (f'\n   (context only -- caption of the cited figure: "{captions[s]}")'
               if captions.get(s) else "")
            for i, s in enumerate(batch))
        if start > 0:
            numbered = (f"0. (context only -- the sentence before; emit no record "
                        f"for it) {sentences[start - 1]}\n{numbered}")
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
            truncated = getattr(llm, "_truncated", False)
            reason = "cut off at the output-token limit" if truncated else "not JSON"
            if end - start > 1:
                middle = (start + end) // 2
                logger.warning("Text-statement answer for sentences %d-%d was %s; "
                               "retrying in two halves.", start + 1, end, reason)
                pending[:0] = [(start, middle), (middle, end)]
                continue
            logger.error("Text-statement answer for sentence %d was %s. First 300 chars: %s",
                         start + 1, reason, str(raw_text)[:300])
            report_issue("text_statement_mining_failed",
                         f"In-text statement answer was {reason}",
                         doi=doi, details={"sentence": batch[0], "raw_head": str(raw_text)[:300]})
            continue

        if start > 0 and isinstance(parsed.get("rows"), list):
            # Sentence 0 was context and was already mined with the batch
            # before; a model that extracts it anyway would duplicate it.
            context = sentences[start - 1]
            parsed["rows"] = [row for row in parsed["rows"]
                              if not (isinstance(row, dict)
                                      and _same_sentence(row.get("statement"), context))]

        provenance = {"kind": "text", "label": "In-text statements",
                      "number": None, "caption": None, "footnotes": None,
                      "page": None, "source_kind": "text", "image": None}
        batch_result = normalize_records(
            label_records(parsed, caption_of=lambda statement: next(
                (c for s, c in captions.items() if _same_sentence(statement, s)), None)),
            provenance, method="text-llm")
        merged = batch_result if merged is None else _merge(merged, batch_result)

    if merged is None:
        return None
    merged["source"]["statement_count"] = len(sentences)
    annotate_smiles(merged, "in-text statements")
    logger.info("In-text statements: %d record(s), %d measurement(s) from %d sentence(s)",
                len(merged["rows"]), count_measurements(merged), len(sentences))
    return merged


def _same_sentence(quoted, sentence: str) -> bool:
    """True if ``quoted`` (a model's verbatim copy) is ``sentence`` or part of it."""
    if not isinstance(quoted, str):
        return False
    key = re.sub(r"[^a-z0-9]", "", quoted.lower())
    return len(key) >= 20 and key in re.sub(r"[^a-z0-9]", "", sentence.lower())


def _merge(left: dict, right: dict) -> dict:
    """Concatenate two batches' rows, re-indexing and pooling their warnings."""
    rows = list(left["rows"])
    for row in right["rows"]:
        row = dict(row, row_index=len(rows))
        rows.append(row)
    left["rows"] = rows
    left["warnings"] = list(dict.fromkeys(left["warnings"] + right["warnings"]))
    return left


def merge_record_sets(left: dict, right: dict) -> dict:
    """Append ``right``'s rows to ``left`` (e.g. caption-derived records to the
    in-text ones), keeping any provenance only ``right`` carries."""
    merged = _merge(left, right)
    for key, value in (right.get("source") or {}).items():
        merged["source"].setdefault(key, value)
    return merged


__all__ = ["TRIGGER_UNITS", "cited_captions", "harvest", "merge_record_sets", "mine_statements",
           "split_sentences", "statement_score"]
