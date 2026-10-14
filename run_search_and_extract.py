"""
End-to-end orchestrator: search → provider routing → A-LiME extraction.

A single run does everything:

  1. Searches Crossref or OpenAlex + checks Open Access (the search stage under
     ``libs/search-paper``, configured in ``libs/search-paper/config.py``).
  2. Downloads OpenAlex results from their direct OA PDF URL.
  3. Keeps DOI-based publisher routing for Crossref results, sending Elsevier,
     Wiley, and Springer Nature papers through their existing API pipelines.
"""

import os
import csv
import sys
import contextlib
from pathlib import Path
from dotenv import load_dotenv

from crawling.provider_detect import detect_provider
from download_and_extract import parse_sources, run_download_and_extraction
from libs.monitor import get_store, report_issue, run_context

# Publishers we have download + image-extraction routes for.
SUPPORTED_PROVIDERS = {"elsevier", "wiley", "springer"}

# OpenAlex hits from these publishers are fetched through the publisher API
# instead of the Open Access URL, because their websites refuse programmatic
# downloads (HTTP 403) even for OA papers. Springer is deliberately absent:
# its OA PDFs on link.springer.com / nature.com download directly, and its
# API pipeline is unreliable.
API_ROUTED_PUBLISHERS = {"elsevier", "wiley"}

# The bundled search stage lives in this directory (hyphen ⇒ not a package).
SEARCH_DIR = Path(__file__).resolve().parent / "libs" / "search-paper"


@contextlib.contextmanager
def _working_directory(path):
    """Temporarily switch the process CWD (so the search stage writes its
    raw_json/processed artifacts inside ``libs/search-paper`` as it expects)."""
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


def search_papers_stage(only_oa=True):
    """
    Run the search + Open-Access stage in-process and return its papers.

    Topics, journals and year range are read from ``libs/search-paper/config.py``.
    Each returned dict carries ``doi``, ``title``, ``is_oa``, ``publisher`` …
    (same shape as the rows in ``open_access_papers.csv``).

    Parameters
    ----------
    only_oa : bool
        If True (default), keep only papers flagged Open Access by Unpaywall.
    """
    if str(SEARCH_DIR) not in sys.path:
        sys.path.insert(0, str(SEARCH_DIR))

    # Import + run with CWD inside libs/search-paper so config.py resolves and the
    # raw_json / processed outputs land in the right place.
    with _working_directory(SEARCH_DIR):
        import oa_pipeline  # noqa: E402  (deferred: needs sys.path + cwd set)
        papers = oa_pipeline.main()

    papers = papers or []
    if only_oa:
        papers = [p for p in papers if p.get("is_oa")]

    # Keep only rows with a usable DOI.
    return [p for p in papers if (p.get("doi") or "").strip()]


def resolve_provider(doi):
    """
    Detect the publisher for a DOI without raising.

    Returns one of ``'elsevier'``, ``'wiley'``, ``'springer'``, or ``None``
    if the publisher is unknown / unsupported.
    """
    try:
        return detect_provider(doi)
    except Exception as e:
        print(f"   Could not detect provider for {doi}: {e}")
        return None


def configure_llm_backend(backend, ollama_text_model="llama3.1",
                          ollama_vlm_model="llama3.2-vision",
                          ollama_base_url="http://localhost:11434",
                          default_vlm_model="openai/gpt-5-mini"):
    """
    Configure the LLM backend for the whole pipeline and return the VLM model.

    ``backend`` is ``"openai"`` (hosted models via the OpenAI API, the default
    behaviour) or ``"ollama"`` (local models served by the Ollama API).

    The text-mining steps read their backend from the ``A_LIME_LLM_*``
    environment variables (see ``libs/llm/client.py``), and the VLM digitizer
    takes a litellm model string — this helper sets both consistently.
    """
    backend = (backend or "openai").lower()

    # Non-Ollama backends keep their existing A_LIME_LLM_* configuration
    # (see libs/llm/client.py) and the hosted default VLM.
    if backend in {"openai", "openai-compatible", "langchain", "command"}:
        return default_vlm_model

    if backend != "ollama":
        raise ValueError(
            f"Unsupported LLM_BACKEND '{backend}'. Use 'openai' or 'ollama'."
        )

    os.environ["A_LIME_LLM_BACKEND"] = "ollama"
    os.environ["A_LIME_LLM_MODEL"] = ollama_text_model
    os.environ["A_LIME_LLM_BASE_URL"] = ollama_base_url
    # litellm resolves "ollama/..." model strings against OLLAMA_API_BASE.
    os.environ["OLLAMA_API_BASE"] = ollama_base_url

    print(f"Using local LLMs via Ollama at {ollama_base_url} "
          f"(text: {ollama_text_model}, vision: {ollama_vlm_model})\n")
    return f"ollama/{ollama_vlm_model}"


