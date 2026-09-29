"""Evaluate a saved auto run against independent boxes and provisional SMILES.

One-to-one greedy IoU matching (>= 0.5); references never enter inference.
"""

import argparse
import json
from pathlib import Path

from csr2.chemistry import validate


def iou(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union if union else 0


def evaluate(report, reference):
    if report["source_sha256"] != reference["source_sha256"]:
        raise ValueError("reference belongs to a different source image")
    predictions, regions = report["results"], reference["regions"]
    pairs = sorted([(iou(p.get("detection", {}).get("box", p["box_pixels"]), r["box"]), i, j)
                    for i, p in enumerate(predictions) for j, r in enumerate(regions)], reverse=True)
    matched, used = {}, set()
    for overlap, i, j in pairs:
        if overlap >= .5 and j not in matched and i not in used:
            matched[j] = (i, overlap)
            used.add(i)
    rows = []
    for j, region in enumerate(regions):
        i, overlap = matched.get(j, (None, 0))
        p = predictions[i] if i is not None else {}
        expected = validate(region["smiles"])[1]["canonical_smiles"] if region.get("smiles") else None
        rows.append({"reference_id": region["id"], "prediction_id": p.get("id"),
                     "iou": overlap, "expected": expected, "observed": p.get("canonical_smiles"),
                     "exact_match": p.get("canonical_smiles") == expected if expected else None,
                     "unscorable_reason": region.get("unscorable_reason")})
    return {"reference_note": reference["note"], "predictions": len(predictions),
            "rdkit_valid": sum(p["valid"] is True for p in predictions),
            "matched_regions": len(matched), "reference_regions": len(regions),
            "unmatched_predictions": [p["id"] for i, p in enumerate(predictions) if i not in used],
            "scorable_references": sum(r["expected"] is not None for r in rows),
            "exact_matches": sum(r["exact_match"] is True for r in rows), "comparisons": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(json.loads(args.results.read_text()),
                              json.loads(args.reference.read_text())), indent=2))
