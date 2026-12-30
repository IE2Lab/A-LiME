"""Read one table into measurement records.

The table's *content* arrives one of two ways and the reader follows it: a
PDF region rendered to a PNG goes to a vision model, parsed XML markup goes
to a text model. Everything after the model call — normalisation, unit
conversion, plausibility checks, SMILES — is the shared code in
``libs.records``, so a record means the same thing whichever path produced
it.

The vision path is the important one. PyMuPDF cannot segment a journal
table, and the PDF text layer fuses superscript citation markers into the
numbers ("78²¹" arrives as "7821"), so the rendered image is the only
representation where a value can be told from its reference.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from libs.figure.component_names import BATTERY_CHEMISTRIES
from libs.figure.conductivity import label_records
from libs.figure.property_names import PROPERTY_FOMS
from libs.figure.vlm_digitizer import call_vlm, encode_image_b64, normalize_vlm_model
from libs.llm import build_text_llm, parse_llm_json
from libs.monitor import report_issue
from libs.records import annotate_smiles, count_measurements, normalize_records
from libs.table.prompt import (PROMPT_TABLE_TEXT, PROMPT_TABLE_VLM, SCOPE_CONTINUATION_PAGE,
                               SCOPE_FIRST_PAGE, SCOPE_WHOLE_TABLE)

logger = logging.getLogger(__name__)


_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")
MAX_CONTEXT_CHARS = 6000
# How a cell was assembled. A table seldom shares a word with this paragraph
# ("Li|Cu half-cells"), so it is kept whatever the overlap.
_CELL_BUILD_RE = re.compile(r"\bseparators?\b", re.IGNORECASE)


def select_context(context_text: str, focus: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """The lines of ``context_text`` that concern this table, in their original order.

    A paper that builds Li and Mg cells describes them in separate paragraphs;
    cutting the text at a fixed length kept whichever came first. Lines are
    ranked by the words they share with ``focus`` (the table's label, caption,
    footnotes and cells), rare words counting most, and taken until
    ``max_chars`` is reached. Descriptions of a cell build come first, up to two
    thirds of the room: the model needs all of them to tell which one applies.
    Text that fits is returned unchanged.
    """
    if len(context_text) <= max_chars:
        return context_text
    lines = list(dict.fromkeys(line for line in context_text.splitlines() if line.strip()))
    words = [{w.lower() for w in _TERM_RE.findall(line) if len(w) > 1} for line in lines]
    seen_in = Counter(w for line in words for w in line)
    wanted = {w.lower() for w in _TERM_RE.findall(focus or "") if len(w) > 1}
    score = [sum(math.log((1 + len(lines)) / seen_in[w]) for w in line & wanted) for line in words]
    kept, room = {}, max_chars
    ranked = sorted(range(len(lines)), key=lambda i: (-score[i], i))
    for i in ranked:
        if _CELL_BUILD_RE.search(lines[i]) and room - len(lines[i]) >= max_chars // 3:
            kept[i] = lines[i]
            room -= len(lines[i]) + 1
    for i in ranked:
        if room < 200:
            break
        if i not in kept:
            kept[i] = lines[i][:room]
            room -= len(kept[i]) + 1
    return "\n".join(kept[i] for i in sorted(kept))


def context_block(context_text: str, max_chars: int = MAX_CONTEXT_CHARS, focus: str = "") -> str:
    """The paper-text block appended to a prompt, or nothing when there is none."""
    if not context_text:
        return ""
    context_text = select_context(context_text, focus, max_chars)
    return (
        "**Related paper text** (use it ONLY to complete something the table "
        "or its caption actually names — a salt concentration for a salt the "
        "table lists, a temperature the caption alludes to. Never add a filler, "
        "electrode or salt that the table does not mention just because the "
        "paper discusses it elsewhere. A cell build applies when the text assigns "
        "it to this table's kind of measurement or electrolyte (\"used for all "
        "average Coulombic efficiency measurements\"). When the paper builds "
        "several kinds of cell, take every detail from the one that applies and "
        "none from the others: the Li electrode, separator and electrolyte volume "
        "of a Li cell do not describe a cell with a Mg electrolyte):\n"
        f'"""\n{context_text}\n"""'
    )


def _choose_method(table, method: str) -> str | None:
    """Resolve ``auto`` and fall back when the chosen reader has no input."""
    chosen = method
    if chosen == "auto":
        chosen = "vlm" if table.image_path is not None else "text"
    if chosen == "vlm" and table.image_path is None:
        logger.info("%s has no rendered image; reading its markup instead.", table.label)
        chosen = "text"
    if chosen == "text" and not table.rows:
        if table.image_path is None:
            return None
        logger.info("%s has no parsed rows; reading its image instead.", table.label)
        chosen = "vlm"
    return chosen


def mine_table(table, *, method: str = "auto", vlm_model: str = "openai/gpt-4o",
               llm=None, openai_api_key: str | None = None,
               context_text: str = "", output_dir=None,
               retries: int = 1) -> dict[str, Any] | None:
    """Extract measurement records from one :class:`~libs.table.extract.TableSource`.

    ``method`` is ``"auto"`` (a rendered PDF region goes to the vision model,
    parsed XML markup to the text model), ``"vlm"``, or ``"text"``. Returns
    ``None`` when the model could not be called or its answer was not JSON;
    an empty ``rows`` list is a valid answer meaning the table holds no
    measurements.

    A failed or empty model call is retried ``retries`` times: the largest
    table of a paper is the one most likely to hit a timeout, and it is also
    the one with the most data in it.
    """
    chosen = _choose_method(table, method)
    if chosen is None:
        logger.info("%s has neither rows nor an image; skipping.", table.label)
        return None

    context = context_block(context_text, focus="\n".join(
        [table.label, table.caption or "", table.footnotes or "", table.as_text()]))
    model = None
    provenance = dict(table.provenance(), warnings=list(table.warnings))
    if chosen == "vlm":
        model = normalize_vlm_model(vlm_model)
        result = _read_images(table, model, context, provenance, retries)
        if result is None:
            return None
    else:
        prompt = PROMPT_TABLE_TEXT.format(
            label=table.label, caption=table.caption or "(none)",
            footnotes=table.footnotes or "(none)", table_text=table.as_text(),
            context_block=context,
            chemistry_vocab=", ".join(BATTERY_CHEMISTRIES),
            fom_vocab=", ".join(PROPERTY_FOMS),
        )
        llm = llm or build_text_llm(openai_api_key=openai_api_key)
        raw_text, error = None, None
        for attempt in range(1 + max(0, retries)):
            try:
                raw_text = llm.predict(prompt)
            except Exception as e:
                error = e
                logger.warning("Table mining call failed for %s (attempt %d): %s",
                               table.label, attempt + 1, e)
                continue
            if raw_text:
                break
        if not raw_text:
            report_issue("table_mining_failed",
                         f"LLM call failed for {table.label}: {error or 'empty answer'}",
                         details={"table": table.label, "error": str(error or "")})
            return None
        parsed = _parse(raw_text, table.label)
        if parsed is None:
            return None
        label_records(parsed, table.caption)
        result = normalize_records(parsed, provenance, method=f"table-{chosen}", model=model)
    annotate_smiles(result, table.label)

    if output_dir is not None:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        with open(output_dir / f"Table{table.number}_records.json", "w",
                  encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)

    logger.info("%s: %d row(s), %d measurement(s) via %s", table.label,
                len(result["rows"]), count_measurements(result), chosen)
    return result


def _parse(raw_text: str, label: str) -> dict | None:
    parsed = parse_llm_json(raw_text)
    if isinstance(parsed, dict):
        return parsed
    logger.error("Could not parse the model response for %s. First 400 chars: %s",
                 label, str(raw_text)[:400])
    report_issue("table_parse_failed",
                 f"Model response for {label} was not JSON",
                 details={"table": label, "response": str(raw_text)[:400]})
    return None


def _read_images(table, model: str, context: str, provenance: dict,
                 retries: int) -> dict[str, Any] | None:
    """Read a PDF table's image(s) with the vision model into one record set.

    A table printed over several pages has one image per page (each later
    one with the first page's header stitched on top), read one call at a
    time so every row stays legible; the rows are concatenated in page
    order and each keeps its ``page``. When the first page yields no record
    the table holds no measurements (its columns do not change from page to
    page), so the remaining pages are not sent. A later page that cannot be
    read leaves its rows out with a warning rather than losing the table.
    """
    images = table.images
    pages = table.pages or [table.page] * len(images)
    n_pages = len(images)
    merged = None
    for position, image_path in enumerate(images):
        if n_pages == 1:
            scope = SCOPE_WHOLE_TABLE
        elif position == 0:
            scope = SCOPE_FIRST_PAGE.format(n_pages=n_pages)
        else:
            scope = SCOPE_CONTINUATION_PAGE.format(page=position + 1, n_pages=n_pages)
        prompt = PROMPT_TABLE_VLM.format(
            scope_note=scope,
            label=table.label, caption=table.caption or "(none)",
            footnotes=table.footnotes or "(none)", context_block=context,
            chemistry_vocab=", ".join(BATTERY_CHEMISTRIES),
            fom_vocab=", ".join(PROPERTY_FOMS),
        )
        where = table.label if n_pages == 1 else f"{table.label} (page {pages[position]})"
        encoded = encode_image_b64(image_path, max_image_side=2000)
        raw_text = None
        if encoded is not None:
            b64_image, mime_type = encoded
            for attempt in range(1 + max(0, retries)):
                raw_text = call_vlm(model, prompt, b64_image, mime_type=mime_type,
                                    label=str(image_path))
                if raw_text:
                    break
                logger.warning("Vision model returned nothing for %s (attempt %d of %d).",
                               where, attempt + 1, 1 + max(0, retries))
            if not raw_text:
                report_issue("table_vlm_call_failed",
                             f"The vision model returned no answer for {where} "
                             f"after {1 + max(0, retries)} attempt(s); see the log for "
                             "the API error.",
                             details={"table": table.label, "model": model,
                                      "image": str(image_path)})
        parsed = _parse(raw_text, where) if raw_text else None
        if parsed is None:
            if merged is None:
                return None
            merged["warnings"].append(
                f"Page {pages[position]} of this table could not be read; its rows are missing.")
            continue
        label_records(parsed, table.caption)
        part = normalize_records(parsed, provenance, method="table-vlm", model=model)
        if n_pages > 1:
            for row in part["rows"]:
                row["page"] = pages[position]
        if merged is None:
            merged = part
            if n_pages > 1 and not part["rows"]:
                logger.info("%s: no records on its first page; the %d continuation "
                            "page(s) are not read.", table.label, n_pages - 1)
                break
            continue
        offset = len(merged["rows"])
        for row in part["rows"]:
            row["row_index"] += offset
        merged["rows"].extend(part["rows"])
        known = set(merged["warnings"])
        merged["warnings"].extend(
            f"Page {pages[position]}: {w}" for w in part["warnings"]
            if w not in known and w not in provenance["warnings"])
    return merged


__all__ = ["mine_table", "context_block", "select_context"]
