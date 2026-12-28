"""A-LiME as an MCP server: run the extraction pipeline from an agent harness.

Register it with Claude Code (or any MCP client that speaks stdio):

    claude mcp add --scope user a-lime -- \\
        uv run --directory /path/to/A-LiME python mcp_server.py

Tools
-----
``extract_from_pdf`` / ``extract_from_doi`` queue one paper and return a job
id immediately; ``get_job`` reports progress (it can wait up to a minute per
call) and, once the job is done, a compact summary of what was extracted;
``get_results`` returns one section of ``extracted_data.json`` at a time;
``list_jobs``, ``cancel_job`` and ``list_extractions`` cover the rest.

Extraction is asynchronous because a single paper takes minutes, one model
call per figure and table, which is far longer than an MCP tool call should
block.

LLM backend
-----------
By default (``A_LIME_MCP_BACKEND=claude-code``) every text and vision call
goes through the local, signed-in Claude Code CLI (see
``libs/llm/claude_code.py``), so no LLM API key is needed. Set
``A_LIME_MCP_BACKEND=env`` to use whatever ``.env`` / ``A_LIME_LLM_*``
configure instead (OpenAI, Ollama, ...); the vision model then comes from
``A_LIME_VLM_MODEL`` (default ``openai/gpt-4o``).

Each job runs ``download_and_extract.main`` in its own subprocess, with the
repository as its working directory (the pipeline writes its
``<provider>_LMB_image/`` folders relative to it). That keeps the pipeline's
console output off this server's stdout, which carries the MCP protocol;
keeps torch and friends out of the server process; and means a crash in one
paper cannot take the server down. Job folders live in ``mcp_jobs/``
(``A_LIME_MCP_JOBS_DIR``); ``A_LIME_MCP_MAX_JOBS`` (default 1) jobs run at
once and the rest queue.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

REPO_ROOT = Path(__file__).resolve().parent
JOBS_DIR = Path(os.getenv("A_LIME_MCP_JOBS_DIR") or REPO_ROOT / "mcp_jobs").expanduser()
MAX_JOBS = max(1, int(os.getenv("A_LIME_MCP_MAX_JOBS") or 1))
MAX_WAIT_SECONDS = 55
DEFAULT_MAX_CHARS = 20000

VALID_SOURCES = {"figures", "tables", "text", "all"}
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
RESULT_SECTIONS = (
    "text_extraction", "graph_digitization", "table_extraction", "text_measurements",
    "supplementary_context", "formulation_resolution", "electrode_context",
    "figure_structures",
)
FINAL_STATES = {"succeeded", "failed", "cancelled", "lost"}


# ── Job runner (runs in the child process) ────────────────────────────────

def run_job(job_dir: Path) -> int:
    """Child-process entry: run the pipeline for one job and write result.json."""
    job_dir = Path(job_dir)
    spec = json.loads((job_dir / "job.json").read_text())
    os.chdir(REPO_ROOT)
    sys.path.insert(0, str(REPO_ROOT))
    outcome: dict[str, Any]
    try:
        import importlib

        # module:function taking the CLI argv and returning status dicts. Only
        # tests change it; the default is the real command-line pipeline.
        module_name, _, func_name = (os.getenv("A_LIME_MCP_PIPELINE")
                                     or "download_and_extract:main").partition(":")
        pipeline = getattr(importlib.import_module(module_name), func_name or "main")
        results = pipeline(spec["argv"])
        outcome = {"state": "succeeded", "results": results or []}
    except SystemExit as e:  # argparse rejected the arguments
        outcome = {"state": "failed", "error": f"Invalid arguments (exit {e.code}); see log."}
    except BaseException as e:  # noqa: BLE001 - report every failure to the caller
        outcome = {"state": "failed", "error": f"{type(e).__name__}: {e}",
                   "traceback": traceback.format_exc()}
    outcome["finished_at"] = time.time()
    tmp = job_dir / "result.json.tmp"
    tmp.write_text(json.dumps(outcome, indent=2, default=str))
    tmp.replace(job_dir / "result.json")
    return 0 if outcome["state"] == "succeeded" else 1


# ── Job management (server side) ──────────────────────────────────────────

@dataclass
class Job:
    job_id: str
    kind: str
    target: str
    argv: list[str]
    state: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    pid: int | None = None
    error: str | None = None

    @property
    def dir(self) -> Path:
        return JOBS_DIR / self.job_id

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "job.json.tmp"
        tmp.write_text(json.dumps(asdict(self), indent=2))
        tmp.replace(self.dir / "job.json")


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class JobManager:
    def __init__(self, workers: int = MAX_JOBS):
        self.jobs: dict[str, Job] = {}
        self.procs: dict[str, subprocess.Popen] = {}
        self.lock = threading.Lock()
        self.pending: queue.Queue[str] = queue.Queue()
        self.changed = threading.Condition(self.lock)
        for _ in range(workers):
            threading.Thread(target=self._worker, daemon=True).start()

    # submission / lookup

    def submit(self, kind: str, target: str, argv: list[str]) -> Job:
        job = Job(job_id=time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
                  kind=kind, target=target, argv=argv)
        with self.lock:
            self.jobs[job.job_id] = job
            job.save()
        self.pending.put(job.job_id)
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            job = self.jobs.get(job_id)
        if job is not None:
            return job
        return self._load(job_id)

    def _load(self, job_id: str) -> Job | None:
        """A job from an earlier server session, rebuilt from its folder."""
        if not re.fullmatch(r"[\w-]+", job_id or ""):
            return None
        path = JOBS_DIR / job_id / "job.json"
        if not path.is_file():
            return None
        try:
            job = Job(**json.loads(path.read_text()))
        except (OSError, TypeError, json.JSONDecodeError):
            return None
        result = read_result(job)
        if result:
            job.state, job.finished_at = result.get("state", "failed"), result.get("finished_at")
            job.error = result.get("error")
        elif job.state in {"queued", "running"} and not _pid_alive(job.pid):
            job.state = "lost"
            job.error = "The server stopped before this job finished."
        return job

    def all(self) -> list[Job]:
        jobs = {}
        if JOBS_DIR.is_dir():
            for path in JOBS_DIR.iterdir():
                job = self._load(path.name) if path.is_dir() else None
                if job:
                    jobs[job.job_id] = job
        with self.lock:
            jobs.update(self.jobs)
        return sorted(jobs.values(), key=lambda j: j.created_at, reverse=True)

    def wait(self, job_id: str, seconds: float) -> None:
        deadline = time.time() + seconds
        with self.changed:
            while True:
                job = self.jobs.get(job_id)
                remaining = deadline - time.time()
                if job is None or job.state in FINAL_STATES or remaining <= 0:
                    return
                self.changed.wait(timeout=remaining)

    def cancel(self, job_id: str) -> Job | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None or job.state in FINAL_STATES:
                return job
            proc = self.procs.get(job_id)
            job.state, job.finished_at = "cancelled", time.time()
            job.save()
            self.changed.notify_all()
        if proc is not None:
            _terminate(proc)
        return job

    def shutdown(self) -> None:
        with self.lock:
            procs = list(self.procs.values())
        for proc in procs:
            _terminate(proc)

    # execution

    def _worker(self) -> None:
        while True:
            job_id = self.pending.get()
            try:
                self._run(job_id)
            except Exception as e:  # noqa: BLE001 - never let a worker thread die
                with self.lock:
                    job = self.jobs[job_id]
                    job.state, job.error, job.finished_at = "failed", str(e), time.time()
                    job.save()
                    self.changed.notify_all()

    def _run(self, job_id: str) -> None:
        with self.lock:
            job = self.jobs[job_id]
            if job.state != "queued":
                return
            log = open(job.dir / "log.txt", "ab")
            proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--run-job", str(job.dir)],
                cwd=REPO_ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                start_new_session=True,
            )
            log.close()
            self.procs[job_id] = proc
            job.state, job.started_at, job.pid = "running", time.time(), proc.pid
            job.save()
            self.changed.notify_all()

        returncode = proc.wait()

        with self.lock:
            self.procs.pop(job_id, None)
            if job.state == "cancelled":
                return
            result = read_result(job)
            if result:
                job.state, job.error = result.get("state", "failed"), result.get("error")
            else:
                job.state = "failed"
                job.error = f"Pipeline process exited with code {returncode} without a result; see log."
            job.finished_at = time.time()
            job.save()
            self.changed.notify_all()


def _terminate(proc: subprocess.Popen) -> None:
    """Stop a job's whole process group (the pipeline starts children of its own)."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    except (ProcessLookupError, PermissionError):
        return
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def read_result(job: Job) -> dict | None:
    path = job.dir / "result.json"
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def log_tail(job: Job, lines: int = 25) -> str:
    path = job.dir / "log.txt"
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 64 * 1024))
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