def oa_pdf_urls(paper):
    """
    Candidate Open Access PDF URLs for a search result, best first.

    The search stage records every OA location Unpaywall knows in ``oa_urls``
    (``" | "``-separated, or a list); ``oa_url`` holds only the best one.
    Landing pages (``https://doi.org/...``) are left out — they never serve a
    PDF, so trying them only produces a 403 or an HTML page.
    """
    raw = paper.get("oa_urls") or paper.get("oa_url") or ""
    candidates = raw if isinstance(raw, (list, tuple)) else str(raw).split(" | ")
    urls = []
    for url in candidates:
        url = (url or "").strip()
        if url and not url.startswith(("https://doi.org/", "http://doi.org/",
                                       "https://dx.doi.org/")) and url not in urls:
            urls.append(url)
    return urls


def plan_route(paper, api_keys):
    """
    Decide how one search result should be handled — without downloading.

    The same rules apply whichever index (OpenAlex or Crossref) found the
    paper; both get their Open Access locations from Unpaywall in the search
    stage:

    1. Wiley and Elsevier (``API_ROUTED_PUBLISHERS``) go through the
       publisher API when a key is configured — their sites refuse direct
       downloads even for OA papers.
    2. Otherwise the paper is downloaded from its OA locations, tried in
       turn, under the ``openalex`` route (named after the index that
       introduced direct OA downloads; it serves Crossref hits too).
    3. With no OA location the paper is skipped.

    Returns a dict with:

    ``action``
        ``"extract"`` or ``"skip"``.
    ``provider``
        Resolved provider name (``openalex`` for direct OA downloads).
    ``oa_url``
        Candidate OA PDF URLs (a list, best first) when the provider is
        ``openalex``.
    ``status``
        For skips, the status to record.
    ``record``
        Whether a skip should count as an attempt against the paper. A missing
        API key is a local configuration gap, not a property of the paper, so
        it is not recorded — the paper stays eligible once the key is set. A
        missing OA copy is recorded, but not terminal: an OA copy can appear
        later (embargo ends, repository deposit).
    """
    doi = (paper.get("doi") or "").strip()
    provider = resolve_provider(doi)

    if provider in API_ROUTED_PUBLISHERS and api_keys.get(provider):
        return {"action": "extract", "provider": provider, "oa_url": None,
                "status": None, "record": True,
                "reason": f"routing to {provider} pipeline (publisher site "
                          f"blocks direct downloads)"}

    oa_urls = oa_pdf_urls(paper)
    if oa_urls:
        return {"action": "extract", "provider": "openalex", "oa_url": oa_urls,
                "status": None, "record": True,
                "reason": "downloading directly from the Open Access URL"}

    if provider in API_ROUTED_PUBLISHERS:
        return {"action": "skip", "provider": provider, "oa_url": None,
                "status": "skipped_no_key", "record": False,
                "reason": f"no API key configured for '{provider}' and no "
                          f"Open Access PDF URL"}

    return {"action": "skip", "provider": provider or "unknown", "oa_url": None,
            "status": "skipped_no_oa_url", "record": True,
            "reason": "no direct OA PDF URL available"}


