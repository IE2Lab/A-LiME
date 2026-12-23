"""Prefect flow that runs A-LiME on a schedule and keeps the database growing.

What this adds over ``python run_search_and_extract.py``:

- **Dedup**: papers already extracted are never downloaded again, so a run that
  finds nothing new costs one search call and no LLM tokens.
- **Per-paper retries**: a transient publisher API error retries that paper with
  backoff instead of taking down the whole run.
- **Isolation**: one paper failing hard does not stop the other papers.
- **Reporting**: the monitoring agent summarises what needs attention at the end
  (failed SMILES conversions, download failures, …).

Run it once, right now::

    python flows/alime_flow.py --once

Choose the models and what to read from each paper (the same flags as
``download_and_extract.py``)::

    python flows/alime_flow.py --once --llm-backend openai \
        --llm-model gpt-5-mini --vlm-model openai/gpt-5-mini \
        --sources figures,tables,text

    python flows/alime_flow.py --once --llm-backend ollama \
        --llm-model llama3.1 --vlm-model llama3.2-vision

    python flows/alime_flow.py --once --llm-backend openrouter \
        --llm-model anthropic/claude-sonnet-4.5 --vlm-model google/gemini-2.5-flash

Seed the database once from the whole start_year-end_year catalogue (papers
over --max-papers wait in the backlog; later runs take --backlog-per-run of
them each)::

    python flows/alime_flow.py --once --search-mode backfill --max-papers 20

Serve it on a schedule (long-running process; Ctrl-C to stop)::

    python flows/alime_flow.py --serve --cron "0 3 * * *"     # 03:00 daily
    python flows/alime_flow.py --serve --every-days 3 --anchor 2026-11-29T03:00

API keys still come from ``.env``. The LLM backend and models default to the
``A_LIME_LLM_*`` variables there as well; ``--llm-backend``, ``--llm-model``,
``--vlm-model`` and ``--llm-base-url`` override them for a run — see README.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

# The extraction pipeline writes to paths relative to the project root
# (elsevier_LMB_image/, data/, reports/ …), so anchor the process there
# regardless of where the flow was launched from.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

import requests  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from prefect import flow, get_run_logger, task  # noqa: E402
from prefect.task_runners import ThreadPoolTaskRunner  # noqa: E402

from libs.crawling.manuscript import NoOpenAccessPDF  # noqa: E402
from libs.crawling.wiley_download import WileyDownloadError  # noqa: E402
from download_and_extract import EntitlementError  # noqa: E402
from libs.kg import build_corpus, resolve_store_dir  # noqa: E402
from libs.monitor import Store, report_issue, run_context  # noqa: E402
from libs.monitor.agent import report_run  # noqa: E402
from run_search_and_extract import (  # noqa: E402
    configure_llm_backend,
    extract_one,
    parse_sources,
    plan_route,
    SEARCH_MODES,
    search_papers_stage,
)

# Load .env from the project root explicitly: python-dotenv's search starts at
# the *calling file's* directory, and this module lives one level down.
load_dotenv(PROJECT_ROOT / ".env")


# Backlog papers (found by earlier searches, not yet extracted) added to each
# run on top of its own new papers. See alime_flow's ``backlog_per_run``.
DEFAULT_BACKLOG_PER_RUN = 10


# ── LLM backend and model selection ──────────────────────────────────────

# Backends whose text LLM is an OpenAI-style API (or an external command); all
# of them use a litellm model id for the vision model. See libs/llm/client.py.
# OpenRouter is its own family: its model ids (``openai/gpt-5-mini``) name the
# vendor, and both text and vision go to OpenRouter (libs/llm/openrouter.py).
_HOSTED_BACKENDS = {"openai", "openai-compatible", "langchain", "command"}
LLM_BACKENDS = ("openai", "openai-compatible", "ollama", "openrouter", "command")

# Per-backend defaults when neither the command line nor .env names a model.
# The hosted vision default matches run_search_and_extract.py.
DEFAULT_MODELS = {
    "ollama": {"text": "llama3.1", "vlm": "llama3.2-vision",
               "base_url": "http://localhost:11434"},
    "hosted": {"text": "gpt-5-mini", "vlm": "openai/gpt-5-mini",
               "base_url": None},
    "openrouter": {"text": "openai/gpt-5-mini", "vlm": "openai/gpt-5-mini",
                   "base_url": None},
}


def _backend_family(backend: str) -> str:
    return backend if backend in {"ollama", "openrouter"} else "hosted"


def resolve_llm_config(llm_backend: str | None = None,
                       llm_model: str | None = None,
                       vlm_model: str | None = None,
                       llm_base_url: str | None = None,
                       env: dict | None = None) -> dict:
    """Decide the backend, text model, vision model and base URL for a run.

    Explicit values win, then ``.env`` (``A_LIME_LLM_BACKEND``,
    ``A_LIME_LLM_MODEL``, ``A_LIME_VLM_MODEL``, ``A_LIME_LLM_BASE_URL``), then
    ``DEFAULT_MODELS``.

    The model names in ``.env`` belong with the backend written next to them:
    an Ollama tag such as ``qwen3.6:35b`` is not an OpenAI model id, and the
    Ollama URL is not an OpenAI endpoint. So when the backend is switched on
    the command line to a different kind, those ``.env`` values are left out
    and the new backend's defaults apply unless a model is also given
    explicitly. Switching between hosted backends (``openai`` ⇄
    ``openai-compatible``) keeps them.

    Returns ``{"backend", "text_model", "vlm_model", "base_url"}``. For
    Ollama the vision model is the bare tag (no ``ollama/`` prefix);
    ``configure_llm_backend`` adds it. For OpenRouter both models are
    OpenRouter ids (``openai/gpt-5-mini``) and ``configure_llm_backend`` adds
    the ``openrouter/`` prefix to the vision one; its endpoint is fixed, so
    ``base_url`` is ``None``.
    """
    env = os.environ if env is None else env
    env_backend = (env.get("A_LIME_LLM_BACKEND") or "openai").lower()
    backend = (llm_backend or env_backend).lower()
    if backend not in _HOSTED_BACKENDS and backend not in {"ollama", "openrouter"}:
        raise ValueError(
            f"Unsupported LLM backend '{backend}'. "
            f"Use one of: {', '.join(LLM_BACKENDS)}."
        )
    if backend == "openrouter" and llm_base_url:
        raise ValueError("--llm-base-url does not apply to the openrouter backend; "
                         "its endpoint is fixed.")

    env_applies = _backend_family(backend) == _backend_family(env_backend)
    defaults = DEFAULT_MODELS[_backend_family(backend)]

    def pick(explicit, env_name, default):
        if explicit:
            return explicit
        if env_applies and env.get(env_name):
            return env[env_name]
        return default

    text_model = pick(llm_model, "A_LIME_LLM_MODEL", defaults["text"])
    vision_model = pick(vlm_model, "A_LIME_VLM_MODEL", defaults["vlm"])
    base_url = (None if backend == "openrouter"
                else pick(llm_base_url, "A_LIME_LLM_BASE_URL", defaults["base_url"]))

    if backend == "ollama" and vision_model.startswith("ollama/"):
        vision_model = vision_model[len("ollama/"):]

    return {"backend": backend, "text_model": text_model,
            "vlm_model": vision_model, "base_url": base_url}


def apply_llm_config(config: dict) -> str:
    """Configure the text miners and the VLM digitizer from ``config``.

    Returns the litellm model id for the vision model. The text miners read
    their backend from ``A_LIME_LLM_*`` at call time (``libs/llm/client.py``),
    so the resolved values are written there — for hosted backends too, which
    ``configure_llm_backend`` leaves alone: without this, a ``.env`` set to
    Ollama would still win over ``--llm-backend openai``.
    """
    if config["backend"] != "ollama":
        os.environ["A_LIME_LLM_BACKEND"] = config["backend"]
        os.environ["A_LIME_LLM_MODEL"] = config["text_model"]
        if config["base_url"]:
            os.environ["A_LIME_LLM_BASE_URL"] = config["base_url"]
        else:
            os.environ.pop("A_LIME_LLM_BASE_URL", None)
    vlm_model = configure_llm_backend(
        config["backend"],
        ollama_text_model=config["text_model"],
        ollama_vlm_model=config["vlm_model"],
        ollama_base_url=config["base_url"] or DEFAULT_MODELS["ollama"]["base_url"],
        default_vlm_model=config["vlm_model"],
    )
    # Text on Ollama but figures on a hosted vision model: a model id that
    # already names its litellm provider (``anthropic/...``) is used as given.
    if config["backend"] == "ollama" and "/" in config["vlm_model"]:
        return config["vlm_model"]
    return vlm_model


def _api_keys() -> dict:
    """Read publisher API keys from the environment.

    Read inside tasks rather than passed as parameters — Prefect persists task
    parameters, and secrets do not belong in the run database.
    """
    return {
        "elsevier": os.getenv("ELSEVIER_API_KEY"),
        "wiley": os.getenv("TDM_API_KEY"),
        "springer": os.getenv("SPRINGER_API_KEY"),
    }


# HTTP statuses that waiting will not change: the key is rejected (401), the
# site refuses programmatic access (403), or the resource is gone (404, 410).
_PERMANENT_HTTP_STATUSES = {401, 403, 404, 410}


def _retry_unless_permanent(task, task_run, state) -> bool:
    """Prefect ``retry_condition_fn``: don't burn the retry delays on errors
    that cannot succeed later. A publisher's 403 is the same five minutes on,
    and so is a TDM "access denied from IP" or an Elsevier metadata-only
    answer — those need the institutional network, i.e. another run."""
    exc = getattr(state, "data", None)
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return exc.response.status_code not in _PERMANENT_HTTP_STATUSES
    if isinstance(exc, EntitlementError):
        return False
    if isinstance(exc, NoOpenAccessPDF):
        return False
    if isinstance(exc, WileyDownloadError) and "access denied" in str(exc).lower():
        return False
    return True


# ── Tasks ────────────────────────────────────────────────────────────────

@task(retries=2, retry_delay_seconds=[30, 120], log_prints=True)
def search_task(only_oa: bool = True, search_mode: str | None = None) -> list[dict]:
    """Search the configured index and return candidate papers.

    Topics, journals, and year range come from ``libs/search-paper/config.py``;
    ``search_mode`` overrides its ``search_mode`` for this search only.
    """
    logger = get_run_logger()
    if search_mode:
        logger.info("Search mode for this run: %s (overrides config.py)", search_mode)
    papers = search_papers_stage(only_oa=only_oa, search_mode=search_mode)
    logger.info("Search returned %d paper(s) with a usable DOI", len(papers))
    return papers


@task
def select_new_task(papers: list[dict], max_attempts: int = 3) -> list[dict]:
    """Drop papers already extracted (or already failed too many times)."""
    logger = get_run_logger()
    store = Store()
    to_process, already_done = store.filter_new(papers, max_attempts=max_attempts)

    for paper in to_process:
        store.register_paper(
            paper["doi"].strip(),
            title=paper.get("title"),
            search_provider=paper.get("search_provider"),
            publication_date=paper.get("publication_date"),
        )

    logger.info(
        "%d new paper(s) to process, %d already in the database",
        len(to_process), len(already_done),
    )
    return to_process


@task
def backlog_task(limit: int, max_attempts: int = 3, exclude=()) -> list[dict]:
    """Papers found by earlier searches and still waiting, up to ``limit``."""
    logger = get_run_logger()
    papers = Store().backlog(limit, max_attempts=max_attempts, exclude=exclude)
    if papers:
        logger.info("Adding %d paper(s) from the backlog of earlier searches", len(papers))
    return papers


@task(log_prints=True)
def supplementary_inbox_task(supplementary_options: dict | None = None) -> list[dict]:
    """Import hand-saved SI from the inbox; return papers to extract again with it.

    ``select_new_task`` skips papers already in the database, so SI saved
    after a paper's first extraction (``python -m libs.supplementary todo``)
    needs this route back in. A paper is returned once per import: its next
    attempt, successful or not, is newer than the import.
    """
    from libs.supplementary.manual import import_all, pending_reextraction
    logger = get_run_logger()
    options = supplementary_options or {}
    root = options.get("root", "data/supplementary")
    for result in import_all(root, options.get("policy")):
        for report in result["files"]:
            if report["status"] == "imported":
                logger.info("Imported SI %s for %s", report["file"], result["doi"])
            elif report["status"] != "already_present":
                report_issue("supplementary_import_failed", f"Could not import {report['file']}",
                             doi=result["doi"], details=report)
    store = Store()
    api_keys = _api_keys()
    papers = []
    for paper in pending_reextraction(root, lambda doi: getattr(store.get_paper(doi), "last_attempt_at", None)):
        decision = plan_route(paper, api_keys)
        if decision["action"] == "skip" and not decision["record"]:
            # Unrecorded skips never advance last_attempt_at; retrying every run is pure cost.
            logger.warning("Not re-extracting %s with imported SI: %s", paper["doi"], decision["reason"])
            continue
        papers.append(paper)
    logger.info("%d paper(s) to re-extract with hand-imported SI", len(papers))
    return papers


@task(retries=2, retry_delay_seconds=[60, 300], log_prints=True,
      retry_condition_fn=_retry_unless_permanent)
def extract_paper_task(paper: dict, run_id: int | None,
                       use_vlm_filter: bool = False,
                       digitization_method: str = "vlm",
                       vlm_model: str = "openai/gpt-5-mini",
                       build_kg: bool = True,
                       kg_points: bool = False,
                       sources: tuple[str, ...] = ("figures",),
                       table_method: str = "auto",
                       supplementary: str = "off",
                       supplementary_options: dict | None = None) -> dict:
    """Download and extract a single paper, recording the outcome.

    Acquisition tries publisher TDM, then OpenAlex before reporting failure.
    Retries cover transient download/LLM failures after fallback is exhausted.
    """
    logger = get_run_logger()
    api_keys = _api_keys()
    store = Store()
    doi = paper["doi"].strip()
    title = (paper.get("title") or "").strip()

    decision = plan_route(paper, api_keys)
    provider = decision["provider"]

    if decision["action"] == "skip":
        logger.info("Skipping %s: %s", doi, decision["reason"])
        outcome = extract_one(paper, api_keys, decision=decision, supplementary=supplementary,
                              supplementary_options=supplementary_options,
                              openai_api_key=os.getenv("OPENAI_API_KEY"), sources=sources,
                              use_vlm_filter=use_vlm_filter, digitization_method=digitization_method,
                              vlm_model=vlm_model, table_method=table_method,
                              build_kg=build_kg, kg_points=kg_points)
        if decision["record"]:
            store.record_attempt(doi, decision["status"], provider=provider,
                                 title=title, run_id=run_id)
        return outcome

    logger.info("Extracting %s (%s)", doi, provider)

    # Bind the run id and DOI so failures reported deep in the pipeline (a
    # SMILES lookup inside the digitizer, say) are attributed correctly.
    #
    # Failures are deliberately NOT recorded here: this function runs once per
    # Prefect retry, and a within-run retry must not consume the paper's
    # cross-run attempt budget — otherwise one transient publisher outage
    # would exhaust max_attempts in a single run and abandon the paper for
    # good. The flow records the failure once, after retries are exhausted.
    with run_context(run_id=run_id, doi=doi):
        outcome = extract_one(
            paper, api_keys,
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            use_vlm_filter=use_vlm_filter,
            digitization_method=digitization_method,
            vlm_model=vlm_model,
            sources=sources,
            table_method=table_method,
            decision=decision,
            build_kg=build_kg,
            kg_points=kg_points,
            supplementary=supplementary, supplementary_options=supplementary_options,
            entry_point="alime_flow",
        )

    store.record_attempt(
        doi, outcome["status"], provider=outcome.get("provider") or provider, title=outcome["title"],
        output_path=outcome["output_path"], run_id=run_id,
        kg_path=outcome.get("kg_path"), kg_triples=outcome.get("kg_triples"),
    )
    logger.info("%s -> %s", doi, outcome["status"])
    return outcome


@task(log_prints=True, persist_result=False)
def corpus_stats_task() -> str:
    """Refresh the local histogram exports and the documentation dashboard."""
    from corpus_stats import refresh
    return str(refresh())


@task(log_prints=True, persist_result=False)
def corpus_growth_task(run_id: int) -> str:
    """Save the observed corpus totals even when extraction yielded no new DOI."""
    from corpus_growth import refresh
    return str(refresh(run_id=run_id))


@task(log_prints=True)
def sync_database_task() -> dict | None:
    """Mirror every extraction on disk into data/alime.db's content tables.

    Each paper is already synced as its extraction finishes (in
    ``run_download_and_extraction``); this pass also picks up files changed
    outside a run (backfill / repair scripts, hand edits) and drops papers
    whose files are gone. File parsing only, about a second for the corpus.
    """
    from libs.monitor.extractions import sync_all
    logger = get_run_logger()
    totals = sync_all()
    if totals:
        logger.info("Database: %d paper(s), %d record(s), %d measurement(s) mirrored from disk",
                    totals["papers"], totals["records"], totals["measurements"])
    return totals


@task(log_prints=True)
def merge_kg_task() -> dict:
    """Rebuild the corpus knowledge graph (data/alime_kg.ttl) from every paper on disk.

    Cheap (file parsing only) and idempotent, so it simply runs after every
    pass that extracted something rather than tracking which papers changed.
    """
    logger = get_run_logger()
    # Every scheduled merge is frozen as a snapshot, so an answer drawn from
    # the corpus can always be traced to the papers it was built from.
    summary = build_corpus(PROJECT_ROOT, store_dir=resolve_store_dir(), snapshot=True)
    logger.info("Knowledge graph: %d paper(s), %d triples -> %s%s (snapshot %s)",
                summary["papers"], summary["triples"], summary["path"],
                f" (+ store {summary['store']})" if "store" in summary else "",
                summary.get("snapshot"))
    # SHACL is optional (pyshacl): a validation result is a to-do for the
    # extraction side, recorded as an informational issue, never a failure.
    try:
        from libs.kg import validate_graph, open_corpus
        report = validate_graph(open_corpus(root=PROJECT_ROOT, store_dir=resolve_store_dir()))
    except ImportError:
        return summary
    summary["validation"] = {k: report[k] for k in ("conforms", "violation", "warning", "info")}
    if not report["conforms"]:
        logger.info("Knowledge graph SHACL: %d violation(s), %d warning(s)",
                    report["violation"], report["warning"])
        report_issue(
            "kg_validation",
            f"Knowledge graph has {report['violation']} SHACL violation(s) and "
            f"{report['warning']} warning(s)",
            details={"violations": report["violation"], "warnings": report["warning"],
                     "examples": report["results"][:10]},
        )
    return summary


@task(log_prints=True)
def report_task(run_id: int, use_llm: bool = True) -> str:
    """Run the monitoring agent over this run's issues."""
    logger = get_run_logger()
    report = report_run(run_id, store=Store(), use_llm=use_llm)
    logger.info("\n%s", report.text)
    if report.path:
        logger.info("Report written to %s", report.path)
    if report.needs_attention:
        logger.warning("This run recorded issues that need attention.")
    return report.text


