"""Long-lived JSON-lines worker, so another process can reuse loaded models.

DECIMER takes minutes to initialize, and its TensorFlow stack cannot share an
environment with every host application (A-LiME pins Python 3.10 and NumPy 1).
A host therefore starts this worker once, from this package's own virtualenv,
and sends one JSON request per line on stdin; one JSON response per line comes
back on stdout.

Requests::

    {"id": 1, "op": "ping"}
    {"id": 2, "op": "extract", "source": "/abs/figure.png", "output": "/abs/new-dir",
     "mode": "auto", "detector_threshold": 0.5, "tile_size": 768, "crop_margin": 0,
     "backend": "decimer"}
    {"id": 3, "op": "shutdown"}

Responses are ``{"id": ..., "ok": true, ...}`` or ``{"id": ..., "ok": false,
"error": "..."}``. An ``extract`` response carries the same report that
``results.json`` holds. Anything a library prints goes to stderr, never to the
protocol stream.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from importlib.metadata import PackageNotFoundError, version

from .backends import DecimerRecognizer, Prediction
from .pipeline import extract

log = logging.getLogger(__name__)

_EXTRACT_OPTIONS = {"page", "dpi", "region", "mode", "backend", "detector_model",
                    "detector_threshold", "tile_size", "tiled", "crop_margin"}


class LazyDecimer:
    """Loads DECIMER on the first crop, so figures without detections stay cheap."""

    name = DecimerRecognizer.name

    def __init__(self):
        self._recognizer = None

    def predict(self, image) -> Prediction:
        if self._recognizer is None:
            log.info("Loading DECIMER; first use downloads upstream model weights")
            self._recognizer = DecimerRecognizer()
        return self._recognizer.predict(image)


class Worker:
    def __init__(self):
        self.recognizer = LazyDecimer()
        self.detectors = {}

    def _detector(self, options):
        from .detection import MolDetDetector

        key = (options.get("detector_model"), options.get("detector_threshold", .5),
               options.get("tile_size", 768), options.get("tiled", True))
        if key not in self.detectors:
            self.detectors[key] = MolDetDetector(key[0], threshold=key[1],
                                                 tile_size=key[2], tiled=key[3])
        return self.detectors[key]

    def handle(self, request):
        op = request.get("op")
        if op == "ping":
            versions = {}
            for name in ("chemschematicresolver-modern", "decimer", "tensorflow", "rdkit",
                         "onnxruntime"):
                try:
                    versions[name] = version(name)
                except PackageNotFoundError:
                    pass
            return {"versions": versions, "python": sys.version.split()[0]}
        if op == "extract":
            options = {k: v for k, v in request.items() if k in _EXTRACT_OPTIONS}
            unknown = set(request) - _EXTRACT_OPTIONS - {"id", "op", "source", "output"}
            if unknown:
                raise ValueError(f"unknown extract option(s): {', '.join(sorted(unknown))}")
            if options.get("mode", "auto") == "auto":
                options["mode"] = "auto"
                options["detector"] = self._detector(options)
            if options.get("backend", "decimer") == "decimer":
                options["recognizer"] = self.recognizer
            return {"report": extract(request["source"], request["output"], **options)}
        raise ValueError(f"unknown op: {op!r}")


def main():
    # Keep the real stdout for the protocol; send fd 1 (C and Python prints
    # from TensorFlow, DECIMER, ...) to stderr so they cannot corrupt it.
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="csr2-worker %(levelname)s: %(message)s")
    worker = Worker()
    for line in sys.stdin:
        if not line.strip():
            continue
        request_id = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("request must be a JSON object")
            request_id = request.get("id")
            if request.get("op") == "shutdown":
                protocol.write(json.dumps({"id": request_id, "ok": True}) + "\n")
                break
            response = {"id": request_id, "ok": True, **worker.handle(request)}
        except Exception as exc:  # one bad request must not kill the worker
            log.exception("Request failed")
            response = {"id": request_id, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        protocol.write(json.dumps(response, allow_nan=False) + "\n")
    protocol.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
