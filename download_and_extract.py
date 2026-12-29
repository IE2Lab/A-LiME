import argparse
import os
import re
import json
from pathlib import Path
from PIL import Image
import requests
from dotenv import load_dotenv

# Import existing crawler and miner modules from A-LiME
from libs.crawling.elsevier_download import elsevier_text_download, elsevier_image_download, get_figure_info
from libs.crawling.provider_detect import detect_provider
from libs.crawling.manuscript import acquire_manuscript, fetch_pdf as _fetch_pdf
from libs.crawling.springer_download import (
    springer_text_download, get_springer_figure_info, springer_image_download,
)
from libs.crawling.wiley_download import (
    wiley_pdf_download, extract_figures_from_pdf, get_wiley_figure_info,
    extract_captions_from_pdf,
)

from libs.Preprocess import Preprocessing
from libs.caption.Caption_miner import CaptionMiner, parse_figure_panels
from libs.result.Result_miner import ResultMiner
from libs.experimental.Experimental_miner import All_ExperimentalMiner
from libs.merge.Cell_merge import Merge
from libs.figure.graph_digitizer import digitize_figure
from libs.figure.vlm_digitizer import digitize_figure_vlm, parse_panel_labels
from libs.figure.component_names import reconcile_paper_chemistry
from libs.figure.figure_classifier import is_relevant_plot
from libs.llm import build_text_llm
from libs.kg import write_paper_graph
from libs.monitor import get_store, report_issue, run_context
from libs.figure.cell_design import cell_design_statements
from libs.records import count_measurements
from libs.records.finalize import finalize_extracted, scan_paper
from libs.records.paper_meta import fetch_title, now_iso, resolve_publication_date
from libs.structure import backfill_structure_smiles
from libs.repair.pipeline import repair_extracted_output
from libs.table.extract import extract_tables
from libs.table.miner import mine_table
from libs.unit import annotate_molar_composition, annotate_solubility
from libs.text.statements import antecedents, cited_captions, harvest, merge_record_sets, mine_statements


# Data sources the pipeline can read. "figures" is the historical pipeline
# (identify plots, digitize them, mine the surrounding text for cell
# metadata); the other two are additive and off unless asked for.
ALL_SOURCES = ("figures", "tables", "text")
DEFAULT_SOURCES = ("figures",)


def parse_sources(value) -> tuple[str, ...]:
    """``"figures,tables"`` -> ``("figures", "tables")``; validates every name."""
    if value is None:
        return DEFAULT_SOURCES
    if isinstance(value, str):
        names = [part.strip().lower() for part in value.split(",")]
    else:
        names = [str(part).strip().lower() for part in value]
    names = [name for name in names if name]
    if not names:
        return DEFAULT_SOURCES
    if "all" in names:
        return ALL_SOURCES
    unknown = [name for name in names if name not in ALL_SOURCES]
    if unknown:
        raise ValueError(
            f"Unknown source(s): {', '.join(unknown)}. "
            f"Choose from: {', '.join(ALL_SOURCES)} (or 'all')."
        )
    return tuple(name for name in ALL_SOURCES if name in names)


# ═══════════════════════════════════════════════════════════════════════════
# Provider-specific download helpers
# ═══════════════════════════════════════════════════════════════════════════

class EntitlementError(RuntimeError):
    """The publisher API answered, but without the full text.

    Elsevier serves metadata + abstract to any key and the body only to
    entitled requests (an institutional IP range, or an article Elsevier
    itself flags as open access). The acquisition router falls back to
    OpenAlex when this happens.
    """


_ELSEVIER_FULLTEXT_MARKERS = ("<ce:sections", "<xocs:rawtext", "<ce:para")


def _elsevier_has_fulltext(xml_text):
    return any(marker in xml_text for marker in _ELSEVIER_FULLTEXT_MARKERS)


def _download_elsevier(doi, api_key, xml_dir, image_dir):
    """Download XML + images from Elsevier and return (content_path, image_dir)."""
    doi_safe = doi.replace("/", "_")
    xml_path = xml_dir / f"{doi_safe}.xml"
    paper_image_dir = image_dir / doi_safe
    paper_image_dir.mkdir(exist_ok=True, parents=True)

    print(f"[1/6] Downloading XML for DOI: {doi} (Elsevier) ...")
    xml_text = elsevier_text_download(api_key, doi, output=str(xml_path))
    # A metadata-only answer would sail through as "extracted" with no
    # figures and no text, so refuse it here.
    if isinstance(xml_text, str) and not _elsevier_has_fulltext(xml_text):
        xml_path.unlink(missing_ok=True)
        raise EntitlementError(
            f"Elsevier API returned metadata only for {doi} — no full-text "
            f"entitlement for this key from this network (Elsevier flags the "
            f"article as openaccess="
            f"{'true' if '<openaccessArticle>true' in xml_text else 'false'})."
        )
    print(f"-> Saved XML successfully: {xml_path}")

    print(f"[2/6] Parsing figure info and downloading images ...")
    figures = get_figure_info(str(xml_path))
    print(f"-> Found {len(figures)} figures to process.")

    # Save the original metadata file
    with open(paper_image_dir / 'metadata.json', 'w') as f:
        json.dump(figures, f, indent=4)

    captions = []
    for figure in figures:
        ref = figure['locator']
        label = figure['label']
        captions.append({'label': label, 'caption': figure['caption']})

        # Resolve file format suffix
        mimetype = 'gif'
        if figure['mimetype']:
            mimetype = figure['mimetype'][0].split('/')[-1]

        temp_img_path = paper_image_dir / f"{ref}.{mimetype}"

        print(f"   Downloading image {label} ({ref}) ...")
        try:
            elsevier_image_download(
                api_key=api_key,
                DOI=doi,
                ref=ref,
                output=str(temp_img_path),
                file_format=mimetype,
                quality=figure['quality']
            )
        except Exception as e:
            print(f"   Warning: Could not download image {ref}: {e}")
            continue

        # Determine Figure index to rename the file matching Preprocess's expectations
        numbers_from_label = re.findall(r'\d+', label)
        index = ''.join(numbers_from_label)
        if not index:
            match = re.search(r'(\d+)', ref)
            if match:
                index = match.group(0)

        if index:
            final_img_path = paper_image_dir / f"Figure{index}.png"
            if temp_img_path.exists():
                try:
                    # Convert to standard PNG and save
                    with Image.open(temp_img_path) as img:
                        img.convert('RGBA').save(final_img_path, 'PNG')
                    temp_img_path.unlink()  # Clean up temp format file
                except Exception as e:
                    print(f"   Warning: Failed converting {ref} to PNG: {e}")

    # Save captions.json required by the Preprocessing class
    with open(paper_image_dir / 'captions.json', 'w') as f:
        json.dump(captions, f, indent=4)
    print("-> Successfully prepared captions.json and figure images.")

    return str(xml_path), paper_image_dir


def _download_springer(doi, api_key, xml_dir, image_dir):
    """Download JATS XML + images from Springer Nature and return (content_path, image_dir)."""
    doi_safe = doi.replace("/", "_")
    xml_path = xml_dir / f"{doi_safe}.xml"
    paper_image_dir = image_dir / doi_safe
    paper_image_dir.mkdir(exist_ok=True, parents=True)

    print(f"[1/6] Downloading JATS XML for DOI: {doi} (Springer Nature) ...")
    springer_text_download(api_key, doi, output=str(xml_path))
    print(f"-> Saved JATS XML successfully: {xml_path}")

    print(f"[2/6] Parsing figure info and downloading images ...")
    figures = get_springer_figure_info(str(xml_path))
    print(f"-> Found {len(figures)} figures to process.")

    # Save the original metadata file
    with open(paper_image_dir / 'metadata.json', 'w') as f:
        json.dump(figures, f, indent=4)

    captions = []
    for figure in figures:
        label = figure['label']
        caption_text = figure['caption']
        graphic_url = figure.get('graphic_url', '')

        # Determine Figure index
        numbers_from_label = re.findall(r'\d+', label)
        index = ''.join(numbers_from_label)
        if not index:
            locator = figure.get('locator', '')
            match = re.search(r'(\d+)', locator)
            if match:
                index = match.group(0)

        if index and graphic_url:
            final_img_path = paper_image_dir / f"Figure{index}.png"
            print(f"   Downloading image {label} ...")
            try:
                img = springer_image_download(graphic_url, output=str(final_img_path))
                if img:
                    # Ensure PNG format
                    img.convert('RGBA').save(final_img_path, 'PNG')
            except Exception as e:
                print(f"   Warning: Could not download image {label}: {e}")
        elif index:
            print(f"   Warning: No graphic URL for {label}, skipping image download.")

        captions.append({
            'label': label,
            'caption': caption_text
        })

    # Save captions.json
    with open(paper_image_dir / 'captions.json', 'w') as f:
        json.dump(captions, f, indent=4)
    print("-> Successfully prepared captions.json and figure images.")

    return str(xml_path), paper_image_dir


def _download_wiley(doi, api_key, pdf_dir, image_dir):
    """Download PDF from Wiley, extract text and figures, return (content_path, image_dir)."""
    doi_safe = doi.replace("/", "_")
    paper_pdf_dir = pdf_dir / doi_safe
    paper_pdf_dir.mkdir(exist_ok=True, parents=True)
    paper_image_dir = image_dir / doi_safe
    paper_image_dir.mkdir(exist_ok=True, parents=True)

    print(f"[1/6] Downloading PDF for DOI: {doi} (Wiley) ...")
    pdf_path = wiley_pdf_download(api_key, doi, output_dir=paper_pdf_dir)
    print(f"-> Saved PDF successfully: {pdf_path}")

    _prepare_pdf_for_extraction(pdf_path, paper_image_dir)

    return str(pdf_path), paper_image_dir


def _prepare_pdf_for_extraction(pdf_path, paper_image_dir):
    """Extract figures, captions, and metadata from a downloaded PDF."""

    print(f"[2/6] Extracting figures and captions from PDF ...")
    # Extract embedded images
    extracted_images = extract_figures_from_pdf(pdf_path, paper_image_dir)
    print(f"-> Extracted {len(extracted_images)} figure images.")

    # Extract captions from PDF text
    captions = extract_captions_from_pdf(pdf_path)
    print(f"-> Extracted {len(captions)} captions.")

    # Save figure metadata
    figure_info = get_wiley_figure_info(pdf_path)
    with open(paper_image_dir / 'metadata.json', 'w') as f:
        json.dump(figure_info, f, indent=4)

    # Save captions.json
    with open(paper_image_dir / 'captions.json', 'w') as f:
        json.dump(captions, f, indent=4)
    print("-> Successfully prepared captions.json and figure images.")