# ── Flow ─────────────────────────────────────────────────────────────────

@flow(
    name="a-lime-literature-mining",
    description="Search for new papers, extract battery data, report failures.",
    task_runner=ThreadPoolTaskRunner(max_workers=2),  # see --max-workers
    log_prints=True,
)
def alime_flow(only_oa: bool = True,
               use_vlm_filter: bool = False,
               sources: tuple[str, ...] | str | None = None,
               table_method: str | None = None,
               digitization_method: str = "vlm",
               llm_backend: str | None = None,
               llm_model: str | None = None,
               llm_base_url: str | None = None,
               vlm_model: str | None = None,
               max_papers: int | None = None,
               backlog_per_run: int = DEFAULT_BACKLOG_PER_RUN,
               search_mode: str | None = None,
               max_attempts: int = 3,
               report_with_llm: bool = True,
               build_kg: bool = True,
               kg_points: bool = False,
               supplementary: str = "off",
               supplementary_options: dict | None = None,
               repair: str | None = None,
               repair_model: str | None = None,
               repair_units: str | None = None,
               repair_units_model: str | None = None,
               repair_units_max_calls: int | None = None) -> dict:
    """
    One periodic pass: search → skip known DOIs → extract new ones → report.

    Parameters
    ----------
    only_oa : bool
        Process only papers Unpaywall flags as Open Access. With ``False``,
        closed papers are still routed — which only helps for Elsevier and
        Wiley, whose API keys can fetch entitled papers.
    sources : tuple of str, str or None
        What to read from each paper: ``"figures"`` (the historical
        behaviour), ``"tables"`` and/or ``"text"``, or ``"all"``. Accepts a
        comma-separated string so it can be set from a Prefect deployment
        parameter. ``None`` reads ``A_LIME_SOURCES`` (default ``figures``).
    table_method : str or None
        ``"auto"``, ``"vlm"`` or ``"text"`` — see ``download_and_extract``.
        ``None`` reads ``A_LIME_TABLE_METHOD`` (default ``auto``).
    use_vlm_filter : bool
        Pre-screen figures with the VLM classifier before digitizing.
    digitization_method : str
        ``"vlm"`` or ``"ocr"`` — see ``download_and_extract``.
    llm_backend : str or None
        ``"openai"``, ``"openai-compatible"``, ``"ollama"``, ``"openrouter"``
        or ``"command"``. Defaults to ``A_LIME_LLM_BACKEND``.
    llm_model : str or None
        Text-mining model: a raw OpenAI id (``gpt-5-mini``), an Ollama tag
        (``llama3.1``) or an OpenRouter id (``anthropic/claude-sonnet-4.5``).
        Defaults to ``A_LIME_LLM_MODEL``.
    llm_base_url : str or None
        Ollama server URL or a custom OpenAI-compatible endpoint. Defaults to
        ``A_LIME_LLM_BASE_URL``.
    vlm_model : str or None
        Vision model for figure digitization and PDF tables: a litellm id
        (``openai/gpt-5-mini``), with the Ollama backend an Ollama tag
        (``llama3.2-vision``), or with the OpenRouter backend an OpenRouter
        id (``google/gemini-2.5-flash``). Defaults to ``A_LIME_VLM_MODEL``. See
        ``resolve_llm_config`` for how these interact with ``.env``.
    max_papers : int or None
        Cap how many new papers one run will process. Useful to bound cost
        when a new topic first matches hundreds of results. Papers over the
        cap stay ``discovered`` and join the backlog.
    backlog_per_run : int
        Also process up to this many papers left waiting by earlier runs —
        over ``max_papers``, found by a backfill search, or failed with
        attempts left — never-attempted first. Counted apart from
        ``max_papers``. ``0`` turns the backlog off. See ``Store.backlog``.
    search_mode : str or None
        ``"incremental"`` or ``"backfill"`` for this run only, overriding
        ``search_mode`` in ``libs/search-paper/config.py``. ``None`` keeps
        the configured mode.
    max_attempts : int
        Stop retrying a paper after this many failed runs.
    report_with_llm : bool
        Let the reporting agent call the LLM for triage.
    build_kg : bool
        Write each paper's ``knowledge_graph.ttl`` and, when anything was
        extracted, rebuild the merged ``data/alime_kg.ttl``.
    kg_points : bool
        Also inline every digitized (x, y) point into the knowledge graph.
    repair : str or None
        SMILES repair after each paper: ``"off"``, ``"rules"`` (definitions the
        paper states, no model calls) or ``"llm"`` (also the text LLM, every
        answer checked against the paper). ``None`` reads ``A_LIME_REPAIR``
        (default ``off``). See ``libs/repair/pipeline.py``.
    repair_model : str or None
        Model for ``repair="llm"``; defaults to the text model.
    repair_units : str or None
        Independent source-grounded unit repair: off (default), rules, or llm.
    repair_units_model : str or None
        Optional unit-repair text model override.
    repair_units_max_calls : int or None
        Maximum unit-repair model calls per document (default 12).
    """
    logger = get_run_logger()
    from libs.repair.pipeline import apply_options as apply_repair_options
    repair = apply_repair_options(repair, repair_model)
    from libs.repair.units.pipeline import apply_options as apply_unit_repair_options
    apply_unit_repair_options(repair_units, repair_units_model, repair_units_max_calls)

    sources = parse_sources(sources if sources is not None
                            else os.getenv("A_LIME_SOURCES"))
    table_method = table_method or os.getenv("A_LIME_TABLE_METHOD", "auto")

    # Keep the text miners and the VLM digitizer on the same backend.
    llm_config = resolve_llm_config(llm_backend, llm_model, vlm_model, llm_base_url)
    vlm_model = apply_llm_config(llm_config)
    logger.info("LLM backend: %s (text: %s, vision: %s%s)",
                llm_config["backend"], llm_config["text_model"], vlm_model,
                f", at {llm_config['base_url']}" if llm_config["base_url"] else "")
    logger.info("Sources: %s (tables: %s); digitization: %s%s",
                ", ".join(sources), table_method, digitization_method,
                " with VLM pre-filter" if use_vlm_filter else "")
    logger.info("SMILES repair: %s%s", repair,
                f" (model: {os.getenv('A_LIME_REPAIR_MODEL')})" if repair == "llm"
                and os.getenv("A_LIME_REPAIR_MODEL") else "")

    store = Store()
    run_id = store.start_run(trigger="prefect")
    logger.info("Started run %s (database: %s)", run_id, store.path)

    papers = search_task(only_oa=only_oa, search_mode=search_mode)
    new_papers = select_new_task(papers, max_attempts=max_attempts)
    found_new = len(new_papers)
    rerun = []
    if supplementary == "extract":
        queued = {p["doi"].strip().lower() for p in new_papers}
        rerun = [p for p in supplementary_inbox_task(supplementary_options) if p["doi"] not in queued]
        new_papers = rerun + new_papers

    if max_papers is not None and len(new_papers) > max_papers:
        logger.info("Capping this run at %d of %d new paper(s)",
                    max_papers, len(new_papers))
        new_papers = new_papers[:max_papers]

    # Papers an earlier run found but did not finish; the search above only
    # returns its own window, so they would otherwise never come back.
    backlog = backlog_task(
        backlog_per_run, max_attempts=max_attempts,
        exclude=[p["doi"] for p in new_papers] + [p["doi"] for p in papers],
    ) if backlog_per_run > 0 else []
    new_papers = new_papers + backlog

    # Submit all papers up front; the thread pool bounds real concurrency, and
    # one paper's failure cannot cancel the others.
    futures = [
        (paper, extract_paper_task.submit(
            paper, run_id,
            use_vlm_filter=use_vlm_filter,
            digitization_method=digitization_method,
            vlm_model=vlm_model,
            build_kg=build_kg,
            kg_points=kg_points,
            sources=sources,
            table_method=table_method,
            supplementary=supplementary, supplementary_options=supplementary_options,
        ))
        for paper in new_papers
    ]

    outcomes = []
    supplementary_results = {}
    for paper, future in futures:
        doi = paper["doi"].strip()
        try:
            outcome = future.result()
            outcomes.append(outcome)
            if "supplementary" in outcome:
                supplementary_results[doi] = outcome["supplementary"]
        except Exception as e:
            if hasattr(e, "supplementary"):
                supplementary_results[doi] = e.supplementary
            # Retries are exhausted, so this counts as one failed attempt for
            # this paper in this run — recorded here rather than in the task so
            # a within-run retry does not consume the cross-run budget.
            logger.error("%s failed after all retries: %s", doi, e)
            store.record_attempt(doi, "failed", title=paper.get("title"),
                                 error=str(e), run_id=run_id)
            with run_context(run_id=run_id, doi=doi):
                report_issue(
                    "extraction_failed",
                    f"Extraction failed for {doi} after all retries: {e}",
                    details={"error": str(e), **({"supplementary": e.supplementary} if hasattr(e, "supplementary") else {})},
                )

    by_status = Counter(o.get("status") or "unknown" for o in outcomes)
    extracted = by_status["extracted"]
    # Papers whose task raised and exhausted its retries never returned an
    # outcome, so they are the difference between submitted and collected.
    failed = len(new_papers) - len(outcomes)
    not_extracted = len(outcomes) - extracted   # skipped, no figures, no key …
    # Re-extractions with imported SI are known papers, but not search results.
    reextracted = sum(p in rerun for p in new_papers)
    # Counted before the --max-papers cap: papers it held back are new, not known.
    already_known = len(papers) - found_new

    store.finish_run(
        run_id,
        searched=len(papers),
        new_papers=len(new_papers),
        extracted=extracted,
        skipped=not_extracted + already_known,
        failed=failed,
        notes=json.dumps(dict(by_status)),
    )

    try:
        database_summary = sync_database_task()
    except Exception as e:  # the files are intact; the next run or a manual sync catches up
        database_summary = None
        logger.warning("Database content not synced: %s", e)
        with run_context(run_id=run_id):
            report_issue("extraction_sync_failed", f"Corpus-wide database sync failed: {e}",
                         details={"error": str(e)})

    try:
        growth_report = corpus_growth_task(run_id)
    except Exception as e:
        growth_report = None
        logger.warning("Corpus growth report not refreshed: %s", e)
        with run_context(run_id=run_id):
            report_issue("corpus_growth_failed", f"Could not refresh corpus growth: {e}")

    try:
        stats_report = corpus_stats_task()
    except Exception as e:
        stats_report = None
        logger.warning("Corpus statistics report not refreshed: %s", e)
        with run_context(run_id=run_id):
            report_issue("corpus_stats_failed", f"Could not refresh corpus statistics: {e}")

    kg_summary = None
    if build_kg and extracted:
        try:
            kg_summary = merge_kg_task()
        except Exception as e:  # the per-paper graphs are on disk; merging can be redone
            logger.warning("Corpus knowledge graph not rebuilt: %s", e)
            with run_context(run_id=run_id):
                report_issue("kg_build_failed",
                             f"Corpus knowledge graph merge failed: {e}",
                             details={"error": str(e), "stage": "merge"})

    report_task(run_id, use_llm=report_with_llm)

    summary = {
        "run_id": run_id,
        "searched": len(papers),
        "already_known": already_known,
        "new_papers": len(new_papers) - reextracted - len(backlog),
        **({"reextracted_with_si": reextracted} if reextracted else {}),
        **({"from_backlog": len(backlog)} if backlog else {}),
        **({"search_mode": search_mode} if search_mode else {}),
        "extracted": extracted,
        "not_extracted": not_extracted,
        "failed": failed,
        "by_status": dict(by_status),
        "knowledge_graph": kg_summary,
        "database": database_summary,
        "corpus_growth": growth_report,
        "corpus_stats": stats_report,
        **({"supplementary": supplementary_results} if supplementary != "off" else {}),
    }
    logger.info("Run %s summary: %s", run_id, summary)
    return summary


