"""MolDetv2 ONNX detection, with overlapping tiles and global duplicate removal.

Weights are downloaded separately and have their own noncommercial license.
No reference boxes or SMILES are used by this module.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import tempfile
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np

MODEL_NAME = "moldet_v2_yolo11n_640_general.onnx"
MODEL_URL = f"https://huggingface.co/UniParser/MolDetv2/resolve/main/{MODEL_NAME}"
MODEL_SHA256 = "17a4b980fdaa8106838a268217efd7320d2b8db35dd7a043c5d4a51d656b5f19"
MODEL_CARD = "https://huggingface.co/UniParser/MolDetv2"
log = logging.getLogger(__name__)


def model_path(path=None):
    """Resolve/download the tested weights; never accept an unchecked download."""
    explicit = path is not None
    cache = Path(os.environ.get("CSR2_MODEL_CACHE", Path.home() / ".cache" / "csr2"))
    path = Path(path).expanduser() if explicit else cache / MODEL_NAME
    if not path.is_file():
        if explicit:
            raise ValueError(f"detector model does not exist: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("Downloading MolDetv2 weights (CC-BY-NC-SA-4.0): %s", MODEL_CARD)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                with urlopen(MODEL_URL, timeout=60) as response:
                    while chunk := response.read(1024 * 1024):
                        handle.write(chunk)
            _verify_model(temporary)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    _verify_model(path)
    return path.resolve()


def _verify_model(path):
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if digest != MODEL_SHA256:
        raise ValueError(f"MolDetv2 SHA-256 mismatch: {path}; expected {MODEL_SHA256}")


def tile_boxes(size, side=768):
    """Cover both axes, with at least 25% overlap when an axis needs tiling."""
    if not isinstance(side, int) or isinstance(side, bool) or side < 64:
        raise ValueError("tile size must be an integer >= 64")
    axes = [
        np.linspace(0, d - side, math.ceil((d - side) / (side * .75)) + 1, dtype=int)
        if d > side else [0]
        for d in size
    ]
    return [
        (int(x), int(y), min(int(x) + side, size[0]), min(int(y) + side, size[1]))
        for y in axes[1] for x in axes[0]
    ]


def letterbox(image):
    w, h = image.size
    ratio = min(640 / w, 640 / h)
    nw, nh = max(1, round(w * ratio)), max(1, round(h * ratio))
    left, top = round((640 - nw) / 2 - .1), round((640 - nh) / 2 - .1)
    resized = cv2.resize(np.asarray(image.convert("RGB")), (nw, nh))
    padded = np.full((640, 640, 3), 114, dtype=np.uint8)
    padded[top:top + nh, left:left + nw] = resized
    tensor = np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32) / 255
    return tensor, ratio, left, top


def decode(output, size, transform, offset=(0, 0), threshold=.5):
    ratio, left, top = transform
    records = []
    for cx, cy, bw, bh, score in output[0].T:
        if not np.isfinite([cx, cy, bw, bh, score]).all() or score < threshold:
            continue
        box = [(cx - bw / 2 - left) / ratio, (cy - bh / 2 - top) / ratio,
               (cx + bw / 2 - left) / ratio, (cy + bh / 2 - top) / ratio]
        box = [float(np.clip(v, 0, size[i % 2])) for i, v in enumerate(box)]
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        records.append({"box": [v + offset[i % 2] for i, v in enumerate(box)],
                        "score": float(score)})
    return records


def suppress_duplicates(records, threshold=.5, iou=.45):
    if not records:
        return []
    boxes = [[r["box"][0], r["box"][1], r["box"][2] - r["box"][0],
              r["box"][3] - r["box"][1]] for r in records]
    keep = cv2.dnn.NMSBoxes(boxes, [r["score"] for r in records], threshold, iou)
    return sorted([records[int(i)] for i in np.asarray(keep).reshape(-1)],
                  key=lambda r: (r["box"][1], r["box"][0]))


class MolDetDetector:
    name = "moldetv2"

    def __init__(self, model=None, *, threshold=.5, tile_size=768, tiled=True):
        if not math.isfinite(threshold) or not 0 < threshold < 1:
            raise ValueError("detector threshold must be between 0 and 1")
        tile_boxes((1, 1), tile_size)  # Validate before loading/downloading weights.
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError(
                "MolDetv2 requires ONNX Runtime. Install: "
                "python -m pip install -e './mol2sm[detection]'"
            ) from exc
        path = model_path(model)
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        if self.session.get_inputs()[0].shape != [1, 3, 640, 640]:
            raise RuntimeError("unsupported MolDetv2 input shape")
        if self.session.get_outputs()[0].shape != [1, 5, 8400]:
            raise RuntimeError("unsupported MolDetv2 output shape")
        self.threshold, self.tile_size, self.tiled = threshold, tile_size, tiled
        self.metadata = {
            "name": self.name, "model": str(path), "model_sha256": MODEL_SHA256,
            "model_url": MODEL_URL, "model_card": MODEL_CARD,
            "weights_license": "CC-BY-NC-SA-4.0 (upstream model card)",
            "export_metadata": self.session.get_modelmeta().custom_metadata_map,
            "threshold": threshold, "nms_iou": .45, "tile_size": tile_size if tiled else None,
            "runtime": ort.__version__,
        }

    def detect(self, image):
        tiles = tile_boxes(image.size, self.tile_size) if self.tiled else [(0, 0, *image.size)]
        records = []
        for tile in tiles:
            im = image.crop(tile)
            tensor, *transform = letterbox(im)
            output = self.session.run(None, {"images": tensor})[0]
            for record in decode(output, im.size, transform, tile[:2], self.threshold):
                b = record["box"]
                # Reject clipping at internal tile seams, not at the original image border.
                if ((tile[0] > 0 and b[0] - tile[0] < 3)
                    or (tile[1] > 0 and b[1] - tile[1] < 3)
                    or (tile[2] < image.width and tile[2] - b[2] < 3)
                    or (tile[3] < image.height and tile[3] - b[3] < 3)):
                    continue
                record["tile"] = list(tile)
                record["touches_source_edge"] = (
                    b[0] < 3 or b[1] < 3 or image.width - b[2] < 3 or image.height - b[3] < 3
                )
                records.append(record)
        self.metadata["tiles_run"] = len(tiles)
        return suppress_duplicates(records, self.threshold)