def _download_openalex(doi, oa_url, pdf_dir, image_dir):
    """
    Download an OA PDF and prepare it for the extraction pipeline.

    ``oa_url`` is one URL or a list of candidates (best first). Each is tried
    in turn — a publisher page may refuse the request while a repository copy
    of the same paper is fine — and the last error is raised if none works.
    """
    urls = [u for u in (oa_url if isinstance(oa_url, (list, tuple)) else [oa_url]) if u]
    if not urls:
        raise ValueError(f"No Open Access PDF URL available for DOI {doi}")

    doi_safe = doi.replace("/", "_")
    paper_pdf_dir = pdf_dir / doi_safe
    paper_pdf_dir.mkdir(exist_ok=True, parents=True)
    paper_image_dir = image_dir / doi_safe
    paper_image_dir.mkdir(exist_ok=True, parents=True)
    pdf_path = paper_pdf_dir / f"{doi_safe}.pdf"

    print(f"[1/6] Downloading Open Access PDF for DOI: {doi} ...")
    last_error = None
    for i, url in enumerate(urls, 1):
        try:
            _fetch_pdf(url, pdf_path)
            break
        except (requests.RequestException, ValueError) as e:
            last_error = e
            if i < len(urls):
                print(f"   {url} failed ({e}); trying the next OA location "
                      f"({i}/{len(urls)} tried)")
    else:
        raise last_error

    print(f"-> Saved PDF successfully: {pdf_path}")
    _prepare_pdf_for_extraction(pdf_path, paper_image_dir)
    return str(pdf_path), paper_image_dir


# ═══════════════════════════════════════════════════════════════════════════
# Main pipeline
# ═══════════════════════════════════════════════════════════════════════════

def run_download_and_extraction(doi, api_keys, openai_api_key=None, provider=None,
                                oa_url=None,
                                use_vlm_filter=True, digitization_method="ocr",
                                vlm_model="openai/gpt-4o",
                                build_kg=True, kg_points=False,
                                sources=DEFAULT_SOURCES, table_method="auto",
                                supplementary="off", supplementary_options=None, paper_context=None,
                                *, local_pdf=None, entry_point="download_and_extract", figures_from=None,
                                extra_figures=None):
    """Run the extraction pipeline for one paper, tagging failures with its DOI.

    ``local_pdf`` supplies the main manuscript while retaining the SI workflow.
    ``figures_from`` reuses figures digitized earlier for the main manuscript
    (see ``load_existing_figures``) instead of digitizing them again.
    ``extra_figures`` ("2a,5b,10") are main-manuscript panels to digitize on
    top of those CaptionMiner picks, whatever they plot.
    Every run, successful or not, is recorded in ``data/paper_registry.csv``
    (see ``libs.paper_registry``) under ``entry_point``, and whatever it left
    on disk is mirrored into the content tables of ``data/alime.db`` (see
    ``sync_database``). Returns the status dict described in ``_extract_one``.
    """
    try:
        outcome = _run_download_and_extraction(
            doi, api_keys, openai_api_key, provider, oa_url, use_vlm_filter,
            digitization_method, vlm_model, build_kg, kg_points, sources, table_method,
            supplementary, supplementary_options, paper_context, local_pdf=local_pdf,
            **({"figures_from": figures_from} if figures_from else {}),
            **({"extra_figures": extra_figures} if extra_figures else {}))
    except Exception as exc:
        _record_in_registry(doi, None, entry_point, supplementary, local_pdf, paper_context, error=exc)
        sync_database(doi)   # SI mined before the failure is still worth keeping
        raise
    _record_in_registry(doi, outcome, entry_point, supplementary, local_pdf, paper_context)
    sync_database(doi, outcome)
    return outcome


def sync_database(doi, outcome=None):
    """Mirror the paper's extracted content into ``data/alime.db`` (``libs.monitor.extractions``).

    Bookkeeping only, like the registry: a database problem never fails an
    extraction. Off with ``A_LIME_MONITOR=off``.
    """
    try:
        from libs.monitor.extractions import sync_paper
        output_path = (outcome or {}).get("output_path")
        sync_paper(doi, extra_paths=[output_path] if output_path else ())
    except Exception as exc:
        print(f"Warning: could not update data/alime.db for {doi}: {exc}")
        report_issue("extraction_sync_failed", f"Could not mirror {doi} into the database",
                     doi=doi, details={"error": f"{type(exc).__name__}: {exc}"})


def _record_in_registry(doi, outcome, entry_point, supplementary, local_pdf, paper_context, error=None):
    """Bookkeeping only: a registry problem never fails an extraction."""
    try:
        from libs import paper_registry
        paper_registry.record_run(
            doi, outcome, entry_point=entry_point, si_mode=supplementary,
            local_pdf=local_pdf, error=error, title=(paper_context or {}).get("title"))
    except Exception as exc:
        print(f"Warning: could not update the paper registry for {doi}: {exc}")
        report_issue("paper_registry_failed", f"Could not record {doi} in the paper registry",
                     doi=doi, details={"error": f"{type(exc).__name__}: {exc}"})


def _run_download_and_extraction(doi, api_keys, openai_api_key=None, provider=None,
                                 oa_url=None,
                                 use_vlm_filter=True, digitization_method="ocr",
                                 vlm_model="openai/gpt-4o",
                                 build_kg=True, kg_points=False,
                                 sources=DEFAULT_SOURCES, table_method="auto",
                                 supplementary="off", supplementary_options=None, paper_context=None,
                                 *, local_pdf=None, figures_from=None, extra_figures=None):
    with run_context(doi=doi):
        extraction_options = dict(openai_api_key=openai_api_key, use_vlm_filter=use_vlm_filter,
                                  digitization_method=digitization_method, vlm_model=vlm_model,
                                  sources=parse_sources(sources), table_method=table_method)
        acquired = False
        summary, context = None, None
        outcome = None
        def prepare_supplements(*_):
            nonlocal acquired, summary, context
            if acquired:
                return context
            acquired = True
            from libs.supplementary import collect_optional
            options = dict(supplementary_options or {})
            options.setdefault("api_keys", api_keys)
            summary = collect_optional({**(paper_context or {}), "doi": doi},
                                       "download" if supplementary == "extract" else supplementary, options)
            for item in (summary or {}).get("local_import", []):
                print(f"[SI import] {item['file']}: {item['status']}"
                      + (f" ({item['error']})" if item.get("error") else ""))
            if supplementary == "extract":
                from libs.supplementary.context import build_context
                try:
                    print("[SI context] Preparing supporting documents before main extraction ...")
                    context = build_context(doi, summary, prepare_pdf=_prepare_pdf_for_extraction,
                                            llm_factory=lambda: build_text_llm(openai_api_key=openai_api_key))
                    if summary is not None:
                        summary["context"] = {k: context.get(k) for k in ("status", "fingerprint", "diagnostics")}
                except Exception as exc:
                    context = {"facts": [], "documents": [], "status": "failed", "diagnostics": [{"error": type(exc).__name__}]}
                    if summary is not None:
                        summary["context"] = context
            return context

        def supplements():
            prepare_supplements()
            return run_supplementary_extraction(
                {**(paper_context or {}), "doi": doi}, api_keys, supplementary,
                supplementary_options, {**extraction_options, **({"supplementary_context": context} if context else {}),
                    **({"formulation_context": outcome['formulation_context']}
                       if outcome and outcome.get('formulation_context') else {}),
                    **({"article_path": outcome['article_path']}
                       if outcome and outcome.get('article_path') else {}),
                    **({"parent_statements": outcome['composition_statements']}
                       if outcome and outcome.get('composition_statements') else {})},
                acquired_summary=summary, already_acquired=True)
        try:
            # ``figures_from`` and ``extra_figures`` belong to the main
            # manuscript only: SI documents number their own figures.
            main_options = dict(
                **extraction_options,
                build_kg=build_kg if supplementary != "extract" else False, kg_points=kg_points,
                **({"before_extraction": prepare_supplements} if supplementary != "off" else {}),
                **({"figures_from": figures_from} if figures_from else {}),
                **({"extra_figures": extra_figures} if extra_figures else {}),
            )
            if local_pdf is None:
                outcome = _extract_one(doi, api_keys, provider=provider, oa_url=oa_url, **main_options)
            else:
                outcome = _extract_local_pdf(local_pdf, doi, **main_options)
        except Exception as exc:
            summary, _ = supplements()
            if summary is not None:
                exc.supplementary = summary
            raise
        # Downloads and SI context are ready before main mining; full SI
        # extraction follows the main manuscript, then the graph is built once.
        summary, documents = supplements()
        if supplementary == "extract" and summary is not None:
            try:
                from libs.supplementary.extraction import attach_documents
                # A figure-only main extraction can return early without JSON.
                # Publish a parent container when its SI has completed instead.
                if documents and outcome.get("status") == "no_target_figures" and not outcome.get("output_path"):
                    from libs.supplementary.manifest import save
                    chosen = outcome.get("provider")
                    if chosen not in {"elsevier", "wiley", "springer", "openalex", "local"}:
                        raise ValueError("Unknown main output provider")
                    root = LOCAL_IMAGE_DIR if chosen == "local" else Path(f"{chosen}_LMB_image")
                    directory = root / doi.replace("/", "_")
                    directory.mkdir(parents=True, exist_ok=True)
                    path = directory / "extracted_data.json"
                    save(path, {"doi": doi, "provider": chosen, "title": outcome.get("title"),
                                "graph_digitization": {}, "text_extraction": [], "sources": list(parse_sources(sources))})
                    outcome = {**outcome, "output_path": str(path)}
                outcome = attach_documents(doi, outcome, summary, documents,
                                           write_kg=_write_knowledge_graph, build_kg=build_kg, kg_points=kg_points)
            except Exception as exc:
                summary["merge_error"] = type(exc).__name__
                report_issue("supplementary_merge_failed", "Could not attach SI results to the parent paper",
                             doi=doi, details={"error": type(exc).__name__})
        if summary is not None:
            outcome = {**(outcome or {}), "supplementary": summary}
        return outcome


