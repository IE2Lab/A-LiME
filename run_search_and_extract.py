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
from download_and_extract import run_download_and_extraction

# Publishers we have download + image-extraction routes for.
SUPPORTED_PROVIDERS = {"elsevier", "wiley", "springer"}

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


def route_and_extract(papers, api_keys, openai_api_key=None,
                      use_vlm_filter=False, digitization_method="vlm",
                      vlm_model="openai/gpt-5-mini", routing_report=None):
    """
    Route every paper in ``papers`` to the correct extraction pipeline.

    ``papers`` is a list of dicts (as returned by ``search_papers_stage``),
    each containing at least a ``doi`` key.

    Parameters mirror ``run_download_and_extraction`` for the per-paper
    extraction options; they are forwarded unchanged.

    A routing summary is printed at the end and (optionally) written to
    ``routing_report`` as a CSV.
    """
    print(f"Routing {len(papers)} paper(s) to extraction pipelines\n")

    results = []  # (doi, provider, status)
    counts = {"elsevier": 0, "wiley": 0, "springer": 0, "openalex": 0,
              "skipped": 0, "failed": 0}

    for idx, paper in enumerate(papers, 1):
        doi = paper["doi"].strip()
        title = (paper.get("title") or "").strip()

        print("=" * 80)
        print(f"[{idx}/{len(papers)}] DOI: {doi}")
        if title:
            print(f"   Title: {title[:90]}")

        # OpenAlex results already carry a direct OA URL. Use it instead of a
        # publisher API; Crossref results keep the existing provider routing.
        if paper.get("search_provider") == "openalex":
            oa_url = (paper.get("oa_url") or "").strip()
            if not oa_url:
                print("   -> No direct OA PDF URL available. Skipping.\n")
                counts["skipped"] += 1
                results.append((doi, "openalex", "skipped_no_oa_url"))
                continue

            print("   -> Downloading directly from the Open Access URL.\n")
            try:
                run_download_and_extraction(
                    doi, api_keys, openai_api_key,
                    provider="openalex",
                    oa_url=oa_url,
                    use_vlm_filter=use_vlm_filter,
                    digitization_method=digitization_method,
                    vlm_model=vlm_model,
                )
                counts["openalex"] += 1
                results.append((doi, "openalex", "extracted"))
            except Exception as e:
                print(f"   -> Direct OA extraction failed for {doi}: {e}\n")
                counts["failed"] += 1
                results.append((doi, "openalex", f"failed: {e}"))
            continue

        provider = resolve_provider(doi)

        if provider not in SUPPORTED_PROVIDERS:
            label = provider or "unknown"
            print(f"   -> Provider '{label}' not supported. Skipping.\n")
            counts["skipped"] += 1
            results.append((doi, label, "skipped"))
            continue

        if not api_keys.get(provider):
            print(f"   -> No API key configured for '{provider}'. Skipping.\n")
            counts["skipped"] += 1
            results.append((doi, provider, "skipped_no_key"))
            continue

        print(f"   -> Routing to {provider} pipeline.\n")
        try:
            run_download_and_extraction(
                doi, api_keys, openai_api_key,
                provider=provider,
                use_vlm_filter=use_vlm_filter,
                digitization_method=digitization_method,
                vlm_model=vlm_model,
            )
            counts[provider] += 1
            results.append((doi, provider, "extracted"))
        except Exception as e:
            print(f"   -> Extraction failed for {doi}: {e}\n")
            counts["failed"] += 1
            results.append((doi, provider, f"failed: {e}"))

    # ── Routing summary ──────────────────────────────────────────────────
    print("\n" + "=" * 80)
    print("ROUTING SUMMARY")
    print("=" * 80)
    print(f"  Elsevier extracted : {counts['elsevier']}")
    print(f"  Wiley extracted    : {counts['wiley']}")
    print(f"  Springer extracted : {counts['springer']}")
    print(f"  OpenAlex OA PDFs   : {counts['openalex']}")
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

    return results


if __name__ == "__main__":
    load_dotenv()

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

    # 1. Search Crossref or OpenAlex + check Open Access. Set
    #    search_provider in libs/search-paper/config.py.
    papers = search_papers_stage(only_oa=ONLY_OA)

    # 2. Route each paper to its publisher pipeline and extract.
    route_and_extract(
        papers, API_KEYS, OPENAI_API_KEY,
        use_vlm_filter=USE_VLM_FILTER,
        digitization_method=DIGITIZATION_METHOD,
        vlm_model=VLM_MODEL,
        routing_report=str(SEARCH_DIR / "processed" / "routing_report.csv"),
    )
