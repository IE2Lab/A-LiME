import json
from unittest.mock import Mock

import openpyxl
import pytest
from PIL import Image, ImageDraw

from benchmarks.source_data import score
from benchmarks.source_data.fidelity import fidelity
from libs.figure import calibrated_trace, vlm_digitizer
from libs.figure.cycling_axes import attribute_capacity
from libs.figure.source_workbook import parse_rows
from libs.supplementary.extraction import extract_documents
from libs.supplementary.manifest import checksum


def test_parse_adjacent_panels_labels_units_and_stacked_rows():
    rows = [["Fig.5a", None, None, "Fig.5b"], [None, "LFP", None, None],
            ["Cycle", "Capacity (mAh/g)", "Coulombic efficiency (%)", "Specific capacity", "Voltage"],
            [1, 144, 98, 0, 3.1], [2, 130, 99, 10, 3.2], ["Cycle", "Terminal Voltage-discharge (V)"],
            [1, 3.3], [2, 3.4]]
    curves = parse_rows(rows, sheet="Fig.5", file="sd.xlsx", figure=5, panel=None, supplementary=False)
    assert [(s.quantity, s.panel, s.label) for s in curves[:2]] == [
        ("specific_capacity", "a", "LFP"), ("coulombic_efficiency", "a", "LFP")]
    assert curves[0].points == [(1,144), (2,130)]
    assert [s.quantity for s in curves[2:]] == ["other"]


def test_x_and_y_axes_and_dimension_control_scoring():
    panel = {"x_quantity": "current_density", "y_label": "Capacity", "y_unit": "mAh"}
    raw = {"panels": {"a": panel}, "series": [{"panel": "a", "label": "A",
           "property_fom": ["specific_capacity"], "data_points": [{"x": 1, "y": 1000}, {"x": 2, "y": 1000}]}]}
    assert score.predictions_from_vlm_result(1, raw)[0].quantity == "other"
    panel["x_quantity"] = "cycle_number"
    g = parse_rows([["Cycle", "Capacity (Ah)"], [1,1], [2,1]], sheet="1a", file="f",
                   figure=1, panel="a", supplementary=False)
    assert score.score_paper(g,score.predictions_from_vlm_result(1,raw))["panels"][0]["matches"][0]["point_mae"] == 0
    panel["y_unit"] = "mAh/g"
    assert score.score_paper(g,score.predictions_from_vlm_result(1,raw))["n_matched"] == 0
    panel["y_unit"], panel["y_label"] = "V", "Terminal Voltage-discharge"
    assert score.predictions_from_vlm_result(1,raw)[0].quantity == "other"


def test_capacity_direction_and_basis_are_independent():
    result = {"panels": {"a": {"y_label": "Capacity", "y_unit": "mAh cm⁻²"}}, "series": [
        {"panel": "a", "label": "charge", "property_fom": ["specific_capacity"]},
        {"panel": "a", "label": "A", "property_fom": ["discharge_capacity"]}]}
    attribute_capacity(result)
    a, b = result["series"]
    assert (a["capacity_basis"], a["capacity_direction"], a["property_fom"]) == ("area","charge",["charge_capacity"])
    assert (b["capacity_basis"], b["capacity_direction"], b["property_fom"]) == ("area",None,["areal_capacity"])


def test_fidelity_catches_unseen_dip_uses_fixed_extent_and_keeps_gaps_visible():
    ref = [(x, 0 if x == 5 else 100) for x in range(11)]
    f = fidelity(ref, [(0,100),(10,100)], [0,10])["samples"]["all"]
    assert f["grid_mae"] > 0 and f["transition_mae"] > 0 and f["near_zero_mae"] == 100
    assert f["initial_abs"] == f["final_abs"] == 0
    half = fidelity(ref, [(5,0),(10,100)], [0,10])["samples"]["all"]
    assert half["initial_abs"] is None and half["grid_coverage"] == pytest.approx(51/101)
    dense = fidelity(ref, ref)["samples"]
    assert dense["6"]["points"] == 6 and dense["6"]["grid_mae"] == 0
    assert fidelity([(1,3),(1,4)],ref)["status"] == "insufficient_or_multivalued"