# ── Entry point ──────────────────────────────────────────────────────────

DEFAULT_MAX_WORKERS = 2


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    from libs.supplementary.__main__ import add_arguments
    add_arguments(parser)
    from libs.repair.pipeline import add_arguments as add_repair_arguments
    add_repair_arguments(parser)
    from libs.repair.units.pipeline import add_arguments as add_unit_repair_arguments
    add_unit_repair_arguments(parser)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true",
                      help="Run the flow immediately and exit (default).")
    mode.add_argument("--serve", action="store_true",
                      help="Stay running and trigger on --cron (or --every-days).")
    parser.add_argument("--cron", default="0 3 * * *",
                        help="Cron schedule for --serve (03:00 daily).")
    parser.add_argument("--every-days", type=int, default=None,
                        help="With --serve: run every N days counted from "
                             "--anchor, instead of on --cron. Cron cannot express "
                             "this: '*/3' in the day field restarts each month.")
    parser.add_argument("--anchor", default=None,
                        help="With --every-days: the local date-time the interval "
                             "counts from, e.g. 2026-11-29T03:00 (a bare date means "
                             "midnight). Defaults to now. Keep it fixed across "
                             "restarts so the cycle does not shift.")
    parser.add_argument("--allow-ephemeral", action="store_true",
                        help="Allow --serve without a running Prefect server. "
                             "The cron schedule will NOT fire; runs must be "
                             "triggered manually.")

    run_group = parser.add_argument_group("Run size")
    run_group.add_argument("--max-papers", type=int, default=None,
                           help="Cap new papers processed per run. Papers found "
                                "but not extracted stay 'discovered' and are "
                                "picked up by later runs.")
    run_group.add_argument("--backlog-per-run", type=int, default=DEFAULT_BACKLOG_PER_RUN,
                           help="Also process up to this many papers left waiting "
                                "by earlier runs (over --max-papers, found by a "
                                "backfill search, or failed with attempts left), "
                                "on top of --max-papers. 0 turns the backlog off.")
    run_group.add_argument("--search-mode", choices=SEARCH_MODES, default=None,
                           help="Override search_mode in libs/search-paper/config.py "
                                "for this run: 'backfill' searches start_year-end_year "
                                "by relevance (once, to seed the database; papers "
                                "over --max-papers join the backlog), 'incremental' "
                                "the last lookback_days. Not with --serve and "
                                "'backfill'. Default: config.py.")
    run_group.add_argument("--max-attempts", type=int, default=3,
                           help="Stop retrying a paper after this many failed runs.")
    run_group.add_argument("--max-workers", type=int, default=DEFAULT_MAX_WORKERS,
                           help="Papers extracted in parallel. Raise cautiously: "
                                "publisher APIs rate-limit, and the vision model "
                                "is the real bottleneck.")
    run_group.add_argument("--include-closed", action="store_true",
                           help="Also route papers Unpaywall does not flag as Open "
                                "Access. Only Elsevier and Wiley can then be "
                                "fetched, through their API keys, and only when "
                                "the key is entitled to the paper.")

    llm_group = parser.add_argument_group(
        "LLM backend and models",
        "Defaults come from A_LIME_LLM_BACKEND / A_LIME_LLM_MODEL / "
        "A_LIME_VLM_MODEL / A_LIME_LLM_BASE_URL in .env. Switching --llm-backend "
        "to a different kind than .env names ignores the .env model names (an "
        "Ollama tag is not an OpenAI model id) and uses that backend's defaults "
        f"unless --llm-model/--vlm-model are given: hosted "
        f"{DEFAULT_MODELS['hosted']['text']} / {DEFAULT_MODELS['hosted']['vlm']}, "
        f"Ollama {DEFAULT_MODELS['ollama']['text']} / {DEFAULT_MODELS['ollama']['vlm']}, "
        f"OpenRouter {DEFAULT_MODELS['openrouter']['text']} / "
        f"{DEFAULT_MODELS['openrouter']['vlm']}.",
    )
    llm_group.add_argument("--llm-backend", choices=LLM_BACKENDS, default=None,
                           help="Backend for text mining (the vision model follows "
                                "it): 'openai' (hosted), 'openai-compatible' "
                                "(custom endpoint via --llm-base-url), 'ollama' "
                                "(local), 'openrouter' (OPENROUTER_API_KEY) or "
                                "'command' (A_LIME_LLM_COMMAND).")
    llm_group.add_argument("--llm-model", default=None,
                           help="Text-mining model: a raw OpenAI id such as "
                                "'gpt-5-mini', an Ollama tag such as 'llama3.1', "
                                "or with --llm-backend openrouter an OpenRouter "
                                "id such as 'anthropic/claude-sonnet-4.5'.")
    llm_group.add_argument("--llm-base-url", default=None,
                           help="Ollama server URL or a custom OpenAI-compatible "
                                "endpoint for the text backend.")
    llm_group.add_argument("--vlm-model", default=None,
                           help="Vision model for figure digitization and PDF "
                                "tables: a litellm id such as 'openai/gpt-5-mini' "
                                "or 'gemini/gemini-2.0-flash', with --llm-backend "
                                "ollama an Ollama tag such as 'llama3.2-vision', or "
                                "with --llm-backend openrouter an OpenRouter id such "
                                "as 'google/gemini-2.5-flash' ('ollama/<tag>' keeps "
                                "vision local)."),

    fig_group = parser.add_argument_group("Figure digitization")
    fig_group.add_argument("--digitization-method", "--digitization",
                           dest="digitization_method", choices=["vlm", "ocr", "calibrated"],
                           default="vlm",
                           help="Use vlm for panel readings, calibrated for pixel refinement, or ocr for MatGD/Tesseract.")
    fig_group.add_argument("--use-vlm-filter", action="store_true",
                           help="Pre-screen figures with the VLM classifier (reject "
                                "icons/logos/photos) before digitization.")

    source_group = parser.add_argument_group("Data sources")
    source_group.add_argument("--sources", default=None,
                              help="Comma-separated list of what to extract from "
                                   "each paper: 'figures', 'tables', 'text', or "
                                   "'all'. Defaults to A_LIME_SOURCES, else "
                                   "'figures'.")
    source_group.add_argument("--table-method", choices=["auto", "vlm", "text"],
                              default=None,
                              help="How a table is read: 'auto' (PDF tables to the "
                                   "vision model, publisher XML to the text model), "
                                   "'vlm' or 'text'. Defaults to A_LIME_TABLE_METHOD, "
                                   "else 'auto'. Only used with --sources tables.")

    kg_group = parser.add_argument_group("Knowledge graph")
    kg_group.add_argument("--no-knowledge-graph", action="store_true",
                          help="Skip writing per-paper knowledge_graph.ttl files and "
                               "rebuilding data/alime_kg.ttl.")
    kg_group.add_argument("--kg-points", action="store_true",
                          help="Also inline every digitized (x, y) point into the "
                               "knowledge graph.")

    report_group = parser.add_argument_group("Reporting")
    report_group.add_argument("--no-report-llm", action="store_true",
                              help="Digest-only report; do not call the LLM for triage.")

    args = parser.parse_args(argv)

    # Fail on a typo now rather than after the search stage has run.
    if args.sources is not None:
        try:
            args.sources = parse_sources(args.sources)
        except ValueError as e:
            parser.error(str(e))
    if args.max_workers < 1:
        parser.error("--max-workers must be at least 1.")
    if args.backlog_per_run < 0:
        parser.error("--backlog-per-run must be 0 or more.")
    if args.serve and args.search_mode == "backfill":
        parser.error("--search-mode backfill is for one run: a schedule on it would "
                     "fetch the same top-ranked papers every time. Run it with "
                     "--once, then --serve without --search-mode.")
    if args.every_days is not None and args.every_days < 1:
        parser.error("--every-days must be at least 1.")
    if args.anchor is not None:
        if args.every_days is None:
            parser.error("--anchor only applies with --every-days.")
        try:
            args.anchor = datetime.fromisoformat(args.anchor).astimezone()
        except ValueError:
            parser.error(f"--anchor {args.anchor!r} is not an ISO date-time "
                         "(e.g. 2026-11-29T03:00).")
    return args


