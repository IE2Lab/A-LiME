"""Client for the mol2sm (``csr2``) structure-recognition worker.

mol2sm needs TensorFlow + DECIMER, Python >= 3.11 and NumPy 2, none of which
can live in A-LiME's Python 3.10 / NumPy 1 environment (and an importable
Keras 3 also breaks ``transformers``). It therefore keeps its own virtualenv
and runs as a separate process: ``python -m csr2.worker`` reads one JSON
request per line and answers with one JSON line, keeping DECIMER loaded
between figures so its multi-minute start-up is paid once per run.

Setup (once)::

    uv venv mol2sm/.venv --python 3.12
    uv pip install --python mol2sm/.venv/bin/python -e './mol2sm[decimer,detection]'

``A_LIME_MOL2SM_PYTHON`` points at a different interpreter that has the
``csr2`` package installed. Model weights are cached under ``mol2sm/.cache``
unless ``PYSTOW_HOME`` / ``CSR2_MODEL_CACHE`` are already set.
"""

from __future__ import annotations

import atexit
import itertools
import json
import logging
import os
import queue
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MOL2SM_DIR = PROJECT_ROOT / "mol2sm"
DEFAULT_PYTHON = MOL2SM_DIR / ".venv" / "bin" / "python"

# DECIMER's first load (and first weight download) takes minutes; later crops
# take seconds. A single request covers one figure.
FIRST_REQUEST_TIMEOUT = 1800
REQUEST_TIMEOUT = 600


class WorkerError(RuntimeError):
    """A request failed (bad input, recognition error)."""


class WorkerUnavailable(WorkerError):
    """The worker could not be started, died, or stopped answering."""


def worker_python() -> Path:
    override = os.getenv("A_LIME_MOL2SM_PYTHON")
    return Path(override).expanduser() if override else DEFAULT_PYTHON


def worker_available() -> bool:
    """True when the mol2sm interpreter exists; does not start the worker."""
    return worker_python().is_file()


class StructureWorker:
    """One ``csr2.worker`` subprocess; requests are serialized."""

    def __init__(self, python: Path | None = None, log_path: Path | None = None):
        self.python = Path(python) if python else worker_python()
        self.log_path = log_path or MOL2SM_DIR / ".cache" / "worker.log"
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue = queue.Queue()
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._answered = False

    def _start(self) -> None:
        if not self.python.is_file():
            raise WorkerUnavailable(
                f"mol2sm interpreter not found at {self.python}; see libs/structure/worker.py "
                "for setup, or set A_LIME_MOL2SM_PYTHON."
            )
        env = dict(os.environ)
        cache = MOL2SM_DIR / ".cache"
        env.setdefault("PYSTOW_HOME", str(cache / "models"))
        env.setdefault("CSR2_MODEL_CACHE", str(cache / "moldetv2"))
        env.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        # The host's PYTHONPATH (project root, MatGD, ...) must not leak into
        # the worker's interpreter.
        env.pop("PYTHONPATH", None)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.log_path, "a", encoding="utf-8")
        logger.info("Starting mol2sm worker: %s -m csr2.worker (log: %s)",
                    self.python, self.log_path)
        self._proc = subprocess.Popen(
            [str(self.python), "-m", "csr2.worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            text=True, bufsize=1, env=env, cwd=str(MOL2SM_DIR),
        )
        log.close()
        self._lines = queue.Queue()
        threading.Thread(target=self._pump, args=(self._proc, self._lines),
                         daemon=True).start()

    @staticmethod
    def _pump(proc, lines):
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)  # EOF

    def request(self, payload: dict, timeout: float | None = None) -> dict:
        """Send one request; return the response or raise ``WorkerError``."""
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            if timeout is None:
                timeout = REQUEST_TIMEOUT if self._answered else FIRST_REQUEST_TIMEOUT
            request_id = next(self._ids)
            try:
                self._proc.stdin.write(json.dumps({**payload, "id": request_id}) + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as e:
                self._kill()
                raise WorkerUnavailable(f"mol2sm worker is not accepting requests: {e}") from e
            try:
                line = self._lines.get(timeout=timeout)
            except queue.Empty:
                self._kill()
                raise WorkerUnavailable(f"mol2sm worker gave no answer within {timeout:.0f} s; "
                                  f"see {self.log_path}") from None
            if line is None:
                self._kill()
                raise WorkerUnavailable(f"mol2sm worker exited; see {self.log_path}")
            response = json.loads(line)
            if response.get("id") != request_id:
                self._kill()
                raise WorkerUnavailable("mol2sm worker answered out of order")
            self._answered = True
            if not response.get("ok"):
                raise WorkerError(response.get("error") or "mol2sm request failed")
            return response

    def extract(self, source, output, **options) -> dict:
        """Detect and recognize every structure in one image; returns the report."""
        payload = {"op": "extract", "source": str(Path(source).resolve()),
                   "output": str(Path(output).resolve()), "mode": "auto", **options}
        return self.request(payload)["report"]

    def _kill(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
        self._proc = None

    def close(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            self._proc = None
            return
        try:
            proc.stdin.write(json.dumps({"op": "shutdown"}) + "\n")
            proc.stdin.flush()
            proc.wait(timeout=20)
        except Exception:
            proc.kill()
        self._proc = None


_shared: StructureWorker | None = None


def get_worker() -> StructureWorker:
    """Process-wide worker, so every paper in a run reuses the loaded models."""
    global _shared
    if _shared is None:
        _shared = StructureWorker()
        atexit.register(_shared.close)
    return _shared
