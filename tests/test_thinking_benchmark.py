import json
from unittest.mock import Mock

import openpyxl
import pytest
import requests
from PIL import Image

from benchmarks.source_data.__main__ import main
from benchmarks.source_data.collect import doi_slug
from benchmarks.source_data.digitize import LEVELS, PAPERS


def test_thinking_comparison_requests_scores_and_resume(tmp_path, monkeypatch):
    for doi in PAPERS:
        paper = tmp_path / "data" / doi_slug(doi)
        paper.mkdir(parents=True)
        Image.new("RGB", (40, 40), "white").save(paper / "Fig1.png")
        workbook = openpyxl.Workbook()
        workbook.active.title = "Fig.1a"
        for row in [["Cycle", "Specific capacity (mAh/g)"], [1, 120], [2, 119]]:
            workbook.active.append(row)
        workbook.save(paper / "source.xlsx")
        (paper / "article.json").write_text(json.dumps({
            "doi": doi, "figures_with_data": [1], "source_data_files": ["source.xlsx"],
            "figures": [{"number": 1, "file": "Fig1.png", "title": "Fig. 1", "caption": doi}]}))

    calls = []
    supported = ["low", "medium", "high"]
    interrupt = True
    monkeypatch.setenv("A_LIME_PANEL_CROP", "off")
    monkeypatch.setenv("A_LIME_VLM_NUM_PREDICT", "24000")
    monkeypatch.setenv("A_LIME_OLLAMA_NUM_CTX", "64000")

    def post(url, json, timeout):
        if url.endswith("/api/show"):
            body = {"capabilities": ["vision", "thinking"], "thinking": {"values": supported}}
        else:
            assert url.endswith("/api/chat")
            level = json["think"]
            prompt = json["messages"][0]["content"]
            doi = next(doi for doi in PAPERS if doi in prompt)
            calls.append((level, doi, json["options"]))
            if interrupt and level == "medium":
                raise requests.ConnectionError("test interruption")
            if "Inventory the figure" in prompt:
                content = '{"panels":[{"panel":"a","series":[{"label":"A","axis":"left"}]}]}'
            elif level == "xhigh" and doi == PAPERS[1]:
                content = "unreadable"
            else:
                content = ('{"panels":{"a":{"x_label":"Cycle number","y_label":"Specific capacity","y_unit":"mAh/g"}},'
                           '"series":[{"panel":"a","label":"A","property_fom":["specific_capacity"],'
                           '"data_points":[{"x":1,"y":120},{"x":2,"y":119}]}]}')
            body = {"message": {"content": content}, "done_reason": "stop"}
        return Mock(status_code=200, json=lambda: body)

    monkeypatch.setattr(requests, "post", post)
    args = ["--data-dir", str(tmp_path / "data"), "--results-dir", str(tmp_path / "out"), "compare-thinking"]
    out = tmp_path / "out" / "ollama_qwen3.8_27b_thinking"
    with pytest.raises(SystemExit, match="xhigh"):
        main(args)
    assert not calls
    supported[:] = LEVELS
    with pytest.raises(RuntimeError, match="Could not reach Ollama"):
        main(args)
    assert not (out / "comparison.json").exists()
    low_calls = [c for c in calls if c[0] == "low"]
    interrupt = False
    main(args)
    assert [c for c in calls if c[0] == "low"] == low_calls
    assert {(level, doi) for level, doi, _ in calls} == {(level, doi) for level in LEVELS for doi in PAPERS}
    assert all(options == {"temperature": 0.1, "num_predict": 24000, "num_ctx": 64000, "seed": 42}
               for _, _, options in calls)
    report = json.loads((out / "comparison.json").read_text())
    assert report["common_reference_count"] == 1
    scores = report["levels"]
    assert all(run["summary"]["gt_series"] == 2 for run in scores.values())
    assert scores["medium"]["summary"]["strict"]["accuracy"] == 1.0
    assert scores["xhigh"]["summary"]["series_recall"] == 0.5
    assert scores["xhigh"]["papers"][PAPERS[1]]["matched"] == 0
    assert not scores["xhigh"]["figures"][1]["readable"]
    assert "Paired grid MAPE" in (out / "comparison.md").read_text()
    assert len(list((out / "predictions").glob("*/*/Fig1_vlm.json"))) == 6
    calls.clear()
    main(args)
    assert not calls
    monkeypatch.setenv("A_LIME_VLM_NUM_PREDICT", "12000")
    main(args)
    assert {level for level, _, _ in calls} == set(LEVELS)
    assert all(options["num_predict"] == 12000 for _, _, options in calls)