def run_supplementary_extraction(paper, api_keys, mode, options=None, extraction_options=None,
                                *, acquired_summary=None, already_acquired=False):
    """Collect/mine SI independently, including when the main route fails/skips."""
    from libs.supplementary import collect_optional
    acquisition_options = dict(options or {})
    acquisition_options.setdefault("api_keys", api_keys)
    summary = acquired_summary if already_acquired else collect_optional(paper, "download" if mode == "extract" else mode, acquisition_options)
    documents = []
    if mode == "extract" and summary is not None:
        from libs.supplementary.extraction import extract_documents
        summary = dict(summary)
        try:
            summary["extraction"], documents = extract_documents(
                paper["doi"], summary, prepare_pdf=_prepare_pdf_for_extraction,
                extract_pdf=_run_extraction_pipeline, options=extraction_options or {"sources": DEFAULT_SOURCES})
        except Exception as exc:
            summary["extraction"] = {"status": "failed", "error": type(exc).__name__}
        if summary["extraction"]["status"] != "complete":
            report_issue("supplementary_extraction_incomplete", "SI extraction is incomplete",
                         doi=paper["doi"], details=summary["extraction"])
    return summary, documents


def _extract_one(doi, api_keys, openai_api_key=None, provider=None,
                 oa_url=None,
                 use_vlm_filter=True, digitization_method="ocr",
                 vlm_model="openai/gpt-4o",
                 build_kg=True, kg_points=False,
                 sources=DEFAULT_SOURCES, table_method="auto", before_extraction=None,
                 figures_from=None, extra_figures=None):
    """
    Downloads a single paper and runs the full A-LiME extraction pipeline.

    Supports Elsevier (XML), Springer Nature (JATS XML), Wiley (PDF), and
    direct Open Access PDF URLs returned by the OpenAlex search path.

    Parameters
    ----------
    doi : str
        The DOI of the paper to process.
    api_keys : dict
        Mapping of provider names to API keys, e.g.
        ``{'elsevier': '...', 'wiley': '...', 'springer': '...'}``.
    openai_api_key : str or None
        Backward-compatible OpenAI API key for the LLM mining steps. If not
        supplied, the backend is configured from A_LIME_LLM_* environment
        variables or OPENAI_API_KEY.
    provider : str or None
        Force a specific provider (``'elsevier'``, ``'wiley'``, ``'springer'``,
        or ``'openalex'``).
        If None, auto-detected from the DOI.
    oa_url : str or None
        Optional OA PDF candidate; OpenAlex is queried by DOI when needed.
    use_vlm_filter : bool
        If True (default), use a Vision-Language Model to pre-screen
        extracted figures and reject non-plot images (icons, logos, photos)
        before sending them for digitization.
    digitization_method : str
        Method for extracting data from scientific plots:
        ``"ocr"`` (default) — traditional CV + Tesseract OCR via MatGD.
        ``"vlm"`` — send the plot image directly to a Vision-Language
        Model for end-to-end visual data extraction (no OCR needed).
    vlm_model : str
        ``litellm``-compatible model identifier used when
        ``digitization_method="vlm"``.  Examples:
        ``"openai/gpt-4o"``, ``"openai/gpt-4o-mini"``,
        ``"gemini/gemini-2.0-flash"``,
        ``"anthropic/claude-sonnet-4-20250514"``, a local Ollama model
        such as ``"ollama/llama3.2-vision"``, or an OpenRouter model such as
        ``"openrouter/google/gemini-2.5-flash"``.
        Ignored when ``digitization_method="ocr"``.
    build_kg : bool
        Also write ``knowledge_graph.ttl`` (an RDF view of the extracted JSON,
        see ``libs.kg``) next to ``extracted_data.json``. Offline and cheap;
        a failure is reported as an issue and never fails the extraction.
    kg_points : bool
        Inline every (x, y) data point in the knowledge graph as well.
    sources : tuple of str
        Which data sources to read: any of ``"figures"`` (the default and
        the historical behaviour), ``"tables"`` and ``"text"``. Tables and
        text produce measurement records (see ``libs.records``) written to
        ``table_extraction`` / ``text_measurements`` in the output JSON.
    table_method : str
        How a table is read: ``"auto"`` (a PDF table region goes to the
        vision model, publisher XML markup to the text model), ``"vlm"`` or
        ``"text"``.
    figures_from : str, Path or None
        Reuse figures digitized earlier instead of digitizing (see
        ``load_existing_figures``); the manuscript is still downloaded for
        its text, tables and figure images.
    extra_figures : str or None
        Panels to digitize besides those CaptionMiner picks, e.g. "2a,5b,10".

    Returns
    -------
    dict
        ``{"doi", "provider", "status", "title", "output_path", "kg_path",
        "kg_triples"}``. The provider identifies the successful download route.
        Acquisition failures raise after OpenAlex fallback is exhausted.
        Extraction returns statuses such as ``extracted``, ``no_target_figures`` or
        ``caption_mining_failed``; ``warnings`` lists any source that was lost;
        an invalid explicit provider returns ``unsupported_provider``.
    """
    # Publisher TDM first; missing keys and failed downloads use OpenAlex.
    if provider is None:
        try:
            provider = detect_provider(doi)
        except ValueError:
            provider = "openalex"
    print(f"Detected provider: {provider}")
    if provider not in {"elsevier", "springer", "wiley", "openalex"}:
        print(f"Error: Unsupported provider '{provider}'.")
        return {"doi": doi, "provider": provider, "status": "unsupported_provider",
                "title": None, "output_path": None, "kg_path": None, "kg_triples": None}

    def publisher_download(chosen, api_key):
        content_dir = Path(f"{chosen}_LMB_xml")
        image_dir = Path(f"{chosen}_LMB_image")
        content_dir.mkdir(exist_ok=True, parents=True)
        image_dir.mkdir(exist_ok=True, parents=True)
        downloader = {"elsevier": _download_elsevier, "springer": _download_springer,
                      "wiley": _download_wiley}[chosen]
        return downloader(doi, api_key, content_dir, image_dir)

    try:
        provider, (content_path, paper_image_dir) = acquire_manuscript(
            doi, api_keys, provider=provider, publisher_download=publisher_download,
            openalex_download=lambda urls: _download_openalex(
                doi, urls, Path("openalex_LMB_pdf"), Path("openalex_LMB_image")),
            oa_urls=oa_url,
        )
    except Exception as e:
        print(f"Error during download: {e}")
        report_issue("download_failed", f"Download failed for {doi} ({provider}): {e}",
                     details={"provider": provider, "error": str(e)})
        raise

    supplementary_context = before_extraction(doi, provider, content_path, paper_image_dir) if before_extraction else None
    return _run_extraction_pipeline(
        doi, provider, content_path, paper_image_dir,
        openai_api_key=openai_api_key, use_vlm_filter=use_vlm_filter,
        digitization_method=digitization_method, vlm_model=vlm_model,
        build_kg=build_kg, kg_points=kg_points,
        sources=sources, table_method=table_method,
        **({"supplementary_context": supplementary_context} if supplementary_context else {}),
        **({"figures_from": figures_from} if figures_from else {}),
        **({"extra_figures": extra_figures} if extra_figures else {}),
    )


