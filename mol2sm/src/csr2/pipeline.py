"""Image/PDF -> regions -> local recognizer -> validation -> review artifacts."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import logging
import math
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from PIL import ImageDraw, ImageOps
from rdkit import Chem
from rdkit.Chem import Draw

from .backends import DecimerRecognizer, Recognizer
from .chemistry import validate
from .imaging import black_ink_only, candidate_boxes, load_image, pixel_box

log = logging.getLogger(__name__)


def extract(
    source,
    output,
    *,
    page=1,
    dpi=450,
    regions=None,
    region=None,
    mode="single",
    backend="decimer",
    recognizer: Recognizer | None = None,
    join=12,
    min_area=150,
    detector=None,
    detector_model=None,
    detector_threshold=.5,
    tile_size=768,
    tiled=True,
    crop_margin=0,
):
    """Extract one page/image. `regions` is a manifest dict, with normalized boxes.

    `region` selects a normalized subfigure; manifest boxes always refer to the
    full source image/page. The output directory must be absent or empty.
    Recognition failures are recorded per crop; model initialization errors raise.
    All predictions require human review, including RDKit-valid predictions.
    """
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.is_file():
        raise ValueError(f"input file does not exist: {source}")
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"output directory is not empty: {output}; choose a new directory")
    if mode not in {"single", "auto", "heuristic"} or backend not in {"decimer", "none"}:
        raise ValueError("unsupported mode or backend")
    if not isinstance(crop_margin, int) or isinstance(crop_margin, bool) or crop_margin < 0:
        raise ValueError("crop margin must be a nonnegative integer")
    if regions is not None and (region is not None or mode != "single"):
        raise ValueError("regions cannot be combined with region or auto mode")
    if regions is not None:
        if not isinstance(regions, dict):
            raise ValueError("manifest must be a JSON object")
        if regions.get("schema_version") != 1:
            raise ValueError("manifest schema_version must be 1")
        page = regions.get("page", page)
        if not isinstance(regions.get("regions"), list) or not regions["regions"]:
            raise ValueError("manifest must contain a nonempty regions list")
    image = load_image(source, page=page, dpi=dpi)
    entries = []
    masks = []
    remove_color = []
    detections = []
    detector_metadata = None
    if regions is not None:
        for item in regions["regions"]:
            if not isinstance(item, dict) or "box" not in item:
                raise ValueError("each manifest region must be an object containing a box")
            if not isinstance(item.get("remove_colored_ink", False), bool):
                raise TypeError("remove_colored_ink must be a boolean")
            remove_color.append(item.get("remove_colored_ink", False))
            entries.append(
                (
                    str(item.get("label", "")),
                    pixel_box(item["box"], image.size, regions.get("units", "normalized")),
                )
            )
            polygons = []
            for polygon in item.get("exclude_polygons", []):
                if len(polygon) < 3:
                    raise ValueError("exclude polygons require at least three points")
                points = []
                for point in polygon:
                    if len(point) != 2 or not all(math.isfinite(float(v)) for v in point):
                        raise ValueError("exclude polygon points must be finite x,y pairs")
                    x, y = map(float, point)
                    if regions.get("units", "normalized") == "normalized":
                        x, y = x * image.width, y * image.height
                    if not (0 <= x <= image.width and 0 <= y <= image.height):
                        raise ValueError("exclude polygon points must be inside the image")
                    points.append((x, y))
                polygons.append(points)
            masks.append(polygons)
        method = "manual_manifest"
    else:
        roi = pixel_box(region, image.size) if region else (0, 0, *image.size)
        if mode == "single":
            entries = [("", roi)]
            method = "single_region"
        elif mode == "heuristic":
            for x0, y0, x1, y1 in candidate_boxes(image.crop(roi), join, min_area):
                entries.append(("", (x0 + roi[0], y0 + roi[1], x1 + roi[0], y1 + roi[1])))
            method = "heuristic_ink_grouping"
        else:
            from .detection import MolDetDetector

            if detector is None:
                detector = MolDetDetector(detector_model, threshold=detector_threshold,
                                          tile_size=tile_size, tiled=tiled)
            log.info("Detecting molecular structures with %s", detector.name)
            detections = detector.detect(image.crop(roi))
            detector_metadata = dict(detector.metadata, crop_margin=crop_margin)
            for detection in detections:
                b = [v + roi[i % 2] for i, v in enumerate(detection["box"])]
                detection["box"] = b
                if "tile" in detection:
                    detection["tile"] = [v + roi[i % 2] for i, v in enumerate(detection["tile"])]
                box = (max(roi[0], math.floor(b[0]) - crop_margin),
                       max(roi[1], math.floor(b[1]) - crop_margin),
                       min(roi[2], math.ceil(b[2]) + crop_margin),
                       min(roi[3], math.ceil(b[3]) + crop_margin))
                entries.append(("", box))
            method = detector.name
        masks = [[] for _ in entries]
        remove_color = [False for _ in entries]
    # Validate inputs before loading potentially large models.
    if entries and recognizer is None and backend != "none":
        log.info("Loading DECIMER; first use downloads upstream model weights")
        recognizer = DecimerRecognizer()
    output.mkdir(parents=True, exist_ok=True)
    (output / "crops").mkdir()
    (output / "predictions").mkdir()
    annotated = image.copy()
    pen = ImageDraw.Draw(annotated)
    results = []
    molecules = []
    for i, (label, box) in enumerate(entries, 1):
        ident = f"molecule-{i:03d}"
        crop_path = Path("crops") / f"{ident}.png"
        crop = image.crop(box)
        if masks[i - 1] or remove_color[i - 1]:
            original_path = Path("crops") / f"{ident}-original.png"
            crop.save(output / original_path)
            if remove_color[i - 1]:
                crop = black_ink_only(crop)
            mask_pen = ImageDraw.Draw(crop)
            for polygon in masks[i - 1]:
                mask_pen.polygon([(x - box[0], y - box[1]) for x, y in polygon], fill="white")
        ImageOps.expand(crop, border=16, fill="white").save(output / crop_path)
        record = {
            "id": ident,
            "label": label,
            "label_source": "manifest" if label else None,
            "page": page,
            "box_pixels": list(box),
            "crop": crop_path.as_posix(),
            "raw_smiles": None,
            "canonical_smiles": None,
            "confidence": None,
            "valid": None,
            "status": "not_run",
            "needs_review": True,
            "warnings": [],
        }
        if detections:
            record["detection"] = detections[i - 1]
            record["detector_confidence"] = detections[i - 1]["score"]
            if detections[i - 1].get("touches_source_edge"):
                record["warnings"].append("detection_touches_source_or_roi_edge")
        if masks[i - 1] or remove_color[i - 1]:
            record.update(
                original_crop=original_path.as_posix(),
                excluded_polygons_pixels=masks[i - 1],
                remove_colored_ink=remove_color[i - 1],
            )
        if recognizer is not None:
            log.info("Recognizing %s (%s/%s)", label or ident, i, len(entries))
            try:
                prediction = recognizer.predict(output / crop_path)
                mol, chemistry = validate(prediction.smiles)
                score = prediction.confidence
                score = float(score) if score is not None and math.isfinite(score) else None
                chemistry["warnings"] = record["warnings"] + chemistry["warnings"]
                record.update(chemistry)
                record.update(
                    raw_smiles=prediction.smiles,
                    confidence=score,
                    token_confidences=prediction.token_confidences,
                    status="predicted" if mol is not None else "invalid",
                )
                if score is not None and score < 0.8:
                    record["warnings"].append("low_token_confidence")
                if len(prediction.token_confidences) >= 300:
                    record["warnings"].append("possible_decoder_length_limit")
                if mol is not None:
                    drawing = Path("predictions") / f"{ident}.png"
                    Draw.MolToImage(mol, size=(480, 240)).save(output / drawing)
                    record["drawing"] = drawing.as_posix()
                    mol.SetProp("_Name", label or ident)
                    mol.SetProp("source_id", ident)
                    mol.SetProp("source_page", str(page))
                    mol.SetProp("raw_smiles", prediction.smiles)
                    mol.SetProp("needs_review", "true")
                    molecules.append(mol)
            except Exception as exc:
                log.exception("Recognition failed for %s", ident)
                record.update(status="error", error=f"{type(exc).__name__}: {exc}")
        pen.rectangle(box, outline="#db3040", width=max(2, image.width // 700))
        pen.text((box[0], max(0, box[1] - 15)), f"{i}: {label}", fill="#b00020")
        results.append(record)
    annotated.thumbnail((1800, 2400))
    annotated.save(output / "regions.png")
    packages = {}
    for name in ("chemschematicresolver-modern", "decimer", "tensorflow", "rdkit", "pypdfium2", "onnxruntime"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            pass
    with source.open("rb") as source_handle:
        digest = hashlib.file_digest(source_handle, "sha256").hexdigest()
    report = {
        "schema_version": 1,
        "source": str(source),
        "source_sha256": digest,
        "page": page,
        "dpi": dpi if source.suffix.lower() == ".pdf" else None,
        "image_size": list(image.size),
        "region_method": method,
        "detector": detector_metadata,
        "backend": recognizer.name if recognizer is not None else "none",
        "versions": packages,
        "confidence_definition": "minimum token score; uncalibrated",
        "notice": "RDKit validity does not establish image-to-structure correctness. Review all predictions.",
        "results": results,
    }
    (output / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    fields = [
        "id",
        "label",
        "page",
        "raw_smiles",
        "canonical_smiles",
        "valid",
        "confidence",
        "detector_confidence",
        "status",
        "needs_review",
        "crop",
    ]
    with (output / "results.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    with Chem.SDWriter(str(output / "structures.sdf")) as writer:
        for mol in molecules:
            writer.write(mol)
    _write_review(output, report)
    return report


def _write_review(output, report):
    cards = []
    for r in report["results"]:
        esc = lambda value: html.escape(str(value), quote=True)
        drawing = (
            f'<img src="{r["drawing"]}" alt="Predicted structure">' if r.get("drawing") else ""
        )
        original = (
            (
                f'<p>Annotation cleanup selected in manifest. <a href="{r["original_crop"]}">'
                "Inspect unmodified crop</a>.</p>"
            )
            if r.get("original_crop")
            else ""
        )
        cards.append(f'''<article><h2>{esc(r["label"] or r["id"])}</h2>
<div class="images"><div><small>Source crop</small><img src="{r["crop"]}" alt="Source crop"></div>
<div><small>Predicted structure</small>{drawing}</div></div>
<p><strong>{esc(r["status"])}</strong> · RDKit valid: {esc(r["valid"])} · Recognition score: {esc(r["confidence"])}
· Detector score: {esc(r.get("detector_confidence", "not used"))}</p>
<code>{esc(r["canonical_smiles"] or r["raw_smiles"] or "")}</code>
<p>{esc(", ".join(r["warnings"]))} {esc(r.get("error", ""))}</p>{original}</article>''')
    (output / "review.html").write_text(
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Molecular structure review</title>
<style>body{font:16px system-ui;max-width:1100px;margin:40px auto;padding:0 24px;background:#f4f6f8;color:#182a36}
article{background:white;padding:24px;margin:18px 0;border-radius:12px;border:1px solid #d9e1e7}
.images{display:flex;gap:24px;flex-wrap:wrap}.images>div{flex:1;min-width:220px}
img{display:block;max-width:100%;max-height:240px;object-fit:contain}code{overflow-wrap:anywhere}
small{color:#536575}h2{font-size:20px}</style><h1>Molecular structure review</h1>
<p>Compare every source crop with its predicted structure. Valid SMILES can still describe the wrong molecule.
Scores are uncalibrated minimum token scores. Labels in a crop manifest are supplied manually.</p>
<p><a href="results.csv">CSV</a> · <a href="results.json">Full provenance</a> ·
<a href="structures.sdf">SDF</a> · <a href="regions.png">Region overview</a></p>
"""
        + "\n".join(cards)
        + "</html>\n"
    )
