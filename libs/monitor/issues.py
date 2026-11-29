"""Issue reporting for A-LiME extraction runs.

The extraction code is deliberately forgiving: a PubChem lookup that finds
nothing, a figure that will not digitize, a caption the LLM cannot parse — none
of those should abort a paper, so they are caught and logged. That is right for
a one-off run you are watching, but in an unattended periodic run those
messages scroll past into a log file nobody reads.

``report_issue`` gives that same code one line to record a structured, queryable
failure. The reporting agent (``libs.monitor.agent``) then reads a run's issues
and tells you what actually needs attention.

Adding a new failure type is two steps: register it in ``ISSUE_KINDS``, then
call ``report_issue`` from wherever it is detected.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from .store import Store

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IssueKind:
    """Metadata for one class of failure.

    ``important`` marks kinds the agent should always surface, even when a run
    produced a lot of noise — these are the ones that mean the extracted
    database is missing or wrong, rather than merely incomplete.
    """

    key: str
    label: str
    default_severity: str = "warning"
    important: bool = True
    hint: str = ""


# ── Registry — add new failure types here ────────────────────────────────
ISSUE_KINDS: dict[str, IssueKind] = {
    'unit_repaired': IssueKind('unit_repaired', 'Unit interpretation verified from source',
                              default_severity='info', important=False,
                              hint='Original quantities are preserved; deterministic converters use the verified effective unit.'),
    'unit_repair_needs_review': IssueKind('unit_repair_needs_review', 'Unit interpretation needs review',
                              hint='See candidate-specific unit_repair diagnostics and evidence in extracted_data.json.'),
    'unit_repair_failed': IssueKind('unit_repair_failed', 'Unit repair step failed',
                              hint='The optional unit-repair step failed; inspect the saved extraction and diagnostics.'),
    "smiles_lookup_failed": IssueKind(
        key="smiles_lookup_failed",
        label="SMILES conversion failed",
        default_severity="warning",
        hint="Chemical name could not be resolved to a structure via PubChem. "
             "Usually a non-standard or abbreviated name (e.g. 'FEC', "
             "'1M LiPF6 in EC/DEC'); consider adding it to "
             "libs/SMILES/smiles_dict.json as an exception mapping.",
    ),
    "smiles_lookup_unavailable": IssueKind(
        key="smiles_lookup_unavailable",
        label="SMILES lookup unavailable",
        default_severity="error",
        hint="The whole SMILES step failed (import error, PubChem unreachable). "
             "Every chemical in this paper is missing its structure.",
    ),
    "smiles_from_figure_structure": IssueKind(
        key="smiles_from_figure_structure",
        label="SMILES read from a structure drawing",
        default_severity="info",
        important=False,
        hint="A name that failed lookup was matched to a structure drawn in one of "
             "the paper's figures (mol2sm/DECIMER). Such SMILES are marked "
             "smiles_source=figure_structure; spot-check them against "
             "<paper>/structures/<Figure>/review.html. They supersede the earlier "
             "smiles_lookup_failed issue for the same name.",
    ),
    "smiles_repaired": IssueKind(
        key="smiles_repaired",
        label="SMILES repaired from the paper text",
        default_severity="info",
        important=False,
        hint="A name that failed lookup was resolved by the repair step (libs/repair) "
             "from a definition the paper states, or classed as not a single molecule "
             "(polymer, ceramic, mixture). Marked smiles_source=repair with the quote in "
             "smiles_evidence. It supersedes the earlier smiles_lookup_failed issue for "
             "the same name and paper.",
    ),
    "smiles_repair_failed": IssueKind(
        key="smiles_repair_failed",
        label="SMILES repair step failed",
        default_severity="warning",
        hint="The repair step raised an error; the paper was saved without it.",
    ),
    "smiles_repair_needs_review": IssueKind(
        key="smiles_repair_needs_review",
        label="SMILES repair needs a person",
        default_severity="warning",
        hint="The repair step found a structure for a name but a check failed: sources "
             "disagree, the charges do not balance, a hydrate formula does not match, or "
             "only part of the paper's name converts. Nothing was stored; confirm the "
             "structure and add it to data/solvent_salt_list.csv or libs/SMILES/smiles_dict.json.",
    ),
    "structure_recognition_failed": IssueKind(
        key="structure_recognition_failed",
        label="Structure recognition failed",
        default_severity="warning",
        important=False,
        hint="The mol2sm worker could not process a figure. See "
             "mol2sm/.cache/worker.log; a missing or broken mol2sm/.venv stops "
             "the step for the whole paper.",
    ),
    "download_failed": IssueKind(
        key="download_failed",
        label="Paper download failed",
        default_severity="error",
        hint="Publisher API or Open Access URL did not return usable content.",
    ),
    "search_window_truncated": IssueKind(
        key="search_window_truncated",
        label="Search returned fewer papers than the window contains",
        default_severity="warning",
        hint="rows_per_topic cut the result set off. Because results are sorted "
             "newest-first, the papers beyond the cap are the OLDER ones in the "
             "window, and they will rank below newer papers on every later run "
             "too — so they are never seen. Either raise rows_per_topic, "
             "shorten lookback_days, or narrow the topic.",
    ),
    "no_target_figures": IssueKind(
        key="no_target_figures",
        label="No target figures identified",
        default_severity="info",
        important=False,
        hint="CaptionMiner found no cycling-performance figures. Often correct "
             "(the paper has none), but a cluster of these can mean the "
             "caption prompt is failing.",
    ),
    "caption_mining_failed": IssueKind(
        key="caption_mining_failed",
        label="Figure selection failed",
        default_severity="warning",
        hint="CaptionMiner got no usable answer from the model (unparseable reply "
             "or failed call), so no figure was digitized. This says nothing "
             "about whether the paper has target figures; run it again.",
    ),
    "digitization_failed": IssueKind(
        key="digitization_failed",
        label="Figure digitization failed",
        default_severity="warning",
        hint="A figure was identified as a target but produced no data series.",
    ),
    "experimental_merge_failed": IssueKind(
        key="experimental_merge_failed",
        label="Experimental-section merge failed",
        default_severity="warning",
        hint="All_ExperimentalMiner raised while enriching the figure summaries "
             "with the experimental section, usually because the model's JSON "
             "did not match the expected shape. The digitized figures were "
             "kept; only the text_extraction block fell back to the caption "
             "summaries.",
    ),
    "extraction_failed": IssueKind(
        key="extraction_failed",
        label="Extraction raised an error",
        default_severity="error",
        hint="Unhandled exception during the extraction pipeline.",
    ),
    "kg_validation": IssueKind(
        key="kg_validation",
        label="Knowledge graph SHACL validation reported problems",
        default_severity="info",
        important=False,
        hint="The merged graph breaks a shape in ontology/alime-shapes.ttl (a salt "
             "without a concentration, a chemical without SMILES, ...). Run "
             "`python build_knowledge_graph.py --validate` for the list; fixes "
             "belong on the extraction side, the graph only reports them.",
    ),
    "kg_build_failed": IssueKind(
        key="kg_build_failed",
        label="Knowledge graph could not be built",
        default_severity="warning",
        hint="extracted_data.json was written but its knowledge_graph.ttl was "
             "not. The JSON is intact; rebuild with "
             "`python build_knowledge_graph.py <path/to/extracted_data.json>` "
             "after fixing the cause.",
    ),
    "extraction_sync_failed": IssueKind(
        key="extraction_sync_failed",
        label="Extracted content not mirrored into the database",
        default_severity="warning",
        hint="The files on disk are intact; only data/alime.db's content tables are behind. "
             "Re-sync with `python -m libs.monitor.extractions sync` after fixing the cause.",
    ),
}


def register_issue_kind(kind: IssueKind) -> None:
    """Register a new failure type at runtime (for code outside this package)."""
    ISSUE_KINDS[kind.key] = kind


# ── Run context ──────────────────────────────────────────────────────────
# Set once per run/paper so deep-in-the-stack callers (the SMILES lookup
# inside the VLM digitizer, for instance) do not need the DOI threaded
# through every intermediate function signature.

_current_run_id: ContextVar[int | None] = ContextVar("alime_run_id", default=None)
_current_doi: ContextVar[str | None] = ContextVar("alime_doi", default=None)

_store: Store | None = None


def monitoring_enabled() -> bool:
    return os.getenv("A_LIME_MONITOR", "on").lower() not in {"off", "0", "false"}


def bind_store(store: Store | None) -> None:
    """Attach the store that ``report_issue`` writes to."""
    global _store
    _store = store


def get_store() -> Store | None:
    """Return the bound store, lazily creating the default one."""
    global _store
    if not monitoring_enabled():
        return None
    if _store is None:
        try:
            _store = Store()
        except Exception as e:  # pragma: no cover - never break extraction
            logger.warning("Could not open the A-LiME monitor database: %s", e)
            return None
    return _store


@contextmanager
def run_context(run_id: int | None = None, doi: str | None = None):
    """Bind a run id and/or DOI for the duration of the block."""
    run_token = _current_run_id.set(run_id) if run_id is not None else None
    doi_token = _current_doi.set(doi) if doi is not None else None
    try:
        yield
    finally:
        if doi_token is not None:
            _current_doi.reset(doi_token)
        if run_token is not None:
            _current_run_id.reset(run_token)


def current_run_id() -> int | None:
    return _current_run_id.get()


def current_doi() -> str | None:
    return _current_doi.get()


# ── Reporting ────────────────────────────────────────────────────────────

def report_issue(kind: str, message: str, doi: str | None = None,
                 details: dict | None = None, severity: str | None = None) -> None:
    """Record one failure. Never raises — reporting must not break extraction.

    ``doi`` and the run id default to the enclosing ``run_context``.
    """
    spec = ISSUE_KINDS.get(kind)
    if spec is None:
        # An unregistered kind is still worth recording; treat it as a warning.
        logger.debug("Reporting unregistered issue kind %r", kind)
    resolved_severity = severity or (spec.default_severity if spec else "warning")

    log_at = {
        "error": logging.ERROR,
        "warning": logging.WARNING,
        "info": logging.INFO,
    }.get(resolved_severity, logging.WARNING)
    logger.log(log_at, "[%s] %s%s", kind, message,
               f" (doi={doi or current_doi()})" if (doi or current_doi()) else "")

    store = get_store()
    if store is None:
        return

    try:
        store.add_issue(
            kind=kind,
            message=message,
            doi=doi or current_doi(),
            severity=resolved_severity,
            details=details,
            run_id=current_run_id(),
        )
    except Exception as e:  # pragma: no cover - never break extraction
        logger.warning("Could not record issue %r: %s", kind, e)