def _run_extraction_pipeline(doi, provider, content_path, paper_image_dir,
                             openai_api_key=None, use_vlm_filter=True,
                             digitization_method="vlm", vlm_model="openai/gpt-4o",
                             build_kg=True, kg_points=False,
                             sources=DEFAULT_SOURCES, table_method="auto", supplementary_context=None,
                             formulation_context=None, figures_from=None, parent_statements=None,
                             article_path=None, extra_figures=None):
    """Steps 3-6 of the pipeline: text mining, digitization, merge, save.

    Shared by the DOI path (after a publisher download) and the local-PDF
    path (after ``_prepare_pdf_for_extraction``). ``content_path`` is the
    XML or PDF to read text from; ``paper_image_dir`` already holds the
    ``Figure<N>.png`` images and ``captions.json``.

    ``sources`` selects what is read. ``("figures",)`` is the historical
    pipeline and the default; adding ``"tables"`` and/or ``"text"`` runs the
    measurement-record extractors alongside it, writing ``table_extraction``
    and ``text_measurements`` into the output JSON.

    ``figures_from`` reuses figures digitized earlier (see
    ``load_existing_figures``) in place of CaptionMiner, ResultMiner and
    digitization, whatever ``sources`` says; every later step (SI context,
    formulations, cell design, electrodes, structures, SMILES and unit repair,
    registry update, mole fractions, knowledge graph) still runs on them.

    ``parent_statements`` are the main article's electrolyte composition
    statements, given to an SI document: it uses the labels the article
    defines ("2.80 m AlCl3, denoted as 4Al") without restating them.
    ``article_path`` is the main article's XML or PDF, also for an SI
    document, whose abbreviations are usually defined in the article.
    """
    paper_image_dir = Path(paper_image_dir)
    image_dir = paper_image_dir.parent
    sources = tuple(sources or DEFAULT_SOURCES)
    warnings = []

    def _result(status, title=None, output_path=None, kg_path=None, kg_triples=None):
        return {"doi": doi, "provider": provider, "status": status,
                "title": title, "output_path": output_path,
                "kg_path": kg_path, "kg_triples": kg_triples,
                **({"warnings": list(warnings)} if warnings else {}),
                # Also without definitions: the SI pipeline then skips the
                # recipe call for passages this scan has already seen.
                **({"formulation_context": formulation_scan}
                   if formulation_scan.get("definitions") or (formulation_scan.get("registry") or {}).get("signals")
                   else {}),
                # For the SI documents of this article (see article_path, parent_statements).
                **({"article_path": str(content_path)} if provider != "supplementary" else {}),
                **({"composition_statements": list(pp.electrolyte_statements)}
                   if provider != "supplementary" and isinstance(getattr(pp, "electrolyte_statements", None), list)
                   and pp.electrolyte_statements else {})}

    pp = None

    # 3. Preprocessing (provider-aware reader selection)
    print(f"[3/6] Preprocessing paper text and tables ...")
    pp = Preprocessing(content_path, provider=provider, image_base_dir=image_dir, paper_image_dir=paper_image_dir)
    if parent_statements:
        pp.electrolyte_statements = with_parent_statements(pp.electrolyte_statements, parent_statements)
    if not pp.metadata.get("title") and provider != "supplementary":
        # Only the XML readers find a title; a PDF's comes from the DOI's record.
        title = fetch_title(doi)
        if title:
            pp.metadata["title"] = title
    print(f"-> Extracted Title: {pp.metadata.get('title', 'N/A')}")
    print(f"-> Total paragraphs parsed: {len(pp.texts)}")

    text_llm = build_text_llm(openai_api_key=openai_api_key)

    # How the cells were built (format, Li thickness, N/P, electrolyte
    # amount) is usually stated once, in the experimental section. A
    # deterministic scan finds those sentences; they are handed to every
    # extractor and later complete the results that do not restate them.
    design_scan = scan_paper(pp)
    pp.cell_design_statements = cell_design_statements(design_scan)

    from libs.formulations import scan_formulations, apply_formulations
    from libs.formulations import prompt_context as formulation_prompt
    # One registry call composes labels in this text with recipes in the SI
    # excerpts gated during SI context preparation (libs/recipes.py).
    formulation_scan = scan_formulations(
        pp.texts, doi=doi, llm=text_llm,
        asset_id='main' if provider != 'supplementary' else f'si:{Path(content_path).name}',
        inherited=[formulation_context, (supplementary_context or {}).get('formulation_context')],
        supplementary=(supplementary_context or {}).get('recipe_passages'))
    pp.formulation_context_text = formulation_prompt(formulation_scan)

    # Composition sentences and the experimental section ground every
    # extractor in the article body; both are deterministic and free.
    composition_context = _composition_context(pp)
    from libs.supplementary.context import prompt_context, apply_context, enrich_structures
    si_context_text = prompt_context(supplementary_context)
    pp.supplementary_context_text = si_context_text
    if si_context_text:
        composition_context = si_context_text + "\n\n" + composition_context

    # 4-5. Figures: identify the relevant plots, mine their surrounding text,
    # then digitize them. Skipped entirely when "figures" is not requested.
    rm = None
    graph_digitization = {}
    text_result = []
    if figures_from:
        print(f"[4/6] Reusing digitized figures from {figures_from} "
              "(no CaptionMiner, ResultMiner or digitization) ...")
        graph_digitization = load_existing_figures(figures_from, paper_image_dir)
        if graph_digitization:
            print(f"-> {len(graph_digitization)} figure(s): {', '.join(graph_digitization)}")
        else:
            warnings.append(f"No digitized figures found in {figures_from}")
            print(f"   Warning: no digitized figures found in {figures_from}")
            report_issue("reused_figures_missing", f"No digitized figures found in {figures_from} for {doi}",
                         details={"figures_from": str(figures_from)})
    elif "figures" in sources:
        print(f"[4/6] Running CaptionMiner and ResultMiner ...")
        cm = CaptionMiner(pp.caption, openai_api_key, llm=text_llm)
        caption_error = getattr(cm, "error", None)
        if extra_figures:
            cm.add_panels(parse_figure_panels(extra_figures))
        if isinstance(caption_error, str):
            # No answer is not the answer "no figures": the paper stays
            # eligible for another attempt and the result says what is missing.
            missing = "only the requested figures were" if extra_figures else "figures were not"
            warnings.append(f"{missing.capitalize()} extracted: CaptionMiner failed ({caption_error})")
            print(f"CaptionMiner: failed, {missing} extracted ({caption_error})")
            report_issue(
                "caption_mining_failed",
                f"CaptionMiner gave no usable answer for {doi}",
                details={"provider": provider, "n_captions": len(pp.caption or []),
                         "error": caption_error},
            )
            if len(sources) == 1 and not supplementary_context and not extra_figures:
                return _result("caption_mining_failed", title=pp.metadata.get("title"))
            if not extra_figures:
                print("-> Continuing with the remaining sources: "
                      f"{', '.join(s for s in sources if s != 'figures')}.")
        elif cm.cycle_figure_index is None or not cm.index:
            print("CaptionMiner: No target figures/graphs were found to mine in this paper.")
            report_issue(
                "no_target_figures",
                f"CaptionMiner found no cycling-performance figures in {doi}",
                details={"provider": provider, "n_captions": len(pp.caption or [])},
            )
            if len(sources) == 1 and not supplementary_context:
                return _result("no_target_figures", title=pp.metadata.get("title"))
            print("-> Continuing with the remaining sources: "
                  f"{', '.join(s for s in sources if s != 'figures')}.")
        if extra_figures or not (isinstance(caption_error, str) or cm.cycle_figure_index is None or not cm.index):
            rm = ResultMiner(cm.index, pp.caption, pp.texts,
                             openai_api_key=openai_api_key, llm=text_llm)
            print("-> ResultMiner complete.")
            graph_digitization = _digitize_figures(
                doi, cm, rm, pp, paper_image_dir,
                use_vlm_filter=use_vlm_filter,
                digitization_method=digitization_method, vlm_model=vlm_model,
            )
            # The digitized figures are already in hand; a bad answer from
            # the experimental-section miner must not throw them away (and
            # have Prefect redo all six steps).
            try:
                text_result = _merge_experimental(pp, rm, openai_api_key, text_llm)
            except Exception as e:
                print(f"   Warning: experimental-section merge failed: {e}. "
                      "Returning basic summaries.")
                report_issue(
                    "experimental_merge_failed",
                    f"Experimental-section merge failed for {doi}: {e}",
                    details={"provider": provider, "error": str(e)},
                )
                text_result = rm.caption_result_summary

    # Tables: every table of the paper, read into measurement records.
    table_extraction = []
    if "tables" in sources:
        table_extraction = _extract_table_records(
            doi, content_path, provider, paper_image_dir,
            vlm_model=vlm_model, table_method=table_method,
            llm=text_llm, openai_api_key=openai_api_key,
            context_text=composition_context,
        )

    # Text: values stated in running prose and never plotted.
    text_measurements = None
    if "text" in sources:
        text_measurements = _extract_text_records(
            doi, pp, paper_image_dir, llm=text_llm,
            openai_api_key=openai_api_key, context_text=composition_context,
            supplementary=provider == "supplementary",
            si_directories=[d.get("directory") for d in (supplementary_context or {}).get("documents") or []
                            if isinstance(d, dict) and d.get("directory")],
        )

    # Solubility shown as a photograph (a clear vial at 2 M, a sediment at
    # 3 M) is read through its caption. A deterministic caption gate decides
    # whether any model is called at all; see libs/solubility/photos.py.
    photo_records = _extract_photo_solubility(
        doi, pp, paper_image_dir, llm=text_llm, openai_api_key=openai_api_key,
        vlm_model=vlm_model, context_text=composition_context)
    if photo_records:
        text_measurements = (merge_record_sets(text_measurements, photo_records)
                             if text_measurements else photo_records)

    # ── Combine every source into the final output ──
    final_output = {
        "doi": doi,
        "provider": provider,
        "title": pp.metadata.get("title", "N/A"),
        # When the result entered the literature, and when it entered this
        # corpus: "state of the art" questions need both.
        "publication_date": resolve_publication_date(doi),
        "extracted_at": now_iso(),
        "cell_design": design_scan,
        "sources": list(sources) + (["figures"] if figures_from and "figures" not in sources else []),
        "text_extraction": text_result,
        "graph_digitization": graph_digitization,
        "formulation_context": formulation_scan,
    }
    if figures_from:
        final_output["figures_from"] = str(figures_from)
    if warnings:
        final_output["warnings"] = list(warnings)
    if "tables" in sources:
        final_output["table_extraction"] = table_extraction
    if "text" in sources or text_measurements:
        final_output["text_measurements"] = text_measurements

    # A cell-less measurement (conductivity of the bare electrolyte) takes
    # the paper's -ion/-metal chemistry from the cells that name an anode.
    for note in reconcile_paper_chemistry(
            [graph_digitization, table_extraction, text_measurements]):
        print(f"   {note}")

    if supplementary_context:
        final_output["supplementary_context"] = supplementary_context
        try:
            apply_context(final_output, supplementary_context)
        except Exception as exc:
            final_output.setdefault('supplementary_enrichment_diagnostics', []).append(
                {'stage': 'metadata', 'error': type(exc).__name__})
            report_issue('supplementary_context_failed', 'SI metadata enrichment was incomplete',
                         doi=doi, details={'error': type(exc).__name__})

    # Resolve formulation labels before downstream identity repair/registration.
    # Curated role conflicts are quarantined rather than converted into salts.
    final_output['formulation_resolution'] = apply_formulations(final_output, formulation_scan, validate_roles=False)

    # Paper-level cell design, inferred configurations and the 25 °C default
    # for every result that does not state its own. Each filled value is
    # marked with its "source".
    filled = finalize_extracted(final_output)
    # Material metadata can occur far from a plotted measurement. Scan the
    # full main text once and combine it with already grounded SI facts.
    from libs.figure.electrodes import scan_electrodes, annotate_electrodes
    final_output["electrode_context"] = scan_electrodes(pp.texts, text_llm)
    annotate_electrodes(final_output, update_table=True)
    if filled:
        print("-> Filled from the paper / defaults: " + ", ".join(
            f"{field} x{count}" for field, count in filled.most_common()))

    # Names that neither the local table nor PubChem resolved are often
    # acronyms whose structure is drawn in a figure; read them from there.
    # Never fatal: the SMILES are an enrichment of data already extracted.
    try:
        structures = backfill_structure_smiles(final_output, paper_image_dir, vlm_model)
    except Exception as e:
        print(f"   Warning: structure-based SMILES step failed: {e}")
        report_issue("structure_recognition_failed",
                     f"Structure-based SMILES step failed for {doi}: {e}",
                     details={"error": str(e)})
        structures = None
    if structures:
        final_output["figure_structures"] = structures

    if supplementary_context:
        try:
            enrich_structures(final_output, supplementary_context, vlm_model, backfill=backfill_structure_smiles)
        except Exception as exc:
            report_issue("supplementary_structure_failed", "SI structure lookup failed",
                         doi=doi, details={"error": type(exc).__name__})

    # Names still without SMILES: look for the definition the paper states
    # ("diglyme (G2)") and accept only what passes the checks in libs/repair.
    # Off unless --repair / A_LIME_REPAIR asks for it; never fatal.
    try:
        repaired = repair_extracted_output(final_output, doi=doi, content_path=content_path,
                                           paper_dir=paper_image_dir)
        if repaired:
            print("-> SMILES repair: " + ", ".join(
                f"{count} {outcome}" for outcome, count in repaired.most_common()))
    except Exception as e:
        print(f"   Warning: SMILES repair step failed: {e}")
        report_issue("smiles_repair_failed", f"SMILES repair step failed for {doi}: {e}",
                     details={"error": str(e)})

    # Give SMILES repair a chance before quarantining unresolved roles. This
    # second pass validates the reconstructed recipes without replacing them.
    final_output['formulation_resolution'].update(
        apply_formulations(final_output, formulation_scan))

    # An abbreviation the table resolved may mean something else in this paper:
    # the name the article defines for it decides. No model; never fatal.
    try:
        from libs.repair.label_names import apply_text_definitions, article_corpus
        corrected = apply_text_definitions(final_output, load=lambda: article_corpus(
            doi, content_path, paper_image_dir, article_path))
        if corrected:
            final_output["label_definitions"] = corrected
            print("-> Structures corrected from the paper's definitions: " + ", ".join(
                f"{label} = {found['full_name']}" for label, found in corrected.items()))
    except Exception as e:
        print(f"   Warning: checking abbreviations against the article failed: {e}")
        report_issue("label_definition_check_failed",
                     f"Checking abbreviations against the article failed for {doi}: {e}",
                     details={"error": str(e)})

    # The recipe definitions follow the records, whichever step above settled a
    # name; their mole fractions are computed below too. Never fatal.
    try:
        from libs.repair.label_names import align_definitions
        aligned = align_definitions(final_output)
        if aligned:
            print(f"-> Recipe definitions given the paper's own structures: {len(aligned)}")
    except Exception as e:
        print(f"   Warning: aligning recipe definitions failed: {e}")
        report_issue("definition_alignment_failed",
                     f"Aligning recipe definitions with the records failed for {doi}: {e}",
                     details={"error": str(e)})

    # Register resolved identities only after structure/name repair. The CSV
    # update compares standardized structures and preserves source evidence.
    try:
        from libs.SMILES.registry import register_extracted
        final_output["chemical_registry_update"] = register_extracted(final_output)
    except Exception as e:
        print(f"   Warning: chemical registry update failed: {e}")
        report_issue("chemical_registry_update_failed",
                     f"Chemical registry update failed for {doi}: {e}",
                     details={"error": str(e)})

    # Separator, binder, current-collector and carbon names the curated tables
    # do not know go on a list for a person to settle, never into the tables.
    try:
        from libs.components.review import register_extracted as review_components
        to_review = review_components(final_output, pp.texts)
        if to_review:
            print("-> Material names to review: " + ", ".join(to_review))
    except Exception as e:
        print(f"   Warning: component review list update failed: {e}")
        report_issue("component_review_failed",
                     f"Component review list update failed for {doi}: {e}",
                     details={"error": str(e)})

    # Every electrolyte entry also in mole fractions, beside the reported
    # amount and unit. Needs the final SMILES, hence after the backfill; an
    # enrichment like the SMILES, so never fatal either.
    try:
        composition = annotate_molar_composition(final_output)
        if composition:
            print("-> Mole fractions: " + ", ".join(
                f"{count} {status}" for status, count in composition.most_common()))
    except Exception as e:
        print(f"   Warning: mole-fraction conversion failed: {e}")
        report_issue("mol_fraction_failed",
                     f"Mole-fraction conversion failed for {doi}: {e}",
                     details={"error": str(e)})

    # Every solubility also as the solute's mole fraction at saturation,
    # beside the value and unit as printed. Same inputs as the step above.
    try:
        solubility = annotate_solubility(final_output)
        if solubility:
            print("-> Solubility as mole fraction: " + ", ".join(
                f"{count} {status}" for status, count in solubility.most_common()))
    except Exception as e:
        print(f"   Warning: solubility conversion failed: {e}")
        report_issue("solubility_conversion_failed",
                     f"Solubility conversion failed for {doi}: {e}",
                     details={"error": str(e)})

    # The optional unit agent only interprets source evidence. All numerical
    # work still uses the converters above; this hook also serves SI files.
    from libs.repair.units.pipeline import repair_extracted_units
    try:
        unit_repairs = repair_extracted_units(final_output, doi=doi, content_path=content_path,
                                             paper_dir=paper_image_dir)
        if unit_repairs:
            print(f"-> Unit repair: {unit_repairs['counts']}")
    except Exception as exc:
        report_issue('unit_repair_failed', f'Unit repair failed: {type(exc).__name__}', doi=doi)

    print("\n================= EXTRACTED A-LiME DATA =================\n")
    print(json.dumps(final_output, indent=4, ensure_ascii=False))
    print("\n=========================================================\n")

    # Save the final extracted data to a JSON file
    output_json_path = paper_image_dir / "extracted_data.json"
    with open(output_json_path, 'w', encoding='utf-8') as f:
        json.dump(final_output, f, indent=4, ensure_ascii=False)
    print(f"-> Extracted data successfully saved to: {output_json_path}\n")

    # Knowledge graph: an RDF view of the same JSON with shared identities for
    # materials and chemicals. Deterministic and offline, so it is cheap; and
    # the JSON is already on disk, so a failure here must not fail the paper.
    kg_path = kg_triples = None
    if build_kg:
        kg_path, kg_triples = _write_knowledge_graph(final_output, paper_image_dir, kg_points)

    if not (graph_digitization or table_extraction or (text_measurements or {}).get("rows")):
        return _result("no_data_extracted", title=final_output["title"],
                       output_path=str(output_json_path),
                       kg_path=kg_path, kg_triples=kg_triples)

    return _result("extracted", title=final_output["title"],
                   output_path=str(output_json_path),
                   kg_path=kg_path, kg_triples=kg_triples)