def extract_one(paper, api_keys, openai_api_key=None, use_vlm_filter=False,
                digitization_method="vlm", vlm_model="openai/gpt-5-mini",
                decision=None, build_kg=True, kg_points=False,
                sources=("figures",), table_method="auto",
                supplementary="off", supplementary_options=None):
    """
    Route and extract a single paper; return its outcome as a status dict.

    Extraction errors are allowed to propagate so a caller that can retry
    (the Prefect flow) gets the chance to. ``route_and_extract`` catches them.
    """
    doi = paper["doi"].strip()
    title = (paper.get("title") or "").strip()
    decision = decision or plan_route(paper, api_keys)
    provider = decision["provider"]

    if decision["action"] == "skip":
        from download_and_extract import run_supplementary_extraction
        supplements, _ = run_supplementary_extraction(
            paper, api_keys, supplementary, supplementary_options,
            dict(openai_api_key=openai_api_key, use_vlm_filter=use_vlm_filter,
                 digitization_method=digitization_method, vlm_model=vlm_model,
                 sources=parse_sources(sources), table_method=table_method))
        return {"doi": doi, "provider": provider, "status": decision["status"],
                "title": title, "output_path": None, "kg_path": None,
                "kg_triples": None, "record": decision["record"],
                **({"supplementary": supplements} if supplements is not None else {})}

    outcome = run_download_and_extraction(
        doi, api_keys, openai_api_key,
        provider=provider,
        oa_url=decision.get("oa_url"),
        use_vlm_filter=use_vlm_filter,
        digitization_method=digitization_method,
        vlm_model=vlm_model,
        build_kg=build_kg,
        kg_points=kg_points,
        sources=sources,
        table_method=table_method,
        **({"supplementary": supplementary, "supplementary_options": supplementary_options,
            "paper_context": paper} if supplementary != "off" else {}),
    ) or {}

    return {
        "doi": doi,
        "provider": provider,
        "status": outcome.get("status", "extracted"),
        "title": outcome.get("title") or title,
        "output_path": outcome.get("output_path"),
        "kg_path": outcome.get("kg_path"),
        "kg_triples": outcome.get("kg_triples"),
        "record": True,
        **({"supplementary": outcome["supplementary"]} if "supplementary" in outcome else {}),
    }