# ── Building pipeline arguments ───────────────────────────────────────────

class ToolInputError(ValueError):
    pass


def _existing_file(path: str, what: str) -> str:
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise ToolInputError(f"{what} not found: {resolved}")
    return str(resolved)


def _sources(value: str) -> str:
    parts = [p.strip().lower() for p in (value or "figures").split(",") if p.strip()]
    bad = [p for p in parts if p not in VALID_SOURCES]
    if bad or not parts:
        raise ToolInputError(
            f"Unknown source(s) {bad or value!r}; use a comma-separated mix of "
            "figures, tables and text, or 'all'.")
    return ",".join(parts)


def _doi(value: str) -> str:
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", value.strip(), flags=re.I)
    if not DOI_RE.match(doi):
        raise ToolInputError(f"{value!r} does not look like a DOI (expected 10.xxxx/...).")
    return doi


def backend_args(model: str | None, digitization_method: str) -> list[str]:
    """CLI flags that select the LLM/VLM backend for a job."""
    backend = (os.getenv("A_LIME_MCP_BACKEND") or "claude-code").lower()
    args = ["--digitization-method", digitization_method]
    if backend == "claude-code":
        model = model or os.getenv("A_LIME_CLAUDE_MODEL")
        args += ["--llm-backend", "claude-code",
                 "--vlm-model", f"claude-code/{model}" if model else "claude-code"]
        if model:
            args += ["--llm-model", model]
    elif backend == "env":
        if model:
            args += ["--llm-model", model]
        vlm_model = os.getenv("A_LIME_VLM_MODEL") or "openai/gpt-4o"
        if (os.getenv("A_LIME_LLM_BACKEND") or "").lower() == "openrouter":
            # As in flows/alime_flow.py, vision follows an OpenRouter text backend.
            from libs.llm.openrouter import vlm_id
            vlm_model = vlm_id(vlm_model)
        args += ["--vlm-model", vlm_model]
    else:
        raise ToolInputError(
            f"A_LIME_MCP_BACKEND={backend!r} is not supported; use 'claude-code' or 'env'.")
    return args