def with_parent_statements(own, parent, max_statements=15):
    """The main article's composition statements, marked, ahead of an SI document's own.

    An SI caption says "DCE41" and its text never defines it; the article
    does. Its statements go first so they survive a prompt's context cap.
    """
    own = [s for s in own or [] if isinstance(s, str)]
    marked = [f"[main article] {s}" for s in parent[:max_statements] if isinstance(s, str) and s not in own]
    return marked + own


def _composition_context(pp):
    """Electrolyte-composition sentences plus the experimental section, as one string.

    Solvent ratios and salt concentrations are stated once, usually far from
    the table or sentence that relies on them, so they are collected
    separately and handed to every extractor explicitly. Composition
    statements go first so they survive a prompt's context cap.
    """
    context = getattr(pp, 'formulation_context_text', '')
    parts = [context] if isinstance(context, str) and context else []
    statements = getattr(pp, "electrolyte_statements", None)
    if isinstance(statements, list) and statements:
        parts.append(
            "Electrolyte composition statements found in the paper "
            "(use these for solvent ratios, salt concentrations and additive "
            "amounts):\n" + "\n".join(f"- {s}" for s in statements)
        )
    build = _cell_build_block(pp)
    if build:
        parts.append(build)
    if pp.experimental_texts:
        parts.extend(pp.experimental_texts)
    return "\n\n".join(parts)


def _cell_build_block(pp):
    """The cell-build sentences of the paper as one prompt block, or ``""``."""
    statements = getattr(pp, "cell_design_statements", None)
    if not (isinstance(statements, list) and statements):
        return ""
    return ("Cell build statements found in the paper (use these for cell format, "
            "anode thickness, cathode loading, N/P ratio and electrolyte amount):\n"
            + "\n".join(f"- {s}" for s in statements))


_PREDICTION_FILE_RE = re.compile(r"Fig(\d+)_vlm\.json")


def load_existing_figures(source, paper_image_dir=None) -> dict:
    """``graph_digitization`` from figures digitized earlier, so a re-run need not digitize again.

    ``source`` is either a directory of ``Fig<N>_vlm.json`` predictions (a
    Source Data benchmark run: ``benchmarks/source_data/data/<doi>/pred/<run>/``)
    or an ``extracted_data.json`` (or the directory holding one) whose
    ``graph_digitization`` is reused as is. A benchmark figure image
    (``Fig<N>.png`` beside ``pred/``) is copied into ``paper_image_dir`` as
    ``Figure<N>.png`` unless the downloaded paper already has that file.
    """
    import shutil
    source = Path(source)
    document = source / "extracted_data.json" if source.is_dir() else source
    if document.is_file():
        data = json.loads(document.read_text(encoding="utf-8"))
        figures = data.get("graph_digitization") if isinstance(data, dict) else None
        return {k: v for k, v in (figures or {}).items() if isinstance(v, dict)}
    figures = {}
    for path in source.glob("Fig*_vlm.json"):
        m = _PREDICTION_FILE_RE.fullmatch(path.name)
        if not m:
            continue
        entry = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entry, dict):
            continue
        number = int(m.group(1))
        key = f"Figure{number}"
        panels = sorted({s.get("panel") for s in entry.get("series") or []
                         if isinstance(s, dict) and s.get("panel")})
        figures[number] = (key, {"target_panels": panels, "source": f"{key}.png", **entry})
        image = source.parent.parent / f"Fig{number}.png"
        if paper_image_dir is not None and image.is_file():
            target = Path(paper_image_dir) / f"{key}.png"
            if not target.exists():
                shutil.copy2(image, target)
    return dict(figures[n] for n in sorted(figures))


