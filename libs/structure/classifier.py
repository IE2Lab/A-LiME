"""Does a figure contain 2D chemical structure drawings?

A cheap pre-screen deciding which figures are worth sending to the mol2sm
worker. It is deliberately permissive: the worker's MolDetv2 detector makes
the final call (a figure with no detections costs one ONNX pass), so the job
here is only to skip the obvious plots/photos without missing structures.

Two signals, either one is enough:

- the caption says so ("chemical structures of", "molecular structure", ...);
- CLIP zero-shot, the same ``openai/clip-vit-base-patch32`` model that
  ``libs.figure.figure_classifier`` loads for the plot filter. Structures are
  often one small panel of a multi-panel figure, where the whole-image score is
  dominated by plots, so each quadrant is scored as well and the maximum kept.

On 19 caption-confirmed structure figures and 60 digitized plot figures from
the corpus (2026-09-28), a 0.5 cut on that maximum kept 18/19 structure
figures and 18/60 plot figures. The one miss was a crystal-structure
rendering, which DECIMER cannot read anyway; several plot figures that passed
really do carry a small structure panel.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

STRUCTURE_LABEL = "a 2D chemical structure drawing of molecules with bonds and atom labels"
CANDIDATE_LABELS = [
    STRUCTURE_LABEL,
    "a scientific graph or chart with axes and data",
    "a microscopy image or photograph",
    "a schematic illustration of a battery or device",
    "a 3D ball-and-stick molecular model",
]
DEFAULT_THRESHOLD = 0.5

_CAPTION_RE = re.compile(
    r"\b(chemical|molecular|lewis|skeletal)\s+structures?\b"
    r"|\bstructur(al|e)\s+formulae?\b|\bstructural\s+formulas\b"
    r"|\bstructures?\s+of\s+(the\s+)?(solvent|salt|additive|diluent|molecule|anion|cation|"
    r"ionic liquid|compound|electrolyte component)s?\b",
    re.IGNORECASE,
)


def caption_mentions_structures(caption: str | None) -> bool:
    return bool(caption) and bool(_CAPTION_RE.search(caption))


def _clip_scores(images: list[Image.Image]) -> list[float]:
    from libs.figure import figure_classifier

    figure_classifier._load_classifier()
    scores = []
    for image in images:
        results = figure_classifier._classifier(image, candidate_labels=CANDIDATE_LABELS)
        scores.append(next(r["score"] for r in results if r["label"] == STRUCTURE_LABEL))
    return scores


def structure_score(image: Image.Image) -> float:
    """Max CLIP probability of a structure drawing over the image and its quadrants."""
    w, h = image.size
    views = [image]
    if min(w, h) >= 200:
        views += [image.crop(box) for box in
                  ((0, 0, w // 2, h // 2), (w // 2, 0, w, h // 2),
                   (0, h // 2, w // 2, h), (w // 2, h // 2, w, h))]
    return max(_clip_scores(views))


def may_contain_structures(image_path, caption: str | None = None, *,
                           threshold: float = DEFAULT_THRESHOLD,
                           use_clip: bool = True) -> tuple[bool, str]:
    """``(decision, reason)`` for one figure image."""
    if caption_mentions_structures(caption):
        return True, "caption mentions chemical structures"
    if not use_clip:
        return True, "no CLIP pre-screen; the detector decides"
    try:
        image = Image.open(Path(image_path)).convert("RGB")
    except Exception as e:
        logger.warning("Could not open %s: %s", image_path, e)
        return False, f"unreadable image: {e}"
    try:
        score = structure_score(image)
    except Exception as e:
        # A broken classifier must not hide structures; let the detector decide.
        logger.warning("CLIP structure pre-screen failed for %s: %s", image_path, e)
        return True, f"CLIP unavailable ({e}); the detector decides"
    if score >= threshold:
        return True, f"CLIP structure score {score:.2f}"
    return False, f"CLIP structure score {score:.2f} < {threshold}"