def common_args(sources: str, table_method: str, si_paths: list[str] | None,
                supplementary: str, extra_figures: str | None = None) -> list[str]:
    args = ["--sources", _sources(sources), "--table-method", table_method,
            "--supplementary", supplementary]
    if si_paths:
        args += ["--si", *[_existing_file(p, "SI file") for p in si_paths]]
    if extra_figures:
        from libs.caption.Caption_miner import parse_figure_panels
        try:
            parse_figure_panels(extra_figures)
        except ValueError as e:
            raise ToolInputError(f"extra_figures: {e}") from None
        if not {"figures", "all"} & set(_sources(sources).split(",")):
            raise ToolInputError("extra_figures requires 'figures' in sources.")
        args += ["--extra-figures", extra_figures]
    return args


# ── Summaries of extracted_data.json ──────────────────────────────────────

def _series_points(series: dict) -> int:
    for key in ("data_points", "points"):
        if isinstance(series.get(key), list):
            return len(series[key])
    return 0


def _flat_axis(block: dict, name: str) -> str | None:
    """``{"y_label": "Voltage", "y_unit": "V"}`` -> ``"Voltage [V]"``."""
    label, unit = block.get(f"{name}_label"), block.get(f"{name}_unit")
    if not label and not unit:
        return None
    if not unit or (label and unit in label):
        return str(label or unit)
    return f"{label or '?'} [{unit}]"