def route_and_extract(papers, api_keys, openai_api_key=None,
                      use_vlm_filter=False, digitization_method="vlm",
                      vlm_model="openai/gpt-5-mini", routing_report=None,
                      sources=("figures",), table_method="auto",
                      build_kg=True, kg_points=False,
                      store=None, max_attempts=3, run_id=None,
                      supplementary="off", supplementary_options=None):
    """
    Route every paper in ``papers`` to the correct extraction pipeline.

    ``papers`` is a list of dicts (as returned by ``search_papers_stage``),
    each containing at least a ``doi`` key.

    Parameters mirror ``run_download_and_extraction`` for the per-paper
    extraction options; they are forwarded unchanged.

    Parameters
    ----------
    store : libs.monitor.Store or None
        When given, papers already extracted (or already failed
        ``max_attempts`` times) are skipped instead of re-downloaded, and each
        outcome is recorded. This is what makes a periodic run cheap: only
        genuinely new papers cost API quota and LLM tokens.
    max_attempts : int
        How many times a paper may fail before it stops being retried.
    run_id : int or None
        Run id to attribute recorded outcomes and issues to.

    A routing summary is printed at the end and (optionally) written to
    ``routing_report`` as a CSV.
    """
    print(f"Routing {len(papers)} paper(s) to extraction pipelines\n")

    results = []  # (doi, provider, status)
    supplementary_results = {}
    counts = {"elsevier": 0, "wiley": 0, "springer": 0, "openalex": 0,
              "skipped": 0, "failed": 0, "already_done": 0}

    def _record(doi, provider, status, title=None, output_path=None, error=None,
                kg_path=None, kg_triples=None):
        if store is not None:
            store.record_attempt(
                doi, status, provider=provider, title=title,
                output_path=output_path, error=error, run_id=run_id,
                kg_path=kg_path, kg_triples=kg_triples,
            )

    for idx, paper in enumerate(papers, 1):
        doi = paper["doi"].strip()
        title = (paper.get("title") or "").strip()

        print("=" * 80)
        print(f"[{idx}/{len(papers)}] DOI: {doi}")
        if title:
            print(f"   Title: {title[:90]}")

        # Cheapest possible check first: have we already handled this DOI?
        if store is not None and store.is_done(doi, max_attempts):
            existing = store.get_paper(doi)
            print(f"   -> Already processed (status: {existing.status}). Skipping.\n")
            counts["already_done"] += 1
            results.append((doi, existing.provider or "", "already_done"))
            continue

        decision = plan_route(paper, api_keys)
        provider = decision["provider"]
        print(f"   -> {decision['reason'].capitalize()}.\n")

        if decision["action"] == "skip":
            skipped = extract_one(paper, api_keys, decision=decision, supplementary=supplementary,
                                  supplementary_options=supplementary_options, openai_api_key=openai_api_key,
                                  sources=sources, table_method=table_method, use_vlm_filter=use_vlm_filter,
                                  digitization_method=digitization_method, vlm_model=vlm_model,
                                  build_kg=build_kg, kg_points=kg_points)
            if "supplementary" in skipped:
                supplementary_results[doi] = skipped["supplementary"]
            counts["skipped"] += 1
            results.append((doi, provider, decision["status"]))
            if decision["record"]:
                _record(doi, provider, decision["status"], title=title)
            continue

        try:
            outcome = extract_one(
                paper, api_keys, openai_api_key,
                use_vlm_filter=use_vlm_filter,
                digitization_method=digitization_method,
                vlm_model=vlm_model,
                sources=sources,
                table_method=table_method,
                decision=decision,
                build_kg=build_kg,
                kg_points=kg_points,
                supplementary=supplementary, supplementary_options=supplementary_options,
            )
            counts[provider] = counts.get(provider, 0) + 1
            if "supplementary" in outcome:
                supplementary_results[doi] = outcome["supplementary"]
            results.append((doi, provider, outcome["status"]))
            _record(doi, provider, outcome["status"],
                    title=outcome["title"], output_path=outcome["output_path"],
                    kg_path=outcome.get("kg_path"), kg_triples=outcome.get("kg_triples"))
        except Exception as e:
            if hasattr(e, "supplementary"):
                supplementary_results[doi] = e.supplementary
            print(f"   -> Extraction failed for {doi}: {e}\n")
            counts["failed"] += 1
            results.append((doi, provider, f"failed: {e}"))
            _record(doi, provider, "failed", title=title, error=str(e))
            report_issue(
                "extraction_failed",
                f"Extraction raised an error for {doi} ({provider}): {e}",
                doi=doi, details={"provider": provider, "error": str(e)},
            )

    # ── Routing summary ──────────────────────────────────────────────────
    print("\n" + "=" * 80)
    print("ROUTING SUMMARY")
    print("=" * 80)
    print(f"  Elsevier extracted : {counts['elsevier']}")
    print(f"  Wiley extracted    : {counts['wiley']}")
    print(f"  Springer extracted : {counts['springer']}")
    print(f"  OpenAlex OA PDFs   : {counts['openalex']}")
    print(f"  Already processed  : {counts['already_done']}")
    print(f"  Skipped            : {counts['skipped']}")
    print(f"  Failed             : {counts['failed']}")
    print("=" * 80 + "\n")

    if routing_report:
        routing_report = Path(routing_report)
        routing_report.parent.mkdir(parents=True, exist_ok=True)
        with open(routing_report, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["doi", "provider", "status"])
            writer.writerows(results)
        print(f"-> Routing report written to: {routing_report}\n")
        if supplementary != "off":
            import json
            routing_report.with_suffix(".supplementary.json").write_text(
                json.dumps(supplementary_results, indent=2), encoding="utf-8")

    if store is not None and run_id is not None:
        store.finish_run(
            run_id,
            searched=len(papers),
            extracted=sum(counts.get(p, 0) for p in SUPPORTED_PROVIDERS) + counts["openalex"],
            skipped=counts["skipped"] + counts["already_done"],
            failed=counts["failed"],
        )

    return results


