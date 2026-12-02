import json

import pytest

from flow_stats import main, read_runs
from libs.monitor.store import Store


def test_finished_totals_survive_reextraction_and_open_counts_exclude_other_runs():
    store = Store()
    first = store.start_run("prefect")
    store.record_attempt("10.1/a", "extracted", run_id=first)
    store.finish_run(first, searched=5, new_papers=2, extracted=1, failed=0, skipped=4)

    second = store.start_run("prefect")
    store.record_attempt("10.1/a", "failed", run_id=second)
    store.record_attempt("10.1/b", "extracted", run_id=second)
    store.record_attempt("10.1/c", "no_data_extracted", run_id=second)
    store.register_paper("10.1/d", run_id=second)
    cli = store.start_run("cli")
    store.record_attempt("10.1/e", "extracted", run_id=cli)
    store.import_paper("10.1/f", "extracted")

    live, final = read_runs(store.path)
    assert (live["run_id"], live["searched"], live["selected"]) == (second, None, None)
    assert (live["recorded"], live["extracted"], live["other"], live["failed"]) == (3, 1, 1, 1)
    assert (final["run_id"], final["searched"], final["selected"]) == (first, 5, 2)
    assert (final["recorded"], final["extracted"], final["other"], final["failed"]) == (2, 1, 1, 0)


def test_open_run_without_outcomes_and_export(tmp_path, capsys):
    store = Store()
    run_id = store.start_run("prefect")
    report_dir = tmp_path / "report"
    assert main(["--out", str(report_dir)]) == 0
    assert (report_dir / "stats.md").read_text() == capsys.readouterr().out
    run, = json.loads((report_dir / "stats.json").read_text())["runs"]
    assert (run["run_id"], run["recorded"], run["extracted"]) == (run_id, 0, 0)
    assert run["finished_at"] is None
    assert run["selected"] is None


def test_empty_history_and_missing_database(tmp_path, capsys):
    store = Store()
    assert main(["--db", str(store.path)]) == 0
    assert "No Prefect runs" in capsys.readouterr().out
    missing = tmp_path / "missing.db"
    with pytest.raises(SystemExit) as exc:
        main(["--db", str(missing)])
    assert exc.value.code == 1
    assert not missing.exists()
