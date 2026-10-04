"""Download/backfill attachments without importing extraction or its database."""

import argparse
import csv
import json
from pathlib import Path

from .models import Policy, normalize_doi
from .service import collect


def add_arguments(parser, default="extract"):
    parser.add_argument("--supplementary", choices=("off", "discover", "download", "extract"), default=default,
                        help="Download and mine SI PDFs under the parent DOI (default: extract); download stores files only.")
    parser.add_argument("--supplementary-root", default="data/supplementary")
    parser.add_argument("--supplementary-policy", metavar="JSON_FILE",
                        help="JSON object of Policy fields: roles, formats, byte limits, etc.")


def options_from(args):
    policy = json.loads(Path(args.supplementary_policy).read_text()) if args.supplementary_policy else {}
    Policy(**policy)  # Fail on invalid configuration before any downloads.
    return {"root": args.supplementary_root, "policy": policy}


def main(argv=None):
    # Match the main pipeline's credential setup. The key is only sent by the
    # transport to the official Elsevier HTTPS API; never saved to manifests.
    from dotenv import load_dotenv
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dois", "--doi", nargs="+", default=[])
    parser.add_argument("--csv", type=Path, help="Search CSV containing doi and optional article_locations JSON.")
    parser.add_argument("--mode", choices=("discover", "download"), default="download")
    parser.add_argument("--root", default="data/supplementary")
    parser.add_argument("--cached-xml-dir", default="elsevier_LMB_xml",
                        help="Existing Elsevier XML directory to inspect before calling its API.")
    parser.add_argument("--policy", type=Path, help="JSON object of Policy settings")
    parser.add_argument("--refresh-discovery", action="store_true")
    parser.add_argument("--retry-failed", action="store_true",
                        help="Explicitly retry failed/blocked/invalid assets as well as new ones.")
    parser.add_argument("--refresh-downloads", action="store_true",
                        help="Re-fetch validated assets, retaining older revisions if bytes change.")
    args = parser.parse_args(argv)
    if not args.dois and not args.csv:
        parser.error("Provide --dois or --csv")
    policy = Policy(**(json.loads(args.policy.read_text()) if args.policy else {}))
    papers = []
    if args.csv:
        with args.csv.open(newline="", encoding="utf-8-sig") as handle:
            papers.extend(csv.DictReader(handle))
    papers.extend({"doi": doi} for doi in args.dois)
    seen, failed = set(), False
    for paper in papers:
        try:
            doi = normalize_doi(paper.get("doi", ""))
            if doi in seen:
                continue
            seen.add(doi)
            result = collect(paper, mode=args.mode, root=args.root, policy=policy,
                             refresh_discovery=args.refresh_discovery, retry_failed=args.retry_failed,
                             refresh_downloads=args.refresh_downloads, cached_xml_dir=args.cached_xml_dir)
            failed = failed or result["discovery_status"] not in {"complete", "none_found"} or result.get("refresh_failed", 0) or any(
                result["counts"].get(s, 0) for s in ("failed", "blocked", "not_found", "too_large", "invalid_content"))
        except Exception as exc:
            result = {"doi": paper.get("doi"), "error": type(exc).__name__}
            failed = True
        print(json.dumps(result))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