if __name__ == "__main__":
    load_dotenv()
    import argparse
    from libs.supplementary.__main__ import add_arguments, options_from
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    from libs.repair.pipeline import add_arguments as add_repair_arguments, apply_options as apply_repair_options
    add_repair_arguments(parser)
    # CLI flags override the search configuration without changing defaults
    # for programmatic callers.
    if str(SEARCH_DIR) not in sys.path:
        sys.path.insert(0, str(SEARCH_DIR))
    from config import CONFIG
    supplement_config = CONFIG.get("supplementary", {})
    parser.set_defaults(supplementary=supplement_config.get("mode", "extract"),
                        supplementary_root=supplement_config.get("root", "data/supplementary"))
    args = parser.parse_args()
    apply_repair_options(args.repair, args.repair_model)
    supplement_options = options_from(args)
    if not args.supplementary_policy:
        supplement_options["policy"] = supplement_config.get("policy", {})

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

    API_KEYS = {
        "elsevier": os.getenv("ELSEVIER_API_KEY"),
        "wiley": os.getenv("TDM_API_KEY"),
        "springer": os.getenv("SPRINGER_API_KEY"),
    }

    # ── Search-stage options ─────────────────────────────────────────────
    # Topics / journals / year range are configured in libs/search-paper/config.py.
    ONLY_OA = True  # route only Open Access papers

    # ── Per-paper extraction options (forwarded to the pipeline) ─────────
    USE_VLM_FILTER = False
    DIGITIZATION_METHOD = "vlm"
    # What to read from each paper: "figures" (the historical pipeline),
    # plus optionally "tables" and "text" for measurement records. Override
    # without editing this file: A_LIME_SOURCES=figures,tables,text
    SOURCES = parse_sources(os.getenv("A_LIME_SOURCES", "figures"))
    TABLE_METHOD = os.getenv("A_LIME_TABLE_METHOD", "auto")

    # ── LLM backend ──────────────────────────────────────────────────────
    # "openai" — hosted models via the OpenAI API (default).
    # "ollama" — local models via the Ollama API. Requires `ollama serve`
    #            running and the models pulled (e.g. `ollama pull llama3.1`,
    #            `ollama pull llama3.2-vision`).
    # Overridable without editing this file: A_LIME_LLM_BACKEND=ollama.
    LLM_BACKEND = os.getenv("A_LIME_LLM_BACKEND", "openai")
    OLLAMA_TEXT_MODEL = os.getenv("A_LIME_LLM_MODEL", "llama3.1")
    OLLAMA_VLM_MODEL = os.getenv("A_LIME_VLM_MODEL", "llama3.2-vision")
    OLLAMA_BASE_URL = os.getenv("A_LIME_LLM_BASE_URL", "http://localhost:11434")

    VLM_MODEL = configure_llm_backend(
        LLM_BACKEND,
        ollama_text_model=OLLAMA_TEXT_MODEL,
        ollama_vlm_model=OLLAMA_VLM_MODEL,
        ollama_base_url=OLLAMA_BASE_URL,
        default_vlm_model="openai/gpt-5-mini",
    )

    # ── Provenance store ─────────────────────────────────────────────────
    # Tracks which DOIs have already been extracted so repeated runs only pay
    # for new papers, and collects failures for the reporting agent.
    # Set A_LIME_MONITOR=off to run without it.
    store = get_store()
    run_id = store.start_run(trigger="cli") if store else None

    # 1. Search Crossref or OpenAlex + check Open Access. Set
    #    search_provider in libs/search-paper/config.py.
    papers = search_papers_stage(only_oa=ONLY_OA)

    # 2. Route each paper to its publisher pipeline and extract.
    with run_context(run_id=run_id):
        route_and_extract(
            papers, API_KEYS, OPENAI_API_KEY,
            use_vlm_filter=USE_VLM_FILTER,
            digitization_method=DIGITIZATION_METHOD,
            vlm_model=VLM_MODEL,
            sources=SOURCES,
            table_method=TABLE_METHOD,
            routing_report=str(SEARCH_DIR / "processed" / "routing_report.csv"),
            store=store,
            run_id=run_id,
            supplementary=args.supplementary, supplementary_options=supplement_options,
        )

    # 3. Summarise what went wrong, if anything.
    if store is not None and run_id is not None:
        from libs.monitor.agent import report_run

        report = report_run(run_id, store=store)
        print(report.text)