def _axes(fig: dict) -> dict:
    """Axis labels in whichever layout the digitizer wrote."""
    out = {}
    for name in ("x", "y"):
        axis = fig.get(f"{name}_axis")  # OCR (MatGD): {"label", "unit", "scale", ...}
        if isinstance(axis, dict) and (axis.get("label") or axis.get("unit")):
            out[name] = _flat_axis({f"{name}_label": axis.get("label"),
                                    f"{name}_unit": axis.get("unit")}, name)
        elif isinstance(fig.get("axes"), dict):  # VLM before schema 8: one flat block
            out[name] = _flat_axis(fig["axes"], name)
    return {k: v for k, v in out.items() if v}


def _figure_summary(fig: Any) -> Any:
    if not isinstance(fig, dict):
        return {"type": type(fig).__name__}
    series = [s for s in fig.get("series") or [] if isinstance(s, dict)]
    out: dict[str, Any] = {
        "method": fig.get("method") or ("ocr" if "pixel_points" in (series[0] if series else {}) else None),
        "model": fig.get("model"),
        "target_panels": fig.get("target_panels"),
        "n_series": len(series),
        "n_points": sum(_series_points(s) for s in series),
        "series_labels": [s.get("label") for s in series[:12]],
        **_axes(fig),
    }
    panels = fig.get("panels")  # VLM schema 8+: axes and description per panel
    if isinstance(panels, dict) and panels:
        out["panels"] = {}
        for key, panel in panels.items():
            if not isinstance(panel, dict):
                continue
            n = sum(1 for s in series if s.get("panel") == key)
            out["panels"][key] = {k: v for k, v in {
                "description": panel.get("description"), "n_series": n,
                "x": _flat_axis(panel, "x"), "y": _flat_axis(panel, "y"),
                "property": panel.get("property_fom"),
            }.items() if v not in (None, [], "")}
    warnings = [w for w in fig.get("warnings") or [] if isinstance(w, str)]
    if warnings:
        out["warnings"] = [w if len(w) <= 220 else w[:217] + "..." for w in warnings[:3]]
        if len(warnings) > 3:
            out["more_warnings"] = len(warnings) - 3
    return {k: v for k, v in out.items() if v not in (None, [], {})}


def _record_set_summary(record_set: Any) -> Any:
    if not isinstance(record_set, dict):
        return {"type": type(record_set).__name__}
    rows = [r for r in record_set.get("rows") or [] if isinstance(r, dict)]
    source = record_set.get("source") or {}
    return {
        "source": source.get("label") or source.get("kind"),
        "caption": (source.get("caption") or "")[:160] or None,
        "n_rows": len(rows),
        "n_measurements": sum(len(r.get("measurements") or []) for r in rows),
        "row_labels": [r.get("label") or (r.get("subject") or {}).get("name") for r in rows[:10]],
    }


def summarize_output(path: Path) -> dict:
    """A compact overview of one extracted_data.json, small enough for a model to read."""
    path = Path(path)
    data = json.loads(path.read_text())
    summary: dict[str, Any] = {"output_path": str(path)}
    kg = path.parent / "knowledge_graph.ttl"
    if kg.is_file():
        summary["knowledge_graph_path"] = str(kg)
    if isinstance(data, list):  # legacy files hold text_extraction only
        summary["text_extraction_entries"] = len(data)
        summary["available_sections"] = ["text_extraction"]
        return summary

    for key in ("doi", "title", "provider"):
        if data.get(key):
            summary[key] = data[key]
    te = data.get("text_extraction")
    if isinstance(te, list):
        summary["text_extraction_entries"] = len(te)
        cells = {c.get("name_cell") for e in te if isinstance(e, dict)
                 for c in e.get("cell") or [] if isinstance(c, dict) and c.get("name_cell")}
        if cells:
            summary["cells_mentioned"] = sorted(cells)[:25]
    gd = data.get("graph_digitization")
    if isinstance(gd, dict) and gd:
        summary["figures"] = {name: _figure_summary(fig) for name, fig in gd.items()}
    tables = data.get("table_extraction")
    if isinstance(tables, list) and tables:
        summary["tables"] = [_record_set_summary(t) for t in tables]
    tm = data.get("text_measurements")
    if tm:
        summary["text_measurements"] = (_record_set_summary(tm) if isinstance(tm, dict)
                                        else {"n_record_sets": len(tm)})
    summary["available_sections"] = [k for k in data if k not in ("doi", "title", "provider")]
    return summary