def _serve_schedule(args, now: datetime | None = None) -> tuple[dict, str]:
    """Return the schedule keyword for ``serve`` and a line describing it.

    ``--every-days`` becomes an interval anchored at ``--anchor`` (default: now,
    to the minute) so runs land on the start day, +N, +2N, … at the anchor's
    time of day; otherwise the ``--cron`` expression is used as before.
    """
    if args.every_days is None:
        return {"cron": args.cron}, f"cron '{args.cron}'"

    from prefect.schedules import Interval

    anchor = args.anchor or (now or datetime.now()).replace(second=0, microsecond=0).astimezone()
    days = args.every_days
    schedule = Interval(timedelta(days=days), anchor_date=anchor)
    unit = "day" if days == 1 else f"{days} days"
    return {"schedule": schedule}, f"every {unit} from {anchor:%Y-%m-%d %H:%M %Z}"


def _flow_options(args) -> dict:
    """Flow parameters from parsed command-line arguments."""
    from libs.supplementary.__main__ import options_from
    return dict(
        only_oa=not args.include_closed,
        use_vlm_filter=args.use_vlm_filter,
        sources=args.sources,
        table_method=args.table_method,
        digitization_method=args.digitization_method,
        llm_backend=args.llm_backend,
        llm_model=args.llm_model,
        llm_base_url=args.llm_base_url,
        vlm_model=args.vlm_model,
        max_papers=args.max_papers,
        backlog_per_run=args.backlog_per_run,
        **({"search_mode": args.search_mode} if args.search_mode else {}),
        max_attempts=args.max_attempts,
        report_with_llm=not args.no_report_llm,
        build_kg=not args.no_knowledge_graph,
        kg_points=args.kg_points,
        **({"supplementary": args.supplementary, "supplementary_options": options_from(args)}
           if args.supplementary != "off" else {}),
        **({"repair": args.repair} if args.repair else {}),
        **({"repair_model": args.repair_model} if args.repair_model else {}),
        **({'repair_units': args.repair_units} if args.repair_units is not None else {}),
        **({'repair_units_model': args.repair_units_model} if args.repair_units_model is not None else {}),
        **({'repair_units_max_calls': args.repair_units_max_calls} if args.repair_units_max_calls is not None else {}),
    )


