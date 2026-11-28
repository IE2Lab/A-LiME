"""Download manuscript PDF/XML via publisher TDM, then OpenAlex OA PDFs.

Usage: uv run python download_pdf.py --doi 10.1002/adma.202515906
Elsevier and Springer TDM supply XML; Wiley and OpenAlex supply PDF.
A successful download is recorded in data/paper_registry.csv with status
``downloaded`` (never replacing the status of an earlier extraction).
"""

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from libs.crawling.manuscript import acquire_manuscript, fetch_pdf
from libs.crawling.provider_detect import detect_provider


def download_manuscript(doi, api_keys, *, provider=None, oa_url=None, output_dir="downloads"):
    """Acquire one manuscript without loading or running extraction models."""
    if provider is None:
        try:
            provider = detect_provider(doi)
        except ValueError:
            provider = "openalex"
    directory = Path(output_dir) / doi.replace("/", "_")
    directory.mkdir(parents=True, exist_ok=True)

    def publisher_download(chosen, key):
        if chosen == "wiley":
            from libs.crawling.wiley_download import wiley_pdf_download
            return Path(wiley_pdf_download(key, doi, directory))
        path = directory / (doi.replace("/", "_") + ".xml")
        if chosen == "elsevier":
            from libs.crawling.elsevier_download import elsevier_text_download
            text = elsevier_text_download(key, doi, output=str(path))
            if not any(marker in text for marker in ("<ce:sections", "<xocs:rawtext", "<ce:para")):
                path.unlink(missing_ok=True)
                raise ValueError("Elsevier returned metadata without manuscript full text")
        else:
            from libs.crawling.springer_download import springer_text_download
            springer_text_download(key, doi, output=str(path))
        return path

    def openalex_download(urls):
        path = directory / (doi.replace("/", "_") + ".pdf")
        for index, url in enumerate(urls):
            try:
                fetch_pdf(url, path)
                return path
            except Exception:
                if index == len(urls) - 1:
                    raise

    actual, path = acquire_manuscript(
        doi, api_keys, provider=provider, publisher_download=publisher_download,
        openalex_download=openalex_download, oa_urls=oa_url)
    try:
        from libs import paper_registry
        paper_registry.record_download(doi, actual, path)
    except Exception as exc:  # bookkeeping must not fail the download
        print(f"Warning: could not update the paper registry for {doi}: {exc}")
    return {"doi": doi, "provider": actual, "format": path.suffix.lstrip("."),
            "output_path": str(path)}


def main(argv=None):
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doi", required=True)
    parser.add_argument("--provider", choices=["elsevier", "wiley", "springer", "openalex"])
    parser.add_argument("--oa-url", action="append", help="Optional OA PDF candidate; repeat for multiple copies")
    parser.add_argument("--output-dir", default="downloads")
    args = parser.parse_args(argv)
    result = download_manuscript(
        args.doi, {"elsevier": os.getenv("ELSEVIER_API_KEY"),
                   "wiley": os.getenv("TDM_API_KEY"), "springer": os.getenv("SPRINGER_API_KEY")},
        provider=args.provider, oa_url=args.oa_url, output_dir=args.output_dir)
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
