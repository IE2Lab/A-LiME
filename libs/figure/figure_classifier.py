"""
VLM-based figure relevance classifier.

Uses OpenAI's CLIP (``openai/clip-vit-base-patch32``) via HuggingFace
``transformers`` for zero-shot image classification to determine whether
an extracted image is a relevant scientific plot/graph before sending it
downstream to MatGD for digitization.

CLIP is ideal here because:
- Zero-shot classification is its native task (no fine-tuning needed).
- Small footprint (~600 MB, runs on CPU in <1 s per image).
- Excellent compatibility with all ``transformers`` versions.

The model is lazy-loaded on first call and cached for subsequent images
within the same process.

Usage
-----
>>> from libs.figure.figure_classifier import is_relevant_plot
>>> is_relevant_plot("/path/to/graph.png")    # True  (cycling graph)
>>> is_relevant_plot("/path/to/badge.png")    # False (VIP badge)
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Global model cache (loaded lazily)
# ---------------------------------------------------------------------------
_classifier = None

# Label sets for zero-shot classification
_GRAPH_LABEL = "a scientific graph or chart with axes and data"
_NON_GRAPH_LABEL = "an icon, logo, badge, photo, or non-graph image"
_CANDIDATE_LABELS = [_GRAPH_LABEL, _NON_GRAPH_LABEL]


def _load_classifier():
    """Load the CLIP zero-shot image classifier (first call only)."""
    global _classifier

    if _classifier is not None:
        return

    from transformers import pipeline

    model_id = "openai/clip-vit-base-patch32"
    logger.info(
        "Loading VLM classifier model: %s (this may take a moment on first run) ...",
        model_id,
    )

    _classifier = pipeline(
        "zero-shot-image-classification",
        model=model_id,
    )

    logger.info("VLM classifier loaded successfully.")


def _vlm_classify(image: Image.Image) -> dict:
    """Run CLIP zero-shot classification on a PIL Image.

    Returns
    -------
    dict
        ``{"is_graph": bool, "score": float}`` where ``score`` is the
        confidence of the winning label.
    """
    _load_classifier()

    results = _classifier(image, candidate_labels=_CANDIDATE_LABELS)

    # results is a list of {"label": str, "score": float} sorted desc
    top_label = results[0]["label"]
    top_score = results[0]["score"]

    return {
        "is_graph": top_label == _GRAPH_LABEL,
        "score": top_score,
    }


def _heuristic_is_plot(image: Image.Image) -> bool | None:
    """Quick OpenCV heuristic: detect axis-like structures (lines + text).

    Returns ``True`` if the image likely contains a plot, ``False`` if it
    clearly does not, or ``None`` if uncertain.
    """
    try:
        import numpy as np
        import cv2
    except ImportError:
        return None  # OpenCV not available; skip heuristic

    img_array = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)

    # Edge detection
    edges = cv2.Canny(gray, 50, 150)

    # Detect straight lines via Hough transform
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 180, threshold=80, minLineLength=50, maxLineGap=10
    )

    if lines is None:
        return False  # No significant lines → not a scientific plot

    n_lines = len(lines)

    # Count near-horizontal and near-vertical lines (axes)
    horizontal = 0
    vertical = 0
    for line in lines:
        x1, y1, x2, y2 = line[0]
        angle = np.degrees(np.arctan2(abs(y2 - y1), abs(x2 - x1)))
        if angle < 10:
            horizontal += 1
        elif angle > 80:
            vertical += 1

    # A scientific plot typically has at least one horizontal and one
    # vertical line (axes), plus many more lines (grid, data).
    if horizontal >= 1 and vertical >= 1 and n_lines >= 5:
        return True

    if n_lines < 3:
        return False

    return None  # Uncertain


def is_relevant_plot(
    image_path: str | Path,
    *,
    use_vlm: bool = True,
    confidence_mode: str = "permissive",
    vlm_threshold: float = 0.6,
) -> bool:
    """Classify whether an image is a relevant scientific plot.

    Uses CLIP zero-shot image classification with an OpenCV heuristic
    fallback.

    Parameters
    ----------
    image_path : str or Path
        Path to the image file.
    use_vlm : bool
        If ``True``, use the CLIP model for classification.  If ``False``,
        fall back to the OpenCV heuristic only.
    confidence_mode : str
        ``"permissive"`` – only reject if clearly not a plot (default).
        ``"strict"`` – reject unless clearly *is* a plot.
    vlm_threshold : float
        Minimum confidence score for VLM classification (default 0.6).
        When the VLM's top label confidence is below this threshold, the
        heuristic and confidence_mode are used to break the tie.

    Returns
    -------
    bool
        ``True`` if the image appears to be a scientific plot worth
        digitizing; ``False`` otherwise.
    """
    image_path = Path(image_path)
    if not image_path.exists():
        logger.warning("Image not found: %s", image_path)
        return False

    try:
        img = Image.open(image_path).convert("RGB")
    except Exception as e:
        logger.warning("Could not open image %s: %s", image_path, e)
        return False

    # ---------- OpenCV heuristic (fast, always runs first) ----------
    heuristic_result = _heuristic_is_plot(img)
    if heuristic_result is False:
        logger.info("Heuristic: %s is NOT a plot → skipping.", image_path.name)
        return False

    if not use_vlm:
        # Without VLM, trust the heuristic (True or None → accept)
        return True

    # ---------- CLIP zero-shot classification ----------
    try:
        vlm_result = _vlm_classify(img)
        is_graph = vlm_result["is_graph"]
        score = vlm_result["score"]

        logger.info(
            "VLM: %s → %s (confidence %.3f)",
            image_path.name,
            "GRAPH" if is_graph else "NON-GRAPH",
            score,
        )

        # High-confidence classification
        if score >= vlm_threshold:
            return is_graph

        # Low-confidence VLM → use heuristic + confidence mode
        if heuristic_result is True:
            logger.info(
                "VLM: low confidence (%.3f), but heuristic says PLOT → accepting %s.",
                score,
                image_path.name,
            )
            return True

        if confidence_mode == "permissive":
            logger.info(
                "VLM: low confidence (%.3f), permissive mode → accepting %s.",
                score,
                image_path.name,
            )
            return True
        else:
            logger.info(
                "VLM: low confidence (%.3f), strict mode → rejecting %s.",
                score,
                image_path.name,
            )
            return False

    except Exception as e:
        logger.warning(
            "VLM classification failed for %s: %s — falling back to heuristic.",
            image_path.name,
            e,
        )
        # Fall back to heuristic
        return heuristic_result is not False