SERVE_WITHOUT_SERVER_HELP = """\
ERROR: --serve cannot schedule anything right now.

PREFECT_API_URL is not set, so `serve` would start a temporary (ephemeral)
Prefect server. An ephemeral server runs no scheduler, so your cron schedule
would never produce a run — the process would sit there polling forever and
your flow would never fire. Prefect only prints this as a passing warning:

    WARNING | prefect.runner - Cannot schedule flows on an ephemeral server

Fix it one of two ways.

1. Run a real Prefect server (gives you the UI and run history at
   http://127.0.0.1:4200). In one terminal:

       .venv/bin/prefect server start    # the project's Prefect, not another on PATH

   Then in another, point at it and serve:

       export PREFECT_API_URL=http://127.0.0.1:4200/api
       python flows/alime_flow.py --serve --cron "0 14 * * *"

2. Skip Prefect's scheduler and let the OS trigger a one-shot run. This needs
   no long-running process and survives reboot and sleep — usually the better
   choice on a laptop. See docs/automation.md for the launchd recipe:

       python flows/alime_flow.py --once

To bypass this check anyway (for example to trigger runs manually with
`prefect deployment run`), pass --allow-ephemeral.
"""


if __name__ == "__main__":
    args = _parse_args()
    options = _flow_options(args)
    # The task runner is fixed at decoration time; swap it for one sized by
    # --max-workers without redefining the flow.
    runnable = alime_flow.with_options(
        task_runner=ThreadPoolTaskRunner(max_workers=args.max_workers),
    )

    if args.serve:
        # Refuse rather than start a server whose schedule silently never
        # fires: the failure mode is a process that looks healthy for hours.
        if not os.getenv("PREFECT_API_URL") and not args.allow_ephemeral:
            print(SERVE_WITHOUT_SERVER_HELP, file=sys.stderr)
            sys.exit(1)

        schedule, described = _serve_schedule(args)
        print(f"Serving a-lime-literature-mining on {described} "
              f"against {os.getenv('PREFECT_API_URL', 'an ephemeral server')}. "
              f"Ctrl-C to stop.")
        runnable.serve(
            name="a-lime-scheduled",
            parameters=options,
            **schedule,
        )
    else:
        runnable(**options)
