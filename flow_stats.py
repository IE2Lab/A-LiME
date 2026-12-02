"""Report paper extraction outcomes for each Prefect run in A-LiME's database.

    python flow_stats.py
    python flow_stats.py --out reports/flow_stats
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from libs.monitor.store import PROJECT_ROOT, resolve_db_path


def read_runs(path: Path) -> list[dict]:
    """Read one consistent snapshot, including outcomes from unfinished runs."""
    # Opening Store would create or migrate the database. A report only reads it.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        runs = db.execute("""
            SELECT id, started_at, finished_at, searched, new_papers, extracted, failed
            FROM runs WHERE trigger = 'prefect' ORDER BY id DESC
        """).fetchall()
        # papers holds the latest attempt per DOI. Only consult it for open runs:
        # a later attempt can move a paper to another run.
        live = {}
        for row in db.execute("""
            SELECT p.run_id, p.status, COUNT(*) AS n
            FROM papers p JOIN runs r ON r.id = p.run_id
            WHERE r.trigger = 'prefect' AND r.finished_at IS NULL
              AND p.last_attempt_at IS NOT NULL
            GROUP BY p.run_id, p.status
        """):
            live.setdefault(row["run_id"], {})[row["status"]] = row["n"]

    results = []
    for run in runs:
        if run["finished_at"] is None:
            statuses = live.get(run["id"], {})
            searched = selected = None  # the flow fills these in at finish_run
            recorded = sum(statuses.values())
            extracted = statuses.get("extracted", 0)
            failed = statuses.get("failed", 0)
        else:
            searched, selected = run["searched"], run["new_papers"]
            recorded = selected
            extracted, failed = run["extracted"], run["failed"]
        results.append({
            "run_id": run["id"], "started_at": run["started_at"],
            "finished_at": run["finished_at"], "searched": searched,
            "selected": selected, "recorded": recorded, "extracted": extracted,
            "other": recorded - extracted - failed, "failed": failed,
        })
    return results


def render_markdown(runs: list[dict], as_of: str) -> str:
    lines = ["# Prefect extraction runs", "", f"Snapshot at {as_of}", ""]
    if not runs:
        return "\n".join([*lines, "No Prefect runs recorded in this database.", ""])
    lines += [
        "| Run | Extraction | Started (UTC) | Searched | Selected | Recorded | Extracted | Other | Failed |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for run in runs:
        phase = "Finished" if run["finished_at"] else "Open"
        started = datetime.fromisoformat(run["started_at"]).astimezone(timezone.utc)
        counts = [run[k] for k in ("searched", "selected", "recorded", "extracted", "other", "failed")]
        cells = [run["run_id"], phase, started.strftime("%Y-%m-%d %H:%M"), *counts]
        lines.append("| " + " | ".join("—" if v is None else str(v) for v in cells) + " |")
    lines += ["", "Other counts selected papers that returned an outcome such as "
              "`no_data_extracted` or a skip. Failed counts paper tasks that ended in an exception."]
    if any(run["finished_at"] is None for run in runs):
        lines += ["", "Open means the extraction summary is still missing. Counts reflect the latest "
                  "paper outcomes attributed to that run. A later attempt can move a DOI to another "
                  "run. The flow saves the search and selection totals when extraction finishes."]
    return "\n".join([*lines, ""])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, help="A-LiME database (default: A_LIME_DB or data/alime.db)")
    parser.add_argument("--out", type=Path, help="also write stats.md and stats.json in this directory")
    args = parser.parse_args(argv)
    load_dotenv(PROJECT_ROOT / ".env")
    path = resolve_db_path(args.db)
    try:
        runs = read_runs(path)
    except sqlite3.Error as exc:
        parser.exit(1, f"Cannot read A-LiME run history from {path}: {exc}\n")
    as_of = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report = render_markdown(runs, as_of)
    print(report, end="")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "stats.md").write_text(report, encoding="utf-8")
        (args.out / "stats.json").write_text(
            json.dumps({"as_of": as_of, "runs": runs}, indent=2) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
