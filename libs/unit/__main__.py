"""Convert every electrolyte in extracted_data.json files to mole fractions.

    python -m libs.unit                       # every *_LMB_image/**/extracted_data.json
    python -m libs.unit paper/extracted_data.json --out report.json
    python -m libs.unit --offline --density-model solvent_volume

Identical electrolytes are converted once. The summary lists how many
resolved, why the rest did not, and which solvents lack a density or a
molecular weight: add those to data/solvent_salt_list.csv or fix the SMILES
upstream. Nothing in the input files is modified.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import re
import sys

from libs.unit.annotate import iter_electrolytes
from libs.unit.density import DensityLookup
from libs.unit.molar import (
    CATEGORIES, DEFAULT_DENSITY_MODEL, DENSITY_MODELS, convert_electrolyte, convert_experimental,
)


def _has_amounts(schema, electrolyte) -> bool:
    if schema == "categories":
        return any(electrolyte.get(c) for c in CATEGORIES)
    return bool(electrolyte.get("Li_salt") or electrolyte.get("solvent"))


_NAMED_ISSUE = re.compile(r"^density of (.+?) unknown")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*",
                        help="extracted_data.json files (default: every one under *_LMB_image/)")
    parser.add_argument("--out", help="write the per-electrolyte report here (JSON)")
    parser.add_argument("--offline", action="store_true",
                        help="no PubChem requests; only the table and cache supply densities")
    parser.add_argument("--density-model", choices=DENSITY_MODELS, default=DEFAULT_DENSITY_MODEL)
    parser.add_argument("--assume-equal-solvent-volumes", action="store_true")
    parser.add_argument("--top", type=int, default=15, help="rows per summary list")
    args = parser.parse_args(argv)

    paths = args.files or sorted(glob.glob("*_LMB_image/**/extracted_data.json", recursive=True))
    densities = DensityLookup(online=not args.offline)
    options = {"densities": densities, "density_model": args.density_model,
               "assume_equal_solvent_volumes": args.assume_equal_solvent_volumes}

    distinct: dict[str, dict] = {}
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"skip {path}: {exc}", file=sys.stderr)
            continue
        for schema, holder in iter_electrolytes(data):
            electrolyte = holder["electrolyte"] if schema == "categories" else holder
            if not _has_amounts(schema, electrolyte):
                continue
            key = json.dumps([schema, electrolyte], sort_keys=True, ensure_ascii=False, default=str)
            entry = distinct.setdefault(key, {"schema": schema, "electrolyte": electrolyte,
                                              "occurrences": 0, "files": []})
            entry["occurrences"] += 1
            if path not in entry["files"]:
                entry["files"].append(path)

    status = collections.Counter()
    issues, no_density, no_mw = collections.Counter(), collections.Counter(), collections.Counter()
    assumptions, warnings = collections.Counter(), collections.Counter()
    for entry in distinct.values():
        convert = convert_experimental if entry["schema"] == "experimental" else convert_electrolyte
        result = convert(entry["electrolyte"], **options)
        entry["result"] = result.to_dict()
        status[result.status] += 1
        for c in result.components:
            if not c.issue:
                continue
            named = _NAMED_ISSUE.match(c.issue)
            if named:
                no_density[named.group(1)] += 1
                issues["density unknown"] += 1
            elif c.issue.startswith("no molecular weight"):
                no_mw[c.name] += 1
                issues[c.issue] += 1
            else:
                issues[re.sub(r"'[^']*'", "'…'", c.issue)] += 1
        for a in result.assumptions:
            assumptions[re.sub(r"^[^:]+: ", "", re.sub(r"[\d.]+ g/mL \(.*\)", "… g/mL (…)", a))] += 1
        for w in result.warnings:
            warnings[w.split(":")[0].split("(")[0].strip()] += 1

    print(f"{len(distinct)} distinct electrolytes from {len(paths)} files "
          f"(density model: {args.density_model})")
    for name, counter in (("status", status), ("unresolved components", issues),
                          ("density missing", no_density), ("molecular weight missing", no_mw),
                          ("assumptions", assumptions), ("warnings", warnings)):
        if counter:
            print(f"\n{name}:")
            for label, count in counter.most_common(args.top):
                print(f"  {count:5d}  {label}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(list(distinct.values()), fh, indent=1, ensure_ascii=False, default=str)
        print(f"\nreport: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
