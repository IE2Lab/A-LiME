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
from pathlib import Path
from typing import Any

from libs.figure.component_names import BATTERY_CHEMISTRIES
from libs.figure.property_names import PROPERTY_FOMS
from libs.figure.vlm_digitizer import call_vlm, encode_image_b64, normalize_vlm_model
from libs.llm import build_text_llm, parse_llm_json
from libs.monitor import report_issue
from libs.records import annotate_smiles, count_measurements, normalize_records
from libs.table.prompt import PROMPT_TABLE_TEXT, PROMPT_TABLE_VLM

logger = logging.getLogger(__name__)


def context_block(context_text: str, max_chars: int = 3000) -> str:
    """The paper-text block appended to a prompt, or nothing when there is none."""
    if not context_text:
        return ""
    return (
        "**Related paper text** (use it ONLY to complete something the table "
        "or its caption actually names — a salt concentration for a salt the "
        "table lists, a temperature the caption alludes to. Never add a filler, "
        "electrode or salt that the table does not mention just because the "
        "paper discusses it elsewhere):\n"
        f'"""\n{context_text[:max_chars]}\n"""'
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

    context = context_block(context_text)
    model = None
    if chosen == "vlm":
        prompt = PROMPT_TABLE_VLM.format(
            label=table.label, caption=table.caption or "(none)",
            footnotes=table.footnotes or "(none)", context_block=context,
            chemistry_vocab=", ".join(BATTERY_CHEMISTRIES),
            fom_vocab=", ".join(PROPERTY_FOMS),
        )
        encoded = encode_image_b64(table.image_path, max_image_side=2000)
        if encoded is None:
            return None
        b64_image, mime_type = encoded
        model = normalize_vlm_model(vlm_model)
        raw_text = None
        for attempt in range(1 + max(0, retries)):
            raw_text = call_vlm(model, prompt, b64_image, mime_type=mime_type,
                                label=str(table.image_path))
            if raw_text:
                break
            logger.warning("Vision model returned nothing for %s (attempt %d of %d).",
                           table.label, attempt + 1, 1 + max(0, retries))
        if not raw_text:
            report_issue("table_vlm_call_failed",
                         f"The vision model returned no answer for {table.label} "
                         f"after {1 + max(0, retries)} attempt(s); see the log for "
                         "the API error.",
                         details={"table": table.label, "model": model,
                                  "image": str(table.image_path)})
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
    parsed = parse_llm_json(raw_text)
    if not isinstance(parsed, dict):
        logger.error("Could not parse the model response for %s. First 400 chars: %s",
                     table.label, str(raw_text)[:400])
        report_issue("table_parse_failed",
                     f"Model response for {table.label} was not JSON",
                     details={"table": table.label, "response": str(raw_text)[:400]})
        return None

    provenance = dict(table.provenance(), warnings=list(table.warnings))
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


__all__ = ["mine_table", "context_block"]