def _digitize_figures(doi, cm, rm, pp, paper_image_dir, use_vlm_filter=True,
                      digitization_method="ocr", vlm_model="openai/gpt-4o"):
    """Step 5: digitize every figure CaptionMiner flagged. Returns the dict keyed Figure<N>."""
    method_label = {"vlm": "VLM", "calibrated": "VLM + calibrated pixel tracing"}.get(digitization_method, "MatGD (OCR)")
    print(f"[5/6] Digitizing cycling-performance figures with {method_label} ...")

    # Load captions to pass context to VLM digitizer
    captions_for_vlm = {}
    if digitization_method in {"vlm", "calibrated"}:
        captions_json_path = paper_image_dir / "captions.json"
        if captions_json_path.exists():
            try:
                with open(captions_json_path, "r", encoding="utf-8") as f:
                    captions_list = json.load(f)
                for cap in captions_list:
                    # Map "Figure 3" -> caption text
                    nums = re.findall(r'[Ss]?\d+', cap.get('label', ''))
                    if nums:
                        captions_for_vlm[nums[0]] = cap.get('caption', '')
            except Exception as e:
                print(f"   Warning: Could not load captions.json for VLM: {e}")

    graph_digitization = {}
    skipped_vlm = 0
    # One pass per figure, however many of its panels were flagged.
    panels_by_figure = {}
    for figure_num, graph_label in cm.index:
        labels = panels_by_figure.setdefault(figure_num, [])
        if graph_label not in labels:
            labels.append(graph_label)
    for figure_num, graph_labels in panels_by_figure.items():
        target = ", ".join(graph_labels)
        fig_filename = f"Figure{figure_num}.png"
        fig_path = paper_image_dir / fig_filename
        if not fig_path.exists():
            print(f"   Warning: {fig_filename} not found, skipping digitization.")
            continue

        # --- VLM pre-screening (runs regardless of digitization method) ---
        if use_vlm_filter:
            print(f"   Checking {fig_filename} with VLM classifier ...")
            if not is_relevant_plot(fig_path, use_vlm=True, confidence_mode="permissive"):
                print(f"   -> {fig_filename} classified as non-plot (icon/logo/photo). Skipping.")
                skipped_vlm += 1
                continue
            print(f"   -> {fig_filename} classified as relevant plot. Proceeding.")

        # Create a sub-directory for digitization outputs per figure
        digitize_out_dir = paper_image_dir / f"digitized_Figure{figure_num}"
        digitize_out_dir.mkdir(exist_ok=True, parents=True)

        print(f"   Digitizing {fig_filename} (target panel: {target}) ...")

        # ── Branch: OCR-based (MatGD) vs VLM-based digitization ──
        if digitization_method in {"vlm", "calibrated"}:
            caption_text = captions_for_vlm.get(str(figure_num), "")
            # Ground the VLM in the article body: paragraphs discussing this
            # figure plus the experimental section (electrolyte composition,
            # cell assembly) when one was detected.
            context_parts = []
            if getattr(pp, "supplementary_context_text", ""):
                context_parts.append(pp.supplementary_context_text)
            # Composition sentences go first so they survive the digitizer's
            # context cap; they are where solvent ratios and salt
            # concentrations live, and are usually far from the figure text.
            statements = getattr(pp, "electrolyte_statements", None)
            if isinstance(statements, list) and statements:
                context_parts.append(
                    "Electrolyte composition statements found in the paper "
                    "(use these for solvent ratios, salt concentrations and "
                    "additive amounts):\n"
                    + "\n".join(f"- {s}" for s in statements)
                )
            build = _cell_build_block(pp)
            if build:
                context_parts.append(build)
            context_parts.extend(rm.graph_text_dict.get(figure_num, []))
            if pp.experimental_texts:
                context_parts.extend(pp.experimental_texts)
            dig_result = digitize_figure_vlm(
                image_path=fig_path,
                output_dir=digitize_out_dir,
                vlm_model=vlm_model,
                caption_text=caption_text,
                context_text="\n\n".join(context_parts),
                target_panels=parse_panel_labels(graph_labels),
                panel_inventory=True,
                calibrated=digitization_method == "calibrated",
                max_points=int(os.getenv("A_LIME_VLM_MAX_POINTS") or 0) or None,
            )
        else:
            dig_result = digitize_figure(
                image_path=fig_path,
                output_dir=digitize_out_dir,
                method="auto",
                use_ocr=True,
            )

        if dig_result is not None:
            n_series = len(dig_result.get("series", []))
            n_warnings = len(dig_result.get("warnings", []))
            print(f"   -> Extracted {n_series} data series ({n_warnings} warnings).")
            graph_digitization[f"Figure{figure_num}"] = {
                "target_panels": graph_labels,
                "source": fig_filename,
                **dig_result,
            }
        else:
            print(f"   -> Digitization failed for {fig_filename} ({method_label}).")
            report_issue(
                "digitization_failed",
                f"{fig_filename} in {doi} produced no data series ({method_label})",
                details={"figure": fig_filename, "method": digitization_method,
                         "target_panel": target},
            )

    if skipped_vlm > 0:
        print(f"-> VLM filter skipped {skipped_vlm} non-plot image(s).")
    if graph_digitization:
        print(f"-> Graph digitization complete for {len(graph_digitization)} figure(s).")
    else:
        print("-> No figures were successfully digitized.")
    return graph_digitization


def _merge_experimental(pp, rm, openai_api_key, text_llm):
    """Step 6: mine the experimental section and merge it into the figure summaries."""
    print(f"[6/6] Extracting experimental details and merging ...")
    if pp.experimental_texts is None and not getattr(pp, 'supplementary_context_text', '') and not getattr(pp, 'formulation_context_text', ''):
        print("-> No experimental sections detected. Returning basic summaries.")
        return rm.caption_result_summary

    em = All_ExperimentalMiner(
        [*(pp.experimental_texts or []), *([pp.supplementary_context_text] if getattr(pp, "supplementary_context_text", "") else []),
         *([pp.formulation_context_text] if isinstance(getattr(pp, 'formulation_context_text', None),str) and pp.formulation_context_text else [])],
        rm.caption_result_summary,
        openai_api_key=openai_api_key,
        llm=text_llm,
    )
    if not em.material and not em.measurement:
        print("-> No details matched in experimental sections. Returning basic summaries.")
        return rm.caption_result_summary
    mg = Merge(em.cell_summary, em.summary_dict)
    return mg.merge_summary


def _extract_table_records(doi, content_path, provider, paper_image_dir,
                           vlm_model="openai/gpt-4o", table_method="auto",
                           llm=None, openai_api_key=None, context_text=""):
    """Locate every table of the paper and mine it into measurement records."""
    print("[tables] Locating tables ...")
    try:
        tables = extract_tables(content_path, provider, paper_image_dir)
    except Exception as e:
        print(f"   Warning: table location failed: {e}")
        report_issue("table_location_failed",
                     f"Could not locate tables in {doi}: {e}",
                     details={"provider": provider, "error": str(e)})
        return []

    if not tables:
        print("-> No tables found in this paper.")
        return []
    print(f"-> Found {len(tables)} table(s): "
          f"{', '.join(t.label for t in tables)}")

    records = []
    out_dir = paper_image_dir / "tables"
    for table in tables:
        reader = "VLM" if (table_method == "vlm" or
                           (table_method == "auto" and table.image_path)) else "text LLM"
        print(f"   Reading {table.label} with the {reader} ...")
        try:
            result = mine_table(
                table, method=table_method, vlm_model=vlm_model, llm=llm,
                openai_api_key=openai_api_key, context_text=context_text,
                output_dir=out_dir,
            )
        except Exception as e:
            print(f"   -> {table.label} failed: {e}")
            report_issue("table_mining_failed",
                         f"{table.label} of {doi} could not be mined: {e}",
                         details={"table": table.label, "error": str(e)})
            continue
        if result is None:
            print(f"   -> {table.label} produced no records (the model call failed or "
                  "its answer was not JSON; the monitor issue log has the reason).")
            report_issue("table_no_records",
                         f"{table.label} of {doi} produced no measurement records",
                         details={"table": table.label})
            continue
        n_measurements = count_measurements(result)
        quoted = sum(1 for row in result["rows"] if row["is_this_work"] is False)
        suffix = f" ({quoted} credited to other papers)" if quoted else ""
        print(f"   -> {len(result['rows'])} row(s), {n_measurements} measurement(s){suffix}.")
        records.append(result)

    total = sum(count_measurements(r) for r in records)
    print(f"-> Tables complete: {total} measurement(s) from {len(records)} table(s).")
    return records


def _extract_text_records(doi, pp, paper_image_dir, llm=None, openai_api_key=None,
                          context_text="", supplementary=False, si_directories=()):
    """Harvest measurement sentences from the body text and mine them.

    A sentence citing a figure ("As shown in Fig. 4b, ...") is mined with that
    figure's caption, where its test conditions are usually stated. The main
    text's "Supplementary Fig. N" references use the SI captions when exactly
    one prepared SI document (``si_directories``) has them; with several, a
    figure number would be ambiguous.
    """
    print("[text] Harvesting measurement statements ...")
    sentences = harvest(pp.texts)
    if not sentences:
        print("-> No sentences stating a measured value were found.")
        return None
    print(f"-> {len(sentences)} candidate sentence(s); mining ...")

    try:
        result = mine_statements(
            sentences, llm=llm, openai_api_key=openai_api_key,
            context_text=context_text, doi=doi,
            preceding=antecedents(pp.texts, sentences),
            captions=_cited_captions(sentences, paper_image_dir, supplementary, si_directories),
        )
    except Exception as e:
        print(f"   Warning: in-text statement mining failed: {e}")
        report_issue("text_statement_mining_failed",
                     f"In-text measurement mining failed for {doi}: {e}",
                     details={"error": str(e)})
        return None

    if result is None:
        print("-> No measurement records came back.")
        return None

    n_measurements = count_measurements(result)
    quoted = sum(1 for row in result["rows"] if row["is_this_work"] is False)
    suffix = f" ({quoted} credited to other papers)" if quoted else ""
    print(f"-> {len(result['rows'])} record(s), {n_measurements} measurement(s){suffix}.")

    out_dir = paper_image_dir / "tables"
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "text_statements_records.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    return result


def _load_captions(paper_image_dir):
    """The document's ``captions.json`` list, or ``[]``."""
    path = Path(paper_image_dir) / "captions.json"
    try:
        captions = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return captions if isinstance(captions, list) else []


def _cited_captions(sentences, paper_image_dir, supplementary, si_directories=()):
    """Captions of the figures each sentence cites, from this document and its SI."""
    found = cited_captions(sentences, _load_captions(paper_image_dir), supplementary=supplementary)
    si = [c for c in (_load_captions(d) for d in si_directories or ()) if c]
    if not supplementary and len(si) == 1:
        for sentence, text in cited_captions(sentences, si[0], supplementary=True).items():
            found[sentence] = f"{found[sentence]} | {text}" if sentence in found else text
    return found