def _job_outputs(job: Job) -> list[dict]:
    result = read_result(job) or {}
    papers = []
    for status in result.get("results") or []:
        entry = {k: status.get(k) for k in ("doi", "provider", "status", "title", "output_path", "warnings")
                 if status.get(k) is not None}
        output = status.get("output_path")
        if output and Path(REPO_ROOT, output).is_file():
            try:
                entry["summary"] = summarize_output(Path(REPO_ROOT, output).resolve())
            except (OSError, json.JSONDecodeError) as e:
                entry["summary_error"] = str(e)
        papers.append(entry)
    return papers


def _job_view(job: Job, include_log: bool = True) -> dict:
    now = time.time()
    view: dict[str, Any] = {
        "job_id": job.job_id, "kind": job.kind, "target": job.target, "state": job.state,
        "elapsed_seconds": round(((job.finished_at or now) - (job.started_at or job.created_at)), 1),
        "job_dir": str(job.dir),
    }
    if job.error:
        view["error"] = job.error
    if job.state == "succeeded":
        view["papers"] = _job_outputs(job)
    if include_log and job.state != "succeeded":
        view["log_tail"] = log_tail(job)
    if job.state in {"queued", "running"}:
        view["hint"] = "Call get_job again with wait_seconds to wait for it to finish."
    return view


def _truncate(value: Any, max_chars: int) -> dict:
    text = json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return {"data": value, "truncated": False}
    return {"data_json_prefix": text[:max_chars], "truncated": True, "total_chars": len(text)}


# ── MCP server ────────────────────────────────────────────────────────────