def test_inventory_retries_missing_legend_only(tmp_path, monkeypatch):
    from libs.figure import panel_inventory
    path = tmp_path / "Fig1.png"
    Image.new("RGB",(100,100),"white").save(path)
    items = [{"label": label, "axis": "left"} for label in ("A","B")]
    monkeypatch.setattr(panel_inventory, "inventory", lambda *args: {"a":{"region":(0,0,100,100),"series":items}})
    prompts = []
    def read(model,prompt,*args,**kw):
        label = ("A","B")[len(prompts)]
        prompts.append(prompt)
        return json.dumps({"panels":{"main":{"x_label":"Cycle number","y_label":"Capacity","y_unit":"mAh"}},
                           "series":[{"label":label,"panel":"main","data_points":[{"x":1,"y":13}]}]})
    monkeypatch.setattr(vlm_digitizer,"call_vlm",read)
    monkeypatch.setattr(vlm_digitizer,"_annotate_smiles",lambda *_:None)
    result = vlm_digitizer.digitize_figure_vlm(path,tmp_path,panel_inventory=True,recover_right_axis=False)
    assert [s["label"] for s in result["series"]] == ["A","B"]
    assert '"label": "B"' in prompts[1] and '"label": "A"' not in prompts[1]
    assert result["series"][1]["data_points"][0]["source"] == "vlm_estimate"


def test_calibrated_markers_keep_pixels_and_use_assigned_axis(tmp_path,monkeypatch):
    from matgd.graph.axis_split import AxisSplit
    from matgd.ocr.axis_ocr import AxisCalibration
    im = Image.new("RGB",(140,140),"white")
    d = ImageDraw.Draw(im)
    for i in range(10):
        d.ellipse((18+i*10,38+i*2,22+i*10,42+i*2),fill="red")
    path = tmp_path/"fig.png"
    im.save(path)
    xc = AxisCalibration("x",1,-10,[0,100],[10,110])
    left = AxisCalibration("y",-1,110,[100,0],[10,110])
    right = AxisCalibration("y",-.1,101,[100,90],[10,110])
    monkeypatch.setattr(calibrated_trace,"split_axes",lambda _:AxisSplit((10,10,120,120),None,None,1))
    monkeypatch.setattr(calibrated_trace,"calibrate_axes_with_ocr",lambda *args:(xc,left,[]))
    monkeypatch.setattr(calibrated_trace,"calibrate_y_ticks",lambda im,box,side: right if side=="right" else left)
    original = {"panels":{"main":{}}, "warnings":[],
                "panel_inventory":{"main":{"series":[{"label":"CE","axis":"right","color":"#ff0000","style":"marker"}]}},
                "series":[{"label":"CE","panel":"main","x_quantity":"cycle_number","y_axis":"right",
                           "data_points":[{"x":10,"y":97},{"x":100,"y":95.2}]}]}
    out = calibrated_trace.trace_figure(path,original,tmp_path)
    pts = out["series"][0]["data_points"]
    assert len(pts) == 10 and pts[0]["y"] == pytest.approx(97)
    assert pts[0]["source"] == "marker_center" and pts[0]["pixel"] == [20,40]
    assert (tmp_path/out["overlay"]).is_file() and len(original["series"][0]["data_points"]) == 2


def test_verified_workbook_ingestion_and_benchmark_isolation(tmp_path):
    p = tmp_path / "source.xlsx"
    w = openpyxl.Workbook()
    w.active.title = "Fig.4a"
    for row in [["Cycle","Discharge capacity (mAh/g)"], [1,145], [None,None], [3,136]]:
        w.active.append(row)
    w.save(p)
    doi = "10.1038/example"
    asset = {"id":"book","eligible":True,"status":"downloaded","parent_doi":doi,"format":"xlsx","role":"source_data",
             "path":p.name,"sha256":checksum(p),"bytes":p.stat().st_size}
    manifest = tmp_path/"manifest.json"
    manifest.write_text(json.dumps({"doi":doi,"assets":[asset]}))
    opts = {"prepare_pdf":Mock(side_effect=AssertionError),"extract_pdf":Mock(side_effect=AssertionError),
            "options":{"sources":["figures"]}}
    summary,docs = extract_documents(doi,{"manifest_path":str(manifest)},**opts)
    assert summary["status"] == "complete"
    series = docs[0]["graph_digitization"]["Figure4"]["series"][0]
    assert [pt["row"] for pt in series["data_points"]] == [2,4]
    assert series["source_cells"]["columns"] == (1,2) and series["capacity_basis"] == "mass"
    assert score.predictions_from_extracted_data(docs[0]) == []
    again,_ = extract_documents(doi,{"manifest_path":str(manifest)},**opts)
    assert again["assets"][0]["reused"]