def _extract_photo_solubility(doi, pp, paper_image_dir, llm=None, openai_api_key=None,
                              vlm_model=None, context_text=""):
    """Solubility bounds from vial photographs, via their captions. Never fatal."""
    from libs.solubility.photos import mine_photo_solubility, photo_mode
    if photo_mode() == "off":
        return None
    try:
        result = mine_photo_solubility(
            paper_image_dir, pp.texts, llm=llm, openai_api_key=openai_api_key,
            vlm_model=vlm_model, context_text=context_text, doi=doi)
    except Exception as e:
        print(f"   Warning: solubility-photo step failed: {e}")
        report_issue("solubility_photo_failed",
                     f"Solubility-photo step failed for {doi}: {e}",
                     details={"error": str(e)})
        return None
    if result is None:
        return None
    spent = result["source"]["photo_solubility"]
    print(f"[photos] {len(result['rows'])} solubility bound(s) from the caption(s) of "
          f"Figure {', '.join(spent['figures_considered'])} "
          f"({spent['text_calls']} text call, {spent['vision_calls']} vision call(s)).")
    out_dir = paper_image_dir / "tables"
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "solubility_photo_records.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    return result


def _write_knowledge_graph(final_output, paper_image_dir, include_points=False):
    """Write ``knowledge_graph.ttl`` beside the JSON; report (never raise) on failure."""
    try:
        path, n_triples = write_paper_graph(final_output, paper_image_dir,
                                            include_points=include_points)
    except Exception as e:
        print(f"   Warning: knowledge graph not built: {e}")
        report_issue(
            "kg_build_failed",
            f"Knowledge graph could not be built for {final_output.get('doi')}: {e}",
            details={"error": str(e), "output_dir": str(paper_image_dir)},
        )
        return None, None
    print(f"-> Knowledge graph ({n_triples} triples) saved to: {path}\n")
    return str(path), n_triples


# ═══════════════════════════════════════════════════════════════════════════
# Local PDF path (no download)
# ═══════════════════════════════════════════════════════════════════════════

LOCAL_IMAGE_DIR = Path("./local_LMB_image")


def run_local_pdf_extraction(pdf_paths, openai_api_key=None, doi=None,
                             use_vlm_filter=True, digitization_method="ocr",
                             vlm_model="openai/gpt-4o",
                             build_kg=True, kg_points=False,
                             sources=DEFAULT_SOURCES, table_method="auto",
                             supplementary="off", supplementary_options=None, api_keys=None,
                             figures_from=None, extra_figures=None):
    """Run the extraction pipeline on PDF files that are already on disk.

    The main manuscript is not downloaded: figures and captions are pulled from each PDF
    exactly as for the Wiley/OpenAlex paths, then the same text mining and
    digitization steps run. Outputs go to ``local_LMB_image/<name>/``, where
    ``<name>`` is ``doi`` (if given, only allowed with a single PDF) or the
    PDF's file stem.

    With a DOI, supplementary acquisition/extraction can be enabled just as
    for downloaded manuscripts. Python callers opt in with ``supplementary``;
    the CLI defaults to ``extract`` when a DOI is provided.

    Returns one status dict per PDF (see ``_extract_one``); a missing file
    yields status ``pdf_not_found`` and a PDF whose figures could not be
    extracted yields ``prepare_failed``.
    """
    pdf_paths = [Path(p) for p in pdf_paths]
    if doi and len(pdf_paths) != 1:
        raise ValueError("A DOI can only be given together with exactly one --pdf file.")
    if supplementary != "off" and not doi:
        raise ValueError("A DOI is required for supplementary information alongside a local PDF.")
    if figures_from and len(pdf_paths) != 1:
        raise ValueError("Reused figures (figures_from) belong to exactly one --pdf file.")
    if extra_figures and len(pdf_paths) != 1:
        raise ValueError("Requested figures (extra_figures) belong to exactly one --pdf file.")
    results = []
    for pdf_path in pdf_paths:
        identifier = doi or pdf_path.stem
        with run_context(doi=identifier):
            results.append(run_download_and_extraction(
                identifier, api_keys or {}, local_pdf=pdf_path,
                openai_api_key=openai_api_key, use_vlm_filter=use_vlm_filter,
                digitization_method=digitization_method, vlm_model=vlm_model,
                build_kg=build_kg, kg_points=kg_points,
                sources=sources, table_method=table_method,
                supplementary=supplementary, supplementary_options=supplementary_options,
                **({"figures_from": figures_from} if figures_from else {}),
                **({"extra_figures": extra_figures} if extra_figures else {}),
            ))
    return results


def _extract_local_pdf(pdf_path, identifier, openai_api_key=None,
                       use_vlm_filter=True, digitization_method="ocr",
                       vlm_model="openai/gpt-4o",
                       build_kg=True, kg_points=False,
                       sources=DEFAULT_SOURCES, table_method="auto", before_extraction=None,
                       figures_from=None, extra_figures=None):
    provider = "local"

    def _result(status, title=None, output_path=None):
        return {"doi": identifier, "provider": provider, "status": status,
                "title": title, "output_path": output_path,
                "kg_path": None, "kg_triples": None}

    pdf_path = Path(pdf_path)
    if not pdf_path.is_file():
        print(f"Error: PDF not found: {pdf_path}")
        report_issue("pdf_not_found", f"Local PDF not found: {pdf_path}",
                     details={"pdf_path": str(pdf_path)})
        return _result("pdf_not_found")

    paper_image_dir = LOCAL_IMAGE_DIR / identifier.replace("/", "_")
    paper_image_dir.mkdir(exist_ok=True, parents=True)
    print(f"[1/6] Using local PDF (no download): {pdf_path}")
    try:
        _prepare_pdf_for_extraction(pdf_path, paper_image_dir)
    except Exception as e:
        print(f"Error extracting figures/captions from {pdf_path}: {e}")
        report_issue("prepare_failed",
                     f"Figure/caption extraction failed for local PDF {pdf_path}: {e}",
                     details={"pdf_path": str(pdf_path), "error": str(e)})
        return _result("prepare_failed")

    supplementary_context = before_extraction(identifier, provider, str(pdf_path), paper_image_dir) if before_extraction else None
    return _run_extraction_pipeline(
        identifier, provider, str(pdf_path), paper_image_dir,
        openai_api_key=openai_api_key, use_vlm_filter=use_vlm_filter,
        digitization_method=digitization_method, vlm_model=vlm_model,
        build_kg=build_kg, kg_points=kg_points,
        sources=sources, table_method=table_method,
        **({"supplementary_context": supplementary_context} if supplementary_context else {}),
        **({"figures_from": figures_from} if figures_from else {}),
        **({"extra_figures": extra_figures} if extra_figures else {}),
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the A-LiME extraction pipeline on a paper, either by DOI "
                    "(downloaded from the publisher) or from PDF file(s) already on disk.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "doi", nargs="?", metavar="DOI", default=None,
        help="DOI of the paper to process, e.g. 10.1002/bte2.20240002. "
             "Elsevier, Springer Nature, and Wiley DOIs are all supported; "
             "unrecognized publishers fall back to the OpenAlex open-access path.",
    )
    parser.add_argument(
        "--doi", dest="doi_opt", default=None,
        help="Alternative way to pass the DOI (overrides the positional argument if both are given).",
    )
    parser.add_argument(
        "--pdf", nargs="+", metavar="PATH", default=None,
        help="Path(s) to PDF file(s) already on disk. Skips the download and runs "
             "figure/caption extraction plus the full pipeline on each file; results go to "
             "local_LMB_image/<file stem>/. A DOI may be given alongside a single --pdf to "
             "label its output and download/extract SI. Without a DOI, SI is off. "
             "--provider and --oa-url are not used with --pdf.",
    )
    parser.add_argument(
        "--si", nargs="+", action="extend", metavar="PATH",
        help="Local SI file(s) to import and use instead of online SI acquisition. "
             "Requires a DOI; works with --pdf or a downloaded manuscript. "
             "PDF and DOCX SI can be mined; other supported formats are stored only.",
    )
    parser.add_argument(
        "--provider", choices=["elsevier", "springer", "wiley", "openalex"], default=None,
        help="Force a specific publisher provider instead of auto-detecting it from the DOI.",
    )
    parser.add_argument(
        "--oa-url", default=None,
        help="Optional direct Open Access PDF URL; otherwise OpenAlex is queried by DOI.",
    )

    from libs.supplementary.__main__ import add_arguments
    add_arguments(parser, default=None)

    llm_group = parser.add_argument_group("LLM backend (text mining)")
    llm_group.add_argument(
        "--llm-backend", choices=["openai-compatible", "ollama", "openrouter", "command", "claude-code"],
        default=None,
        help="Text-extraction LLM backend. Defaults to the A_LIME_LLM_BACKEND env var, "
             "or 'openai-compatible' if that is also unset. Use 'ollama' to run fully "
             "against a local Ollama model, 'openrouter' for any OpenRouter model "
             "(OPENROUTER_API_KEY; pair with --vlm-model openrouter/<vendor>/<model>), or "
             "'claude-code' to use the signed-in Claude Code CLI (no API key; pair with "
             "--vlm-model claude-code).",
    )
    llm_group.add_argument(
        "--llm-model", default=None,
        help="Text-extraction model name, e.g. 'gpt-4' (openai-compatible), "
             "'llama3.1' (ollama) or 'anthropic/claude-sonnet-4.5' (openrouter: "
             "vendor/model as listed at openrouter.ai/models). Defaults to the "
             "A_LIME_LLM_MODEL env var.",
    )
    llm_group.add_argument(
        "--llm-base-url", default=None,
        help="Base URL for the text-extraction backend: an Ollama server URL "
             "(default http://localhost:11434) or a custom OpenAI-compatible endpoint.",
    )
    llm_group.add_argument(
        "--openai-api-key", default=None,
        help="API key for the LLM mining steps. Defaults to A_LIME_LLM_API_KEY or "
             "OPENAI_API_KEY from the environment/.env file. Not needed for --llm-backend ollama; "
             "--llm-backend openrouter reads OPENROUTER_API_KEY instead.",
    )

    vlm_group = parser.add_argument_group("Figure digitization")
    vlm_group.add_argument(
        "--use-vlm-filter", action="store_true", default=False,
        help="Use a VLM classifier to pre-screen figures (reject icons/logos/photos) before digitization.",
    )
    vlm_group.add_argument(
        "--digitization-method", choices=["ocr", "vlm", "calibrated"], default="ocr",
        help="Use 'ocr' for MatGD/Tesseract, 'vlm' for panel-based readings, or 'calibrated' "
             "to refine those readings from tick-calibrated image pixels.",
    )
    vlm_group.add_argument(
        "--vlm-model", default="openai/gpt-4o",
        help="litellm-compatible model id used when --digitization-method vlm, e.g. "
             "'openai/gpt-4o', 'gemini/gemini-2.0-flash', or a local Ollama vision model "
             "such as 'ollama/llama3.2-vision'. 'openrouter/<vendor>/<model>' (e.g. "
             "'openrouter/google/gemini-2.5-flash') uses OpenRouter with OPENROUTER_API_KEY. "
             "'claude-code' (or 'claude-code/sonnet') uses the signed-in Claude Code CLI "
             "instead of an API key.",
    )
    vlm_group.add_argument(
        "--figures-from", default=None, metavar="PATH",
        help="Reuse figures digitized earlier instead of digitizing them again: a directory "
             "of Fig<N>_vlm.json predictions (e.g. benchmarks/source_data/data/<doi>/pred/<run>) "
             "or an extracted_data.json whose graph_digitization is kept. CaptionMiner, "
             "ResultMiner and digitization are skipped for the main manuscript; every later "
             "step (SI context, repairs, registry, knowledge graph) still runs on these figures. "
             "Combine with --sources tables,text so SI figures are not digitized either.",
    )

    vlm_group.add_argument(
        "--extra-figures", default=None, metavar="LIST",
        help="Figures or panels of the main manuscript to digitize besides those picked from "
             "the captions, e.g. '2a,5b,10'. By default only cycling and electrolyte-property "
             "plots are read; use this for voltammograms, spectra and other plots.",
    )

    source_group = parser.add_argument_group("Data sources")
    source_group.add_argument(
        "--sources", default=",".join(DEFAULT_SOURCES),
        help="Comma-separated list of what to extract: 'figures' (identify "
             "cycling/property plots and digitize them), 'tables' (read every "
             "table into measurement records) and/or 'text' (mine values stated "
             "in running prose). 'all' selects every source. Tables and text are "
             "additive: with the default, nothing about the existing pipeline "
             "changes.",
    )
    source_group.add_argument(
        "--table-method", choices=["auto", "vlm", "text"], default="auto",
        help="How a table is read. 'auto' sends a table region rendered from a "
             "PDF to the vision model (--vlm-model) and publisher XML markup to "
             "the text LLM. 'vlm' and 'text' force one reader. Only used with "
             "--sources tables.",
    )

    from libs.repair.pipeline import add_arguments as add_repair_arguments
    add_repair_arguments(parser)
    from libs.repair.units.pipeline import add_arguments as add_unit_repair_arguments
    add_unit_repair_arguments(parser)

    kg_group = parser.add_argument_group("Knowledge graph")
    kg_group.add_argument(
        "--no-knowledge-graph", dest="build_kg", action="store_false", default=True,
        help="Do not write knowledge_graph.ttl next to extracted_data.json. The graph "
             "is an offline RDF view of the JSON (see libs/kg and "
             "build_knowledge_graph.py); it costs no model calls.",
    )
    kg_group.add_argument(
        "--kg-points", action="store_true", default=False,
        help="Also inline every digitized (x, y) point into the knowledge graph.",
    )

    args = parser.parse_args(argv)

    try:
        args.sources = parse_sources(args.sources)
    except ValueError as e:
        parser.error(str(e))

    args.doi = args.doi_opt or args.doi
    if args.supplementary is None:
        args.supplementary = "off" if args.pdf and not args.doi else "extract"
    if args.si:
        if not args.doi:
            parser.error("--si requires a DOI (positional or --doi) to identify the parent paper.")
        if args.supplementary not in {"download", "extract"}:
            parser.error("--si requires --supplementary download or extract.")
        missing = [p for p in args.si if not Path(p).is_file()]
        if missing:
            parser.error("SI file(s) not found: " + ", ".join(missing))
    if args.figures_from:
        if not Path(args.figures_from).exists():
            parser.error(f"--figures-from path not found: {args.figures_from}")
        if args.pdf and len(args.pdf) != 1:
            parser.error("--figures-from belongs to exactly one paper: give a single --pdf.")
    if args.extra_figures:
        try:
            parse_figure_panels(args.extra_figures)
        except ValueError as error:
            parser.error(f"--extra-figures: {error}")
        if args.figures_from:
            parser.error("--extra-figures cannot be combined with --figures-from, which digitizes nothing.")
        if "figures" not in parse_sources(args.sources):
            parser.error("--extra-figures requires 'figures' in --sources.")
        if args.pdf and len(args.pdf) != 1:
            parser.error("--extra-figures belongs to exactly one paper: give a single --pdf.")
    if args.pdf:
        if args.supplementary != "off" and not args.doi:
            parser.error("--supplementary requires --doi alongside --pdf.")
        if args.doi and len(args.pdf) != 1:
            parser.error("A DOI can only be combined with exactly one --pdf file.")
        if args.provider or args.oa_url:
            parser.error("--provider and --oa-url do not apply when --pdf is used.")
        missing = [p for p in args.pdf if not Path(p).is_file()]
        if missing:
            parser.error("PDF file(s) not found: " + ", ".join(missing))
    else:
        if not args.doi:
            parser.error("A DOI (positional or --doi) or --pdf PATH is required.")

    return args


