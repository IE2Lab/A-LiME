"""Import cited local models or scan downloaded SI without running extraction."""

import argparse
import json
from pathlib import Path

from libs.supplementary.models import normalize_doi
from . import FORMATS
from .registry import DATA, KINDS, Registry


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--doi", type=normalize_doi, help="Source publication DOI for local files")
    parser.add_argument("--kind", choices=KINDS, default="supplementary")
    parser.add_argument("--accession", help="Database and record ID, e.g. 'COD 9011577'")
    parser.add_argument("--license")
    parser.add_argument("--sample")
    parser.add_argument("--state")
    parser.add_argument("--scan", type=Path, help="Supplementary root containing per-paper manifests")
    parser.add_argument("--root", type=Path, default=DATA / "structures")
    args = parser.parse_args(argv)
    if not args.files and not args.scan:
        parser.error("Pass structure files or --scan DIRECTORY")
    if args.files and not (args.doi or (args.accession or "").strip()):
        parser.error("Give the source --doi or database --accession for local files")
    if args.scan and not args.scan.is_dir():
        parser.error("Missing supplementary directory")
    registry = Registry(args.root)
    ids, errors = set(), []

    def record(label, fn, *params):
        try:
            for result in fn(*params):
                if result.get("error"):
                    errors.append({"source": label, **result})
                else:
                    ids.add(result["structure_id"])
        except Exception as exc:
            errors.append({"source": label, "error": str(exc)})

    for path in args.files:
        source = {k: getattr(args, k) for k in ("doi", "kind", "accession", "license", "sample", "state")
                  if getattr(args, k)}
        record(str(path), registry.file, path, {**source, "filename": path.name})
    if args.scan:
        for path in sorted(args.scan.glob("*/manifest.json")):
            try:
                manifest = json.loads(path.read_text())
                doi = normalize_doi(manifest["doi"])
                for asset in manifest["assets"]:
                    if (asset.get("eligible") and asset.get("status") == "downloaded"
                            and not asset.get("bundle") and asset.get("format") in (*FORMATS, "zip")):
                        record(f"{doi}/{asset['id']}", registry.asset, path.parent, doi, asset)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append({"source": str(path), "error": str(exc)})
    print(json.dumps({"structure_ids": sorted(ids), "count": len(ids), "errors": errors}, indent=2))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
