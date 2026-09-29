"""Compare a saved run with separately transcribed reference structures."""

import argparse
import json
from pathlib import Path

from csr2.chemistry import validate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    report = json.loads(args.results.read_text())
    reference = json.loads(args.reference.read_text())
    rows = []
    for label, smiles in reference["smiles_by_label"].items():
        matches = [r for r in report["results"] if r["label"] == label]
        if len(matches) > 1:
            raise ValueError(f"duplicate label {label}")
        _, expected = validate(smiles)
        if not expected["valid"]:
            raise ValueError(f"invalid reference for {label}")
        observed = matches[0].get("canonical_smiles") if matches else None
        rows.append(
            {
                "label": label,
                "expected": expected["canonical_smiles"],
                "observed": observed,
                "exact_match": observed == expected["canonical_smiles"],
            }
        )
    print(
        json.dumps(
            {
                "reference_note": reference["description"],
                "matches": sum(r["exact_match"] for r in rows),
                "total": len(rows),
                "comparisons": rows,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