def main(argv=None):
    """Command-line entry point; returns one status dict per paper processed.

    See ``_extract_one`` for the dict. ``mcp_server.py`` runs this in a
    subprocess so the CLI's argument checks also guard MCP tool calls.
    """
    # Load environment variables from .env file
    load_dotenv()

    args = parse_args(argv)

    # CLI flags for the LLM backend take precedence over whatever is already
    # set in the environment/.env file, so `--llm-backend ollama` works
    # without having to edit .env.
    if args.llm_backend:
        os.environ["A_LIME_LLM_BACKEND"] = args.llm_backend
    if args.llm_model:
        os.environ["A_LIME_LLM_MODEL"] = args.llm_model
        if (os.getenv("A_LIME_LLM_BACKEND") or "").lower() == "claude-code":
            os.environ["A_LIME_CLAUDE_MODEL"] = args.llm_model
    if args.llm_base_url:
        os.environ["A_LIME_LLM_BASE_URL"] = args.llm_base_url
    from libs.repair.pipeline import apply_options as apply_repair_options
    apply_repair_options(args.repair, args.repair_model)
    from libs.repair.units.pipeline import apply_options as apply_unit_repair_options
    apply_unit_repair_options(args.repair_units, args.repair_units_model, args.repair_units_max_calls)

    OPENAI_API_KEY = args.openai_api_key or os.getenv("OPENAI_API_KEY")

    # Collect all provider API keys (still env/`.env`-driven; these are
    # publisher TDM credentials, not something you'd want on the command line).
    API_KEYS = {
        'elsevier': os.getenv("ELSEVIER_API_KEY"),
        'wiley': os.getenv("TDM_API_KEY"),
        'springer': os.getenv("SPRINGER_API_KEY"),
    }

    from libs.supplementary.__main__ import options_from
    supplementary_options = options_from(args)
    if args.si:
        supplementary_options["local_files"] = args.si

    # A direct run is a run like the search script's and the flow's: it gets a
    # ``runs`` row and a ``papers`` status, so those entry points know the
    # paper is done. (They record their own attempts and never call main().)
    store = get_store()
    run_id = store.start_run(trigger="download_and_extract") if store else None
    identifiers = [args.doi] if args.doi else [Path(p).stem for p in args.pdf or []]
    results = []
    try:
        with run_context(run_id=run_id):
            if args.pdf:
                results = run_local_pdf_extraction(
                    args.pdf, OPENAI_API_KEY, doi=args.doi,
                    use_vlm_filter=args.use_vlm_filter,
                    digitization_method=args.digitization_method,
                    vlm_model=args.vlm_model,
                    build_kg=args.build_kg, kg_points=args.kg_points,
                    sources=args.sources, table_method=args.table_method,
                    supplementary=args.supplementary, supplementary_options=supplementary_options,
                    api_keys=API_KEYS, figures_from=args.figures_from,
                    extra_figures=args.extra_figures,
                )
            else:
                results = [run_download_and_extraction(
                    args.doi, API_KEYS, OPENAI_API_KEY,
                    provider=args.provider,
                    oa_url=args.oa_url,
                    use_vlm_filter=args.use_vlm_filter,
                    digitization_method=args.digitization_method,
                    vlm_model=args.vlm_model,
                    build_kg=args.build_kg, kg_points=args.kg_points,
                    sources=args.sources, table_method=args.table_method,
                    supplementary=args.supplementary, supplementary_options=supplementary_options,
                    figures_from=args.figures_from,
                    extra_figures=args.extra_figures,
                )]
    except Exception as exc:
        if len(identifiers) == 1:
            _record_cli_attempt(store, run_id, {"doi": identifiers[0], "status": "failed"}, error=exc)
        _finish_cli_run(store, run_id, results, failed=1)
        raise
    for result in results:
        _record_cli_attempt(store, run_id, result)
    _finish_cli_run(store, run_id, results)
    return results


def _record_cli_attempt(store, run_id, result, error=None):
    """``papers`` row for one direct run; never fails the run."""
    if store is None or not (result or {}).get("doi"):
        return
    try:
        store.record_attempt(
            result["doi"], result.get("status") or "unknown", provider=result.get("provider"),
            title=result.get("title"), output_path=result.get("output_path"), run_id=run_id,
            error=str(error) if error else None,
            kg_path=result.get("kg_path"), kg_triples=result.get("kg_triples"))
    except Exception as exc:
        print(f"Warning: could not record {result['doi']} in data/alime.db: {exc}")


def _finish_cli_run(store, run_id, results, failed=0):
    if store is None or run_id is None:
        return
    try:
        statuses = [r.get("status") for r in results if r]
        store.finish_run(run_id, searched=len(statuses) + failed,
                         extracted=statuses.count("extracted"),
                         skipped=sum(s not in ("extracted", "failed") for s in statuses),
                         failed=failed + statuses.count("failed"))
    except Exception as exc:
        print(f"Warning: could not close run {run_id} in data/alime.db: {exc}")


if __name__ == "__main__":
    main()