def build_server():
    from mcp.server.fastmcp import FastMCP

    manager = JobManager()
    atexit.register(manager.shutdown)

    mcp = FastMCP(
        "a-lime",
        log_level=os.getenv("A_LIME_MCP_LOG_LEVEL") or "WARNING",
        instructions=(
            "A-LiME extracts structured battery/electrolyte data (cell and material metadata, "
            "digitized figure series, table and text measurement records) from scientific papers. "
            "Start a job with extract_from_pdf or extract_from_doi, then poll get_job with "
            "wait_seconds until its state is final; one paper usually takes several minutes. "
            "The finished job includes a summary per paper. Use get_results to read one section "
            "(or one figure/table) at a time instead of the whole file. Choose `sources` from "
            "what the user asks for: figures for plotted data, tables for tabulated values, text "
            "for values only stated in prose."
        ),
    )

    def _submit(kind: str, target: str, argv: list[str]) -> dict:
        job = manager.submit(kind, target, argv)
        with manager.lock:
            ahead = sum(1 for j in manager.jobs.values() if j.state in {"queued", "running"}) - 1
        return {"job_id": job.job_id, "state": job.state, "jobs_ahead": max(0, ahead),
                "next": "Call get_job(job_id, wait_seconds=55) until state is final."}

    @mcp.tool()
    def extract_from_pdf(
        pdf_path: str,
        sources: str = "figures",
        doi: str | None = None,
        si_paths: list[str] | None = None,
        digitization_method: Literal["vlm", "ocr", "calibrated"] = "vlm",
        table_method: Literal["auto", "vlm", "text"] = "auto",
        model: str | None = None,
        extra_figures: str | None = None,
    ) -> dict:
        """Run the A-LiME pipeline on a paper PDF that is already on disk.

        Returns a job id immediately; poll get_job for progress and results.

        Args:
            pdf_path: Absolute path to the manuscript PDF.
            sources: Comma-separated mix of 'figures' (find and digitize data plots),
                'tables' (every table into measurement records) and 'text' (values stated
                in prose), or 'all'. Pick what the user's question needs; each extra source
                adds model calls.
            doi: The paper's DOI, if known. Labels the output, and is required for si_paths.
            si_paths: Absolute paths of supplementary-information files (PDF/DOCX) to mine
                alongside the paper. Requires doi.
            digitization_method: 'vlm' uses visual panel readings, 'calibrated' refines them from pixels, and 'ocr' uses the
                OpenCV/Tesseract digitizer (needs Tesseract installed, no model calls).
            table_method: 'auto' renders PDF tables for the vision model; 'text' reads the
                PDF text layer instead.
            model: Optional model alias/id for the extraction calls (e.g. 'sonnet', 'haiku').
                Defaults to the server's configured model.
            extra_figures: Figures or panels to digitize besides the cycling and
                electrolyte-property plots picked from the captions, e.g. '2a,5b,10'
                (voltammograms, spectra, ...). Requires 'figures' in sources.
        """
        try:
            pdf = _existing_file(pdf_path, "PDF")
            argv = ["--pdf", pdf]
            if doi:
                argv += ["--doi", _doi(doi)]
            if si_paths and not doi:
                raise ToolInputError("si_paths requires the paper's doi.")
            argv += common_args(sources, table_method, si_paths,
                                "extract" if si_paths else "off", extra_figures)
            argv += backend_args(model, digitization_method)
        except ToolInputError as e:
            return {"error": str(e)}
        return _submit("pdf", pdf, argv)

    @mcp.tool()
    def extract_from_doi(
        doi: str,
        sources: str = "figures",
        supplementary: Literal["off", "download", "extract"] = "off",
        si_paths: list[str] | None = None,
        digitization_method: Literal["vlm", "ocr", "calibrated"] = "vlm",
        table_method: Literal["auto", "vlm", "text"] = "auto",
        model: str | None = None,
        extra_figures: str | None = None,
    ) -> dict:
        """Download a paper by DOI and run the A-LiME pipeline on it.

        Uses publisher TDM APIs when their keys are configured (Elsevier, Springer
        Nature, Wiley) and falls back to open-access copies via OpenAlex. Returns a job
        id immediately; poll get_job for progress and results.

        Args:
            doi: The paper's DOI, e.g. 10.1002/batt.202300080 (a doi.org URL also works).
            sources: Comma-separated mix of 'figures', 'tables' and 'text', or 'all'.
            supplementary: 'extract' also downloads and mines the supplementary information,
                'download' only stores it, 'off' skips it. SI extraction adds many model calls.
            si_paths: Absolute paths of SI files saved locally, used instead of downloading SI.
            digitization_method: 'vlm' for panel readings, 'calibrated' for pixel refinement, or 'ocr' for OpenCV/Tesseract.
            table_method: 'auto', 'vlm' or 'text'.
            model: Optional model alias/id for the extraction calls.
            extra_figures: Figures or panels to digitize besides the cycling and
                electrolyte-property plots picked from the captions, e.g. '2a,5b,10'
                (voltammograms, spectra, ...). Requires 'figures' in sources.
        """
        try:
            clean = _doi(doi)
            if si_paths and supplementary == "off":
                supplementary = "extract"
            argv = [clean, *common_args(sources, table_method, si_paths, supplementary, extra_figures),
                    *backend_args(model, digitization_method)]
        except ToolInputError as e:
            return {"error": str(e)}
        return _submit("doi", clean, argv)

    @mcp.tool()
    def get_job(job_id: str, wait_seconds: int = 0) -> dict:
        """Report a job's state; once it has succeeded, include a summary of each paper.

        Args:
            job_id: Id returned by extract_from_pdf / extract_from_doi.
            wait_seconds: Block up to this many seconds (max 55) for the job to finish
                before answering. Use ~55 while polling a running job.
        """
        if wait_seconds > 0:
            manager.wait(job_id, min(wait_seconds, MAX_WAIT_SECONDS))
        job = manager.get(job_id)
        if job is None:
            return {"error": f"No job {job_id!r}. list_jobs shows known jobs."}
        return _job_view(job)

    @mcp.tool()
    def list_jobs(limit: int = 20) -> list[dict]:
        """List recent extraction jobs, newest first."""
        return [{"job_id": j.job_id, "kind": j.kind, "target": j.target, "state": j.state,
                 "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(j.created_at))}
                for j in manager.all()[:max(1, limit)]]

    @mcp.tool()
    def cancel_job(job_id: str) -> dict:
        """Stop a queued or running job."""
        job = manager.cancel(job_id)
        if job is None:
            return {"error": f"No running job {job_id!r} in this server session."}
        return {"job_id": job.job_id, "state": job.state}

    @mcp.tool()
    def get_results(
        job_id: str | None = None,
        output_path: str | None = None,
        section: str | None = None,
        item: str | None = None,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> dict:
        """Read extracted data: a summary by default, or one section / item of it.

        Give either job_id (a succeeded job) or output_path (an extracted_data.json, as
        listed by list_extractions). Without section, returns the summary.

        Args:
            job_id: A succeeded job's id.
            output_path: Path to an extracted_data.json.
            section: One of text_extraction, graph_digitization, table_extraction,
                text_measurements, supplementary_context, formulation_resolution,
                electrode_context, figure_structures, or 'all'.
            item: Within a section, one figure name (e.g. 'Figure3') for
                graph_digitization or a 0-based index for list sections.
            max_chars: Truncate the returned JSON beyond this many characters. The full
                file is always at output_path.
        """
        if job_id:
            job = manager.get(job_id)
            if job is None:
                return {"error": f"No job {job_id!r}."}
            outputs = [p.get("output_path") for p in _job_outputs(job) if p.get("output_path")]
            if not outputs:
                return {"error": f"Job {job_id} has no extracted_data.json (state: {job.state}).",
                        **({"job_error": job.error} if job.error else {})}
            path = Path(REPO_ROOT, outputs[0]).resolve()
        elif output_path:
            path = Path(output_path).expanduser()
            path = (path if path.is_absolute() else REPO_ROOT / path).resolve()
            if path.is_dir():
                path = path / "extracted_data.json"
        else:
            return {"error": "Give job_id or output_path."}
        if not path.is_file():
            return {"error": f"Not found: {path}"}

        if not section:
            return summarize_output(path)
        data = json.loads(path.read_text())
        if isinstance(data, list):
            data = {"text_extraction": data}
        if section == "all":
            value = data
        elif section in data:
            value = data[section]
        else:
            return {"error": f"Section {section!r} is not in this file.",
                    "available_sections": list(data)}
        if item is not None:
            if isinstance(value, dict):
                if item not in value:
                    return {"error": f"No item {item!r} in {section}.", "items": list(value)}
                value = value[item]
            elif isinstance(value, list):
                try:
                    value = value[int(item)]
                except (ValueError, IndexError):
                    return {"error": f"Item must be an index below {len(value)} for {section}."}
        return {"output_path": str(path), "section": section, "item": item,
                **_truncate(value, max(1000, max_chars))}

    @mcp.tool()
    def list_extractions(contains: str | None = None, limit: int = 50) -> list[dict]:
        """List papers already extracted on this machine, newest first.

        Args:
            contains: Only papers whose folder name, DOI or title contains this text.
            limit: Maximum number of entries.
        """
        entries = []
        for path in REPO_ROOT.glob("*_LMB_image/*/extracted_data.json"):
            entry = {"paper": path.parent.name, "provider_dir": path.parent.parent.name,
                     "output_path": str(path), "modified": path.stat().st_mtime}
            try:
                data = json.loads(path.read_text())
                if isinstance(data, dict):
                    entry.update({k: data[k] for k in ("doi", "title") if data.get(k)})
            except (OSError, json.JSONDecodeError):
                pass
            if contains and contains.lower() not in json.dumps(entry).lower():
                continue
            entries.append(entry)
        entries.sort(key=lambda e: e["modified"], reverse=True)
        for e in entries:
            e["modified"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(e["modified"]))
        return entries[:max(1, limit)]

    return mcp


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--run-job":
        return run_job(Path(argv[1]))

    # Server-side settings (A_LIME_MCP_*, A_LIME_VLM_MODEL) may live in .env too.
    # Jobs inherit this environment, and the pipeline's own load_dotenv never
    # overrides it, so .env behaves the same as when running the CLI directly.
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")

    def _stop(*_):
        sys.exit(0)

    signal.signal(signal.SIGTERM, _stop)
    build_server().run()  # stdio transport
    return 0


if __name__ == "__main__":
    sys.exit(main())