def test_compare_requires_identical_panel_inputs_and_uses_every_paper(tmp_path):
    from benchmarks.source_data.__main__ import main
    data = tmp_path / "data"
    paper = data / "10.1038_example"
    paper.mkdir(parents=True)
    workbook = openpyxl.Workbook()
    workbook.active.title = "Fig.1a"
    for row in [["Cycle", "Specific capacity (mAh/g)"], [1,120], [2,119]]:
        workbook.active.append(row)
    workbook.save(paper / "source.xlsx")
    (paper / "article.json").write_text(json.dumps({"doi":"10.1038/example","status":"tabular",
        "figures_with_data":[1],"figures":[{"number":1,"file":"Fig1.png"}], "source_data_files":["source.xlsx"]}))
    args = ["--data-dir",str(data),"--results-dir",str(tmp_path / "results"),"compare",
            "--papers","10.1038/example","--vlm-model","model"]
    with pytest.raises(SystemExit,match="Missing model"):
        main(args)
    prediction = {"panels":{"a":{"x_quantity":"cycle_number","y_unit":"mAh/g"}},"series":[{
        "panel":"a","label":"A","property_fom":["specific_capacity"],"data_points":[{"x":1,"y":120},{"x":2,"y":119}]}]}
    for suffix in ("", "_panel","_calibrated"):
        route = paper / "pred" / ("model"+suffix)
        route.mkdir(parents=True)
        (route / "Fig1_vlm.json").write_text(json.dumps(prediction))
    with pytest.raises(SystemExit,match="Stale calibration"):
        main(args)
    prediction["panel_sha256"] = checksum(paper / "pred/model_panel/Fig1_vlm.json")
    (paper/"pred/model_calibrated/Fig1_vlm.json").write_text(json.dumps(prediction))
    main(args)
    report = json.loads((tmp_path/"results/model_comparison/comparison.json").read_text())
    assert report["common_reference_count"] == 1
    assert all(s["strict"]["tp"] == 1 for s in report["routes"].values())


@pytest.mark.parametrize("panel, crop", [
    ("main", None),
    # 200x200 box widened by 15% left/right, 3% top, 12% bottom for axis text.
    ("a", (70, 94, 330, 324)),
])
def test_undivided_figure_is_read_whole(tmp_path, monkeypatch, panel, crop):
    # A "main" box is usually just the plot frame; cropping to it would cut
    # off tick labels and axis titles. Lettered panels are cropped with a margin.
    from libs.figure import panel_inventory
    path = tmp_path / "Fig1.png"
    Image.new("RGB", (400, 400), "white").save(path)
    items = [{"label": "A", "axis": "left"}]
    monkeypatch.setattr(panel_inventory, "inventory",
                        lambda *args: {panel: {"region": (100, 100, 300, 300), "series": items}})
    regions = []
    real_encode = vlm_digitizer.encode_image_b64
    def encode(image_path, max_image_side=1600, region=None):
        regions.append(region)
        return real_encode(image_path, max_image_side=max_image_side, region=region)
    monkeypatch.setattr(vlm_digitizer, "encode_image_b64", encode)
    monkeypatch.setattr(vlm_digitizer, "call_vlm", lambda *a, **k: json.dumps(
        {"panels": {panel: {"x_label": "Cycle number"}},
         "series": [{"label": "A", "panel": panel, "data_points": [{"x": 1, "y": 2}]}]}))
    monkeypatch.setattr(vlm_digitizer, "_annotate_smiles", lambda *_: None)
    result = vlm_digitizer.digitize_figure_vlm(path, tmp_path, panel_inventory=True, recover_right_axis=False)
    assert result["series"][0]["data_points"]
    assert regions == [crop]
    if crop:
        assert result["panel_inventory"][panel]["region"] == (100, 100, 300, 300)


def test_single_plot_requested_as_panel_a_keeps_its_series(tmp_path, monkeypatch):
    # Supplementary Fig. 50 of 10.1038/s41467-025-64278-1: one plot, no panel
    # letters, and an empty panel inventory. The classifier asks for panel "a",
    # the model answers for "main", and every series used to be dropped.
    from libs.figure import panel_inventory, panels
    path = tmp_path / "Figure50.png"
    Image.new("RGB", (400, 200), "white").save(path)
    monkeypatch.setattr(panel_inventory, "inventory", lambda *args: {})
    monkeypatch.setattr(panels, "locate_panels", lambda *args: {})
    monkeypatch.setattr(vlm_digitizer, "call_vlm", lambda *a, **k: json.dumps(
        {"panels": {"main": {"x_label": "Cycle number", "y2_label": "CE (%)"}},
         "series": [{"label": "CE", "panel": "main", "y_axis": "right",
                     "data_points": [{"x": 1, "y": 95.0}, {"x": 800, "y": 99.8}]}]}))
    monkeypatch.setattr(vlm_digitizer, "_annotate_smiles", lambda *_: None)
    result = vlm_digitizer.digitize_figure_vlm(path, tmp_path, panel_inventory=True, recover_right_axis=False,
                                               target_panels=["a"])
    assert [s["label"] for s in result["series"]] == ["CE"]
    assert result["series"][0]["panel"] == "a" and list(result["panels"]) == ["a"]
    assert not any("incomplete after retry" in w for w in result["warnings"])
