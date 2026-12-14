"""Unit tests for the Source-Data benchmark (no network, no model)."""

import io
import json
from dataclasses import replace

import openpyxl
import pytest

from benchmarks.source_data import collect as C
from benchmarks.source_data import parse as P
from benchmarks.source_data import score as S


# ── Workbook parsing ─────────────────────────────────────────────────────

def _workbook(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cycling(n, start, end):
    return [start + (end - start) * i / (n - 1) for i in range(n)]


class TestParseSheetName:
    @pytest.mark.parametrize("name, expected", [
        ("Figure 4g", (4, "g", False)),
        ("Fig.6e", (6, "e", False)),
        ("Fig 4", (4, None, False)),
        ("Fig. 2 (b)", (2, "b", False)),
        ("Supplementary Figure 20", (20, None, True)),
        ("Supplementary Fig. 3a", (3, "a", True)),
        ("FigureS14", (14, None, True)),
        ("Fig. S3", (3, None, True)),
        ("FigS3b", (3, "b", True)),
        ("Figs. 3", (3, None, False)),
        ("Source Data Fig. 3", (3, None, False)),
        ("b", (None, "b", False)),
        ("Supplementary Table 4", (None, None, False)),
        ("Raw data", (None, None, False)),
    ])
    def test_names(self, name, expected):
        assert P.parse_sheet_name(name) == expected


class TestParseRows:
    def test_two_blocks_side_by_side_with_text_cells_and_title_row(self):
        # The Figure 4h layout: title row mentions "cycle", numbers are text,
        # two blocks share one header row, each with its own label.
        rows = [["Long-cycle performances of LMBs at 60°C under 0.5C"], [], [],
                ["Cycle Number", "Discharge Capacity", "Coulombic Efficiency", None, None,
                 "Cycle Number", "Discharge Capacity", "Coulombic Efficiency"],
                [None, "mAh/g", "%", None, None, None, "mAh/g", "%"],
                [None, "GF-PPZ-16(0.5C)", "GF-PPZ-16(0.5C)", None, None, None, "GF-PEO-16(0.5C)", "GF-PEO-16(0.5C)"]]
        for i in range(1, 6):
            rows.append([str(i), str(160 - i), "99.5", None, None, str(i) if i <= 3 else None,
                         str(130 - i) if i <= 3 else None, "98.0" if i <= 3 else None])
        series = P.parse_rows(rows, sheet="Figure 4h", file="sd.xlsx", figure=4, panel="h", supplementary=False)
        got = {(s.label, s.quantity): s for s in series}
        assert set(got) == {("GF-PPZ-16(0.5C)", "discharge_capacity"), ("GF-PPZ-16(0.5C)", "coulombic_efficiency"),
                            ("GF-PEO-16(0.5C)", "discharge_capacity"), ("GF-PEO-16(0.5C)", "coulombic_efficiency")}
        assert got[("GF-PPZ-16(0.5C)", "discharge_capacity")].points == [(1, 159), (2, 158), (3, 157), (4, 156), (5, 155)]
        assert got[("GF-PEO-16(0.5C)", "discharge_capacity")].points == [(1, 129), (2, 128), (3, 127)]
        assert got[("GF-PPZ-16(0.5C)", "discharge_capacity")].unit == "mAh/g"
        assert got[("GF-PPZ-16(0.5C)", "coulombic_efficiency")].unit == "%"
        assert all(s.panel == "h" and s.figure == 4 for s in series)

    def test_single_label_applies_to_the_whole_block(self):
        # Figure 4d: the label sits over the charge column only.
        rows = [["Capacity performance"], [],
                ["Cycle Number", "Discharge Capacity", "Charge Capacity"],
                [None, "mAh/g", "mAh/g"],
                [None, None, "GF-PPZ-16"],
                [1, 151.5, 150.5], [2, 152.0, 151.0]]
        series = P.parse_rows(rows, sheet="Figure 4d", file="f", figure=4, panel="d", supplementary=False)
        assert [s.label for s in series] == ["GF-PPZ-16", "GF-PPZ-16"]
        assert [s.quantity for s in series] == ["discharge_capacity", "charge_capacity"]

    def test_no_label_row_falls_back_to_title(self):
        rows = [["Rate performance of LFP/GF-PPZ-16/Li cell"], [], [],
                ["Cycle Number", "Charge capacity", "Discharge capacity"],
                [None, "mAh/g", "mAh/g"],
                [1, 161.0, 160.3], [2, 160.9, 160.1]]
        series = P.parse_rows(rows, sheet="Figure 4f", file="f", figure=4, panel="f", supplementary=False)
        assert len(series) == 2 and all(s.label is None for s in series)
        assert series[0].title.startswith("Rate performance")

    def test_panel_markers_above_side_by_side_blocks(self):
        rows = [["Supplementary Figure 20. Capacity performance ..."], [],
                ["(a). GF-PPZ-24", None, None, None, None, "(b). GF-PPZ-40"],
                ["Cycle Number", "Charge capacity", "Discharge capacity", None, None,
                 "Cycle Number", "Charge capacity", "Discharge capacity"],
                [None, "mAh/g", "mAh/g", None, None, None, "mAh/g", "mAh/g"],
                [1, 113.0, 120.4, None, None, 1, 75.0, 100.5], [2, 114.0, 121.0, None, None, 2, 76.0, 101.0]]
        series = P.parse_rows(rows, sheet="Supplementary Figure 20", file="f", figure=20, panel=None, supplementary=True)
        assert [(s.panel, s.title) for s in series] == [("a", "GF-PPZ-24"), ("a", "GF-PPZ-24"),
                                                        ("b", "GF-PPZ-40"), ("b", "GF-PPZ-40")]

    def test_other_x_column_ends_the_block(self):
        rows = [["Cycle Number", "Discharge Capacity", "Time", "Voltage"],
                [None, "mAh/g", "h", "V"],
                [1, 150.0, 0.0, 3.2], [2, 149.0, 0.5, 3.3]]
        series = P.parse_rows(rows, sheet="Fig 2a", file="f", figure=2, panel="a", supplementary=False)
        assert [s.y_name for s in series] == ["Discharge Capacity"]

    def test_merged_header_spans_samples_named_above_it(self):
        # Fig. 5e of 10.1038/s41467-026-78701-8: one "Discharge capacity"
        # cell over three samples named in the row above the header.
        # Rows are padded to the sheet width, as openpyxl returns them.
        rows = [[None] * 5, [None, None, "BE", "EF51", "SEF541"],
                [None, "Number of cycles", "Discharge capacity (mAh g-1)", None, None],
                [None, 1, 202.6, 204.5, 204.0], [None, 2, 202.7, 204.5, 203.7]]
        series = P.parse_rows(rows, sheet="Fig. 5e", file="f", figure=5, panel="e", supplementary=False)
        assert [(s.label, s.quantity, s.source_columns) for s in series] == [
            ("BE", "discharge_capacity", (2, 3)), ("EF51", "discharge_capacity", (2, 4)),
            ("SEF541", "discharge_capacity", (2, 5))]
        assert len({s.unit for s in series}) == 1 and series[0].unit

    def test_blank_header_column_needs_its_own_label(self):
        # Figure 5e of 10.1038/s41467-026-74094-w: "Specific capacity" spans
        # a charge column and a discharge column labelled underneath. An
        # unlabelled blank-headed column is a helper column, not a series.
        rows = [["Cycle number", "Coulombic efficiency", "Specific capacity", None, None, "Other"],
                [None, "%", "mAh/g", None, None, None],
                [None, "LE%", None, "discharge", None, None],
                [1, 93.0, 176.4, 164.0, 1.0, 5], [2, 96.3, 171.3, 164.9, 2.0, 6]]
        series = P.parse_rows(rows, sheet="Figure 5", file="f", figure=5, panel="e", supplementary=False)
        assert [s.source_columns for s in series] == [(1, 2), (1, 3), (1, 4), (1, 6)]
        merged = series[2]
        assert (merged.y_name, merged.unit, merged.quantity) == ("Specific capacity", "mAh/g", "discharge_capacity")

    def test_capacity_axis_of_a_voltage_profile_is_not_a_cycling_series(self):
        # 10.1038/s41467-026-74094-w: the first-cycle profile's
        # "Specific capacity | Voltage" pair sits right after the cycling block.
        rows = [["Cycle number", "Coulombic efficiency", "Specific capacity", "Specific capacity", "Voltage"],
                [None, "%", "mAh/g", "mAh/g", "V"],
                [1, 95.3, 156.3, 0.0, 2.73], [2, 99.3, 157.2, 1.18, 3.45], [3, 98.9, 157.3, 2.36, 3.57]]
        series = P.parse_rows(rows, sheet="Figure 5", file="f", figure=5, panel="e", supplementary=False)
        assert [s.source_columns for s in series] == [(1, 2), (1, 3)]
        # A cycling column that happens to precede a voltage column stays.
        for row, value in zip(rows[2:], (155.0, 154.0, 153.0)):
            row[3] = value
        series = P.parse_rows(rows, sheet="Figure 5", file="f", figure=5, panel="e", supplementary=False)
        assert [s.source_columns for s in series] == [(1, 2), (1, 3), (1, 4)]

    def test_unit_folded_into_header(self):
        rows = [["Cycle", "Capacity (mAh/g)", "Coulombic efficiency / %"],
                [1, 150.0, 99.1], [2, 149.0, 99.5]]
        series = P.parse_rows(rows, sheet="a", file="f", figure=3, panel="a", supplementary=False)
        assert [(s.quantity, s.unit) for s in series] == [("specific_capacity", "mAh/g"), ("coulombic_efficiency", "%")]

    def test_workbook_roundtrip_and_empty_sheets(self):
        blob = _workbook({
            "Figure 3b": [["Cycle Number", "Discharge Capacity"], [None, "mAh/g"], [None, "A"], [1, 100], [2, 99]],
            "Fig.6e": [],  # an embedded-object sheet reads as empty
            "Supplementary Table 1": [["Cycle Number", "Discharge Capacity"], [1, 5], [2, 6]],
        })
        series = P.parse_workbook_bytes(blob, "41467_2023_1_MOESM6_ESM.xlsx")
        assert [(s.figure, s.panel, s.label) for s in series] == [(3, "b", "A")]

    def test_figure_number_from_file_name_when_sheets_are_panels(self):
        blob = _workbook({"a": [["Cycle Number", "Discharge Capacity"], [1, 100], [2, 99]]})
        series = P.parse_workbook_bytes(blob, "Source Data Fig. 5.xlsx")
        assert (series[0].figure, series[0].panel) == (5, "a")


# ── Scoring ──────────────────────────────────────────────────────────────

def _gt(label, quantity, xs, ys, figure=4, panel="g"):
    return P.GTSeries(figure=figure, panel=panel, supplementary=False, sheet="s", file="f",
                      y_name=quantity, quantity=quantity, label=label, points=list(zip(xs, ys)))


def _pred(label, foms, xs, ys, figure=4, panel="g"):
    return S.PredSeries(figure=figure, panel=panel, label=label, quantity=S._series_quantity(foms, ys),
                        property_fom=foms, points=list(zip(xs, ys)),
                        multi_fom=len({S.quantity_class(f) for f in foms} - {"other"}) > 1)


class TestCompare:
    def test_perfect_sparse_prediction_has_zero_error(self):
        gt = _gt("A", "discharge_capacity", range(1, 501), _cycling(500, 160, 120))
        pred = _pred("A", ["discharge_capacity"], [1, 100, 250, 500], [160, 152.07, 140.05, 120])
        m = S.compare(gt, pred)
        assert m["point_mape"] < 0.05 and m["nmae"] < 0.01
        assert m["x_coverage"] == pytest.approx(1.0)
        assert m["retention_err_pp"] < 0.1
        assert m["cycles_pred"] == 500 and m["n_gt"] == 500 and m["n_pred"] == 4

    def test_final_value_is_compared_at_the_predictions_last_x(self):
        # Source Data runs to cycle 1007 while the plotted axis ends at 1000.
        gt = _gt("A", "discharge_capacity", range(1, 1008), [160] * 1000 + [50] * 7)
        pred = _pred("A", ["discharge_capacity"], [1, 500, 1000], [160, 160, 160])
        m = S.compare(gt, pred)
        assert m["final_gt"] == 160 and m["final_err_pct"] == 0
        assert m["x_coverage"] == pytest.approx(999 / 1006)

    def test_all_zero_curve_has_no_mape_but_a_nmae(self):
        gt = _gt("LE", "discharge_capacity", range(1, 51), [0.0] * 50)
        pred = _pred("LE", ["discharge_capacity"], [1, 25, 50], [0, 0, 0])
        m = S.compare(gt, pred)
        assert m["point_mape"] is None and m["nmae"] == 0

    def test_misread_axis_is_a_large_error(self):
        gt = _gt("A", "discharge_capacity", range(1, 501), _cycling(500, 124, 116))
        pred = _pred("A", ["discharge_capacity"], [1, 250, 500], [190, 188, 185])
        assert S.compare(gt, pred)["point_mape"] > 50


class TestMatching:
    def test_capacity_and_efficiency_curves_do_not_cross_match(self):
        gts = [_gt("A", "discharge_capacity", range(1, 101), [150] * 100),
               _gt("A", "coulombic_efficiency", range(1, 101), [99.5] * 100)]
        preds = [_pred("A", ["discharge_capacity"], [1, 50, 100], [150, 150, 150]),
                 _pred("A", ["coulombic_efficiency"], [1, 50, 100], [99.4, 99.5, 99.6])]
        matches, miss_gt, miss_pred = S.match_panel(gts, preds)
        assert len(matches) == 2 and not miss_gt and not miss_pred
        assert {m["quantity_class"] for m in matches} == {"capacity", "efficiency"}

    def test_collapsed_dual_axis_series_matches_capacity_only(self):
        # The digitizer's habit: one series per legend entry carrying both
        # y quantities, with capacity numbers as its points.
        gts = [_gt("A", "discharge_capacity", range(1, 101), [150] * 100),
               _gt("A", "coulombic_efficiency", range(1, 101), [99.5] * 100)]
        preds = [_pred("A", ["discharge_capacity", "coulombic_efficiency"], [1, 50, 100], [150, 150, 150])]
        matches, miss_gt, miss_pred = S.match_panel(gts, preds)
        assert len(matches) == 1 and matches[0]["quantity_class"] == "capacity"
        assert matches[0]["pred"]["multi_fom"] is True
        assert [g.quantity for g in miss_gt] == ["coulombic_efficiency"]

    def test_labels_break_ties_between_similar_curves(self):
        gts = [_gt("PP-PPZ-16", "discharge_capacity", range(1, 101), [140] * 100),
               _gt("GF-PPZ-16", "discharge_capacity", range(1, 101), [142] * 100)]
        preds = [_pred("GF-PPZ-16", ["discharge_capacity"], [1, 100], [141, 141]),
                 _pred("PP-PPZ-16", ["discharge_capacity"], [1, 100], [141, 141])]
        matches, _, _ = S.match_panel(gts, preds)
        assert all(m["label_match"] == "exact" for m in matches)

    def test_garbage_prediction_is_left_unmatched(self):
        gts = [_gt(None, "discharge_capacity", range(1, 46), [150] * 45)]
        preds = [_pred("Charge", ["specific_capacity"], [1, 2, 3, 4, 5], [30, 32, 35, 38, 40])]
        matches, miss_gt, miss_pred = S.match_panel(gts, preds)
        assert not matches and len(miss_gt) == 1 and len(miss_pred) == 1


class TestMergeFragments:
    def test_same_label_same_panel_becomes_one_curve(self):
        preds = [_pred("Discharge", ["specific_capacity"], [1, 2, 3], [150, 150, 150], panel="d"),
                 _pred("Charge", ["specific_capacity"], [1, 2, 3], [151, 151, 151], panel="d"),
                 _pred("Discharge", ["specific_capacity"], [3, 4, 5], [149, 130, 130], panel="d"),
                 _pred("Discharge", ["specific_capacity"], [1, 2], [1, 1], panel="e"),
                 _pred(None, ["specific_capacity"], [1, 2], [1, 1], panel="d"),
                 _pred(None, ["specific_capacity"], [3, 4], [1, 1], panel="d")]
        merged = S.merge_fragments(preds)
        assert [(p.label, p.panel, p.fragments, len(p.points)) for p in merged] == [
            ("Discharge", "d", 2, 5), ("Charge", "d", 1, 3), ("Discharge", "e", 1, 2),
            (None, "d", 1, 2), (None, "d", 1, 2)]
        assert merged[0].points == [(1, 150), (2, 150), (3, 150), (4, 130), (5, 130)]  # first x wins
        assert preds[0].points == [(1, 150), (2, 150), (3, 150)]  # inputs untouched

    def test_fragments_count_as_one_prediction_when_scoring(self):
        gts = [_gt(None, "discharge_capacity", range(1, 46), [150] * 45, panel="d")]
        preds = [_pred("Discharge", ["specific_capacity"], [5 * k + 1, 5 * k + 5], [150, 150], panel="d")
                 for k in range(9)]
        result = S.score_paper(gts, preds)
        assert result["n_pred_series_in_gt_panels"] == 1 and result["n_matched"] == 1
        assert result["n_pred_fragments_merged"] == 8
        assert result["panels"][0]["matches"][0]["x_coverage"] == pytest.approx(1.0)
        assert "(×9)" in S.render_paper(result)


class TestStrictMetrics:
    def test_bad_read_with_exact_label_is_a_miss_and_spurious(self):
        gts = [_gt("GF-LE", "discharge_capacity", range(1, 51), [0.0] * 50)]
        preds = [_pred("GF-LE", ["discharge_capacity"], [1, 25, 50], [190, 190, 190])]
        matches, miss_gt, miss_pred, rejected = S.match_panel_detailed(gts, preds)
        assert not matches and len(miss_gt) == 1 and len(miss_pred) == 1 and rejected

    def test_is_correct_uses_tolerance_and_coverage(self):
        base = {"point_mape": 4.0, "nmae": 0.02, "x_coverage": 0.95}
        assert S.is_correct(base)
        assert not S.is_correct({**base, "point_mape": 5.1})
        assert S.is_correct({**base, "point_mape": 5.1}, tolerance_pct=10)
        assert not S.is_correct({**base, "x_coverage": 0.5})
        # Zero-valued ground truth has no MAPE; the normalised error decides.
        assert S.is_correct({"point_mape": None, "nmae": 0.0, "x_coverage": 1.0})
        assert not S.is_correct({"point_mape": None, "nmae": 0.2, "x_coverage": 1.0})

    def test_strict_counts(self):
        ms = [{"point_mape": 1.0, "nmae": 0.01, "x_coverage": 1.0},
              {"point_mape": 20.0, "nmae": 0.2, "x_coverage": 1.0},   # matched but wrong
              {"point_mape": 1.0, "nmae": 0.01, "x_coverage": 0.3}]   # matched but a fragment
        st = S.strict_counts(ms, n_gt=5, n_pred=4, tolerance_pct=5, min_coverage=0.8)
        assert (st["tp"], st["fp"], st["fn"]) == (1, 3, 4)
        assert st["precision"] == 0.25 and st["recall"] == 0.2
        assert st["f1"] == pytest.approx(2 * 0.25 * 0.2 / 0.45)
        assert st["accuracy"] == pytest.approx(1 / 8)
        assert st["accuracy_among_matched"] == pytest.approx(1 / 3)
        empty = S.strict_counts([], 0, 0, 5, 0.8)
        assert empty["precision"] is None and empty["accuracy"] is None

    def test_summary_carries_strict_metrics_per_quantity(self):
        gts = [_gt("A", "discharge_capacity", range(1, 101), _cycling(100, 150, 120)),
               _gt("A", "coulombic_efficiency", range(1, 101), [99.5] * 100),
               _gt("B", "discharge_capacity", range(1, 101), _cycling(100, 140, 110))]
        preds = [_pred("A", ["discharge_capacity"], [1, 50, 100], [150, 135.15, 120]),   # correct
                 _pred("A", ["coulombic_efficiency"], [1, 10], [99.5, 99.5]),          # right values, 9% coverage
                 _pred("B", ["discharge_capacity"], [1, 50, 100], [152, 137.15, 122])]  # plausible, ~9% off
        summary = S.summarize([S.score_paper(gts, preds)], tolerance_pct=5, min_coverage=0.8)
        st = summary["strict"]
        assert (st["tp"], st["fp"], st["fn"]) == (1, 2, 2)
        assert summary["by_quantity"]["capacity"]["strict"]["tp"] == 1
        assert summary["by_quantity"]["capacity"]["strict"]["recall"] == 0.5
        assert summary["by_quantity"]["efficiency"]["strict"] == {
            "tp": 0, "fp": 1, "fn": 1, "precision": 0.0, "recall": 0.0, "f1": 0.0,
            "accuracy": 0.0, "accuracy_among_matched": 0.0}
        text = S.render_summary(summary)
        assert "strict (correct within 5% MAPE" in text and "accuracy 20%" in text
        # A looser tolerance flips curve B without re-matching; the CE fragment still fails coverage.
        loose = S.summarize([S.score_paper(gts, preds)], tolerance_pct=15, min_coverage=0.8)
        assert loose["strict"]["tp"] == 2
        assert summary["by_property"]["discharge_capacity"]["tp"] == 1
        assert loose["by_property"]["discharge_capacity"]["tp"] == 2
        assert loose["by_property"]["coulombic_efficiency"]["tp"] == 0

    def test_property_metrics_pool_counts_and_credit_a_generic_capacity_name(self):
        xs = [1, 100]
        gts = [_gt("A", "discharge_capacity", xs, [150, 150]),
               _gt("B", "charge_capacity", xs, [200, 200]),
               _gt("A", "coulombic_efficiency", xs, [99, 99])]
        preds = [_pred("A", ["discharge_capacity", "coulombic_efficiency"], xs, [150, 150]),
                 _pred("B", ["specific_capacity"], xs, [200, 200]),
                 _pred("C", ["capacity_retention"], xs, [80, 80])]
        second = S.score_paper([_gt("D", "discharge_capacity", xs, [160, 160])], [])
        summary = S.summarize([S.score_paper(gts, preds), second])
        rows = summary["by_property"]
        assert summary["strict"]["tp"] == 2
        assert rows["discharge_capacity"]["tp"] == rows["discharge_capacity"]["fn"] == 1
        # "specific capacity" names no direction, so it is the charge curve it was paired with.
        assert rows["charge_capacity"] == dict(tp=1, fp=0, fn=0, precision=1.0, recall=1.0, f1=1.0)
        assert rows["specific_capacity"]["fp"] == 0
        assert rows["coulombic_efficiency"]["fn"] == rows["capacity_retention"]["fp"] == 1
        assert summary["property_micro"] == dict(tp=2, fp=1, fn=2, precision=2/3, recall=1/2, f1=4/7)
        assert "| Micro-average | 4 | 3 | 2 | 1 | 2 | 66.7% | 50.0% | 57.1% |" in S.render_summary(summary)

    def test_direction_or_basis_conflicts_stay_wrong_labels(self):
        xs = [1, 100]
        gts = [_gt("A", "charge_capacity", xs, [150, 150]),
               replace(_gt("B", "discharge_capacity", xs, [2, 2]), unit="mAh"),
               replace(_gt("C", "specific_capacity", xs, [140, 140]), unit="mAh g-1")]
        preds = [_pred("A", ["discharge_capacity"], xs, [150, 150]),
                 _pred("B", ["specific_capacity"], xs, [2, 2]),              # no unit: "specific" means per gram
                 _pred("C", ["discharge_capacity"], xs, [140, 140])]
        summary = S.summarize([S.score_paper(gts, preds)])
        rows = summary["by_property"]
        assert summary["strict"]["tp"] == 3
        assert rows["charge_capacity"]["fn"] == 1                         # discharge is not charge
        assert rows["specific_capacity"]["fp"] == 1                       # per gram vs an absolute mAh column
        assert rows["specific_capacity"]["tp"] == 1                       # generic reference, directional name
        assert rows["discharge_capacity"] == dict(tp=0, fp=1, fn=1, precision=0.0, recall=0.0, f1=0.0)
        assert S._same_property("discharge_capacity", "capacity", "mAh/g", "mAh g⁻¹")
        assert not S._same_property("discharge_capacity", "capacity", "mAh g-1", "mAh cm-2")
        assert S._same_property("discharge_capacity", "specific_capacity", "mAh", "mAh")   # units decide
        assert not S._same_property("areal_capacity", "capacity")

    def test_ambiguous_and_undeclared_properties_stay_in_precision_denominator(self):
        xs = [1, 100]
        gts = [_gt("A", "discharge_capacity", xs, [150, 150]),
               _gt("B", "coulombic_efficiency", xs, [99, 99])]
        preds = [_pred("A", ["charge_capacity", "discharge_capacity"], xs, [150, 150]),
                 _pred("B", [], xs, [99, 99])]
        summary = S.summarize([S.score_paper(gts, preds)])
        assert summary["by_property"]["unresolved"]["fp"] == 2
        assert summary["by_property"]["charge_capacity"]["f1"] is None
        assert summary["property_micro"] == dict(tp=0, fp=2, fn=2, precision=0, recall=0, f1=0)
        assert S.summarize([])["property_micro"]["f1"] is None


class TestScorePaper:
    def _paper(self):
        gts = [_gt("A", "discharge_capacity", range(1, 101), [150] * 100, panel="g"),
               _gt("A", "coulombic_efficiency", range(1, 101), [99.5] * 100, panel="g"),
               _gt(None, "discharge_capacity", range(1, 81), [142] * 80, figure=6, panel="b")]
        preds = [_pred("A", ["discharge_capacity", "coulombic_efficiency"], [1, 100], [150, 150], panel="g"),
                 _pred("noise", ["discharge_capacity"], [1, 100], [20, 20], panel="g"),
                 _pred("pouch", ["discharge_capacity"], [1, 80], [142, 142], figure=6, panel="main")]
        return gts, preds

    def test_counts_recall_precision_and_single_panel_main_alias(self):
        gts, preds = self._paper()
        result = S.score_paper(gts, preds, doi="10.1038/x")
        assert result["n_gt_series"] == 3 and result["n_matched"] == 2
        assert result["n_pred_series_in_gt_panels"] == 3 and result["n_pred_multi_fom"] == 1
        assert result["figures_with_gt"] == [4, 6] and result["figures_predicted"] == [4, 6]
        summary = S.summarize([result])
        assert summary["series_recall"] == pytest.approx(2 / 3)
        assert summary["series_precision"] == pytest.approx(2 / 3)
        assert summary["by_quantity"]["efficiency"]["n"] == 0
        assert summary["all"]["within_5pct"] == 1.0
        text = S.render_summary(summary) + S.render_paper(result)
        assert "recall 67%" in text and "**missing**" in text and "spurious" in text
        assert "2 correct" in text and "| ✓ |" in text

    def test_figures_without_an_image_are_excluded_not_missed(self):
        gts = [_gt("A", "discharge_capacity", range(1, 11), [150] * 10, figure=4, panel="g"),
               _gt("B", "discharge_capacity", range(1, 11), [150] * 10, figure=5, panel="a")]
        preds = [_pred("A", ["discharge_capacity"], [1, 10], [150, 150], figure=4, panel="g")]
        r = S.score_paper(gts, preds, figures_available={4})
        assert r["n_gt_series"] == 1 and r["n_matched"] == 1
        assert r["figures_without_image"] == [5] and r["n_gt_series_no_image"] == 1
        # Without the restriction figure 5 is a plain miss.
        r = S.score_paper(gts, preds)
        assert r["n_gt_series"] == 2 and r["miss_reasons"]["figure_not_predicted"] == 1

    def test_unlettered_workbook_block_cannot_reuse_a_named_panels_prediction(self):
        xs = [1, 100]
        gts = [_gt("A", "discharge_capacity", xs, [150, 150], panel=panel) for panel in (None, "a")]
        preds = [_pred("A", ["discharge_capacity"], xs, [150, 150], panel="a")]
        summary = S.summarize([S.score_paper(gts, preds)])
        assert summary["by_property"]["discharge_capacity"] == dict(
            tp=1, fp=0, fn=1, precision=1.0, recall=0.5, f1=2/3)

    def test_non_cycling_predictions_do_not_count_as_spurious(self):
        gts = [_gt("A", "discharge_capacity", range(1, 11), [150] * 10, figure=4, panel=None)]
        preds = [_pred("A", ["discharge_capacity"], [1, 10], [150, 150], figure=4, panel="g"),
                 _pred("CV 1st", ["current"], [2.5, 4.2], [0.1, -0.1], figure=4, panel="e"),
                 _pred("DSC", ["other"], [-50, 50], [0, 1], figure=4, panel="b")]
        r = S.score_paper(gts, preds)
        assert r["n_pred_series_in_gt_panels"] == 1 and r["n_pred_other_quantity"] == 2
        assert S.summarize([r])["series_precision"] == 1.0

    def test_miss_reasons(self):
        gts = [_gt("A", "discharge_capacity", range(1, 11), [150] * 10, figure=4, panel="g"),
               _gt("A", "coulombic_efficiency", range(1, 11), [99.5] * 10, figure=4, panel="g"),
               _gt("B", "discharge_capacity", range(1, 11), [120] * 10, figure=4, panel="h"),
               _gt("C", "discharge_capacity", range(1, 11), [120] * 10, figure=4, panel="i"),
               _gt("D", "capacity_retention", range(1, 11), [90] * 10, figure=4, panel="i"),
               _gt("E", "discharge_capacity", range(1, 11), [120] * 10, figure=5, panel="a")]
        preds = [_pred("A", ["discharge_capacity", "coulombic_efficiency"], [1, 10], [150, 150], figure=4, panel="g"),
                 # Way off: a candidate, rejected even though the label is identical.
                 _pred("C", ["discharge_capacity"], [1, 10], [400, 400], figure=4, panel="i")]
        r = S.score_paper(gts, preds)
        assert r["n_matched"] == 1
        assert r["miss_reasons"] == {"figure_not_predicted": 1, "panel_not_predicted": 1,
                                     "dual_axis_collapsed": 1, "rejected_implausible": 1,
                                     "candidate_matched_elsewhere": 0, "no_prediction_of_that_kind": 1}
        text = S.render_summary(S.summarize([r])) + S.render_paper(r)
        assert "misses by cause" in text and "(rejected implausible)" in text

    def test_supplementary_and_unscored_quantities_are_ignored(self):
        gts = [_gt("A", "other", range(1, 11), [1] * 10),
               P.GTSeries(figure=20, panel="a", supplementary=True, sheet="s", file="f", y_name="Discharge Capacity",
                          quantity="discharge_capacity", points=[(1, 1), (2, 2)])]
        assert S.score_paper(gts, [])["n_gt_series"] == 0


class TestReviewedPanels:
    DOI = "10.1038/x"

    def _review(self, monkeypatch, entry):
        monkeypatch.setattr(S, "_reviewed_extents", lambda: {self.DOI: entry})

    def test_not_plotted_columns_are_neither_ground_truth_nor_misses(self, monkeypatch):
        # Two capacity columns per sample, one drawn (10.1038/s41467-026-74573-0).
        xs = range(1, 101)
        plotted = replace(_gt(None, "specific_capacity", xs, _cycling(100, 160, 140)), source_columns=(1, 2))
        twin = replace(_gt(None, "specific_capacity", xs, _cycling(100, 163, 143)), source_columns=(1, 3))
        preds = [_pred("A", ["specific_capacity"], [1, 50, 100], [160, 150.1, 140])]
        before = S.score_paper([plotted, twin], preds, doi=self.DOI)
        # The twin had a plausible reading; it lost it to the plotted column.
        assert (before["n_gt_series"], before["miss_reasons"]["candidate_matched_elsewhere"]) == (2, 1)
        assert before["miss_reasons"]["rejected_implausible"] == 0
        self._review(monkeypatch, {"sheets": {"s": {"y_columns": {"3": "not_plotted"}}}})
        r = S.score_paper([plotted, twin], preds, doi=self.DOI)
        assert (r["n_gt_series"], r["n_matched"], r["n_gt_series_not_plotted"]) == (1, 1, 1)
        assert tuple(r["panels"][0]["matches"][0]["gt"]["columns"]) == (1, 2)
        assert S.summarize([r])["gt_series_not_plotted"] == 1
        assert "1 unplotted workbook column(s)" in S.render_paper(r)

    def test_reviewed_labels_pair_each_prediction_with_its_own_sample(self, monkeypatch):
        # Fig. 5e of 10.1038/s41467-026-74573-0: an unlabelled workbook; the
        # model smoothed the failing cell into something closer to the
        # healthy one, so numbers alone swap the pair.
        xs = range(1, 101)
        healthy = replace(_gt(None, "specific_capacity", xs, _cycling(100, 108, 90)), source_columns=(1, 2))
        failing = replace(_gt(None, "specific_capacity", xs, [110 - (0 if x < 90 else 100) for x in xs]),
                          source_columns=(5, 6))
        preds = [_pred("Tri", ["specific_capacity"], [1, 50, 100], [110, 105, 70]),
                 _pred("PUDA", ["specific_capacity"], [1, 50, 100], [106, 99, 92])]
        pairs = lambda r: {m["pred"]["label"]: tuple(m["gt"]["columns"]) for m in r["panels"][0]["matches"]}
        assert pairs(S.score_paper([healthy, failing], preds, doi=self.DOI)) == {"PUDA": (1, 2), "Tri": (5, 6)}
        self._review(monkeypatch, {"sheets": {"s": {"labels": {"2": "Tri", "6": "PUDA"}}}})
        assert pairs(S.score_paper([healthy, failing], preds, doi=self.DOI)) == {"Tri": (1, 2), "PUDA": (5, 6)}

    def test_a_reviewer_can_score_a_column_the_parser_left_unscored(self, monkeypatch):
        g = replace(_gt("A", "other", range(1, 11), [150] * 10), source_columns=(1, 2))
        assert S.score_paper([g], [], doi=self.DOI)["n_gt_series"] == 0
        self._review(monkeypatch, {"sheets": {"s": {"y_columns": {"2": "discharge_capacity"}}}})
        assert S.score_paper([g], [], doi=self.DOI)["n_gt_series"] == 1

    def test_coverage_counts_only_the_plotted_x_range(self, monkeypatch):
        # The workbook runs to cycle 49; the axis stops at 33.
        gt = _gt("A", "discharge_capacity", range(1, 50), [150] * 49)
        pred = _pred("A", ["discharge_capacity"], [1, 33], [150, 150])
        assert S.compare(gt, pred)["x_coverage"] == pytest.approx(32 / 48)
        assert S.compare(gt, pred, visible=(0, 33))["x_coverage"] == 1.0
        # Limits that miss the curve entirely fall back to the workbook extent.
        assert S.compare(gt, pred, visible=(60, 80))["x_coverage"] == pytest.approx(32 / 48)
        assert not S.is_correct(S.score_paper([gt], [pred], doi=self.DOI)["panels"][0]["matches"][0])
        self._review(monkeypatch, {"x_limits": {"4g": [0, 33]}})
        assert S.is_correct(S.score_paper([gt], [pred], doi=self.DOI)["panels"][0]["matches"][0])

    def test_predictions_of_curves_missing_from_the_workbook_are_set_aside(self, monkeypatch):
        gts = [_gt("PVC", "discharge_capacity", range(1, 11), [150] * 10)]
        preds = [_pred("PVC", ["discharge_capacity"], [1, 10], [150, 150]),
                 _pred("LE", ["discharge_capacity"], [1, 10], [100, 100]),
                 _pred("LE", ["coulombic_efficiency"], [1, 10], [99, 99])]
        assert S.score_paper(gts, preds, doi=self.DOI)["n_pred_series_in_gt_panels"] == 3
        self._review(monkeypatch, {"absent": {"4g": {"series": [{"label": "LE", "family": "capacity"}]}}})
        r = S.score_paper(gts, preds, doi=self.DOI)
        assert (r["n_pred_series_in_gt_panels"], r["n_pred_without_reference"]) == (2, 1)
        summary = S.summarize([r])
        # The LE efficiency curve was not listed, so it stays spurious.
        assert summary["pred_series_without_reference"] == 1 and summary["series_precision"] == 0.5
        assert "LE (not in workbook; excluded)" in S.render_paper(r)


class TestGroundTruthCache:
    def test_cache_is_used_when_current_and_rebuilt_when_stale(self, tmp_path):
        import time
        paper = tmp_path / "10.1038_x"
        (paper / "source_data").mkdir(parents=True)
        wb = paper / "source_data" / "sd.xlsx"
        wb.write_bytes(_workbook({"Figure 2a": [["Cycle Number", "Discharge Capacity"], [1, 100], [2, 99]]}))
        (paper / "article.json").write_text(json.dumps({"doi": "10.1038/x", "source_data_files": ["source_data/sd.xlsx"]}))
        first = S.load_ground_truth(paper)
        assert [(s.figure, s.panel, s.points) for s in first] == [(2, "a", [(1, 100), (2, 99)])]
        cache = paper / "ground_truth.json"
        assert cache.exists()
        # A current cache is read back as-is, even if edited.
        edited = json.loads(cache.read_text())
        edited["series"][0]["label"] = "from-cache"
        cache.write_text(json.dumps(edited))
        assert S.load_ground_truth(paper)[0].label == "from-cache"
        # A cache from an older parser is ignored.
        stale = json.loads(cache.read_text())
        stale["parse_version"] = 0
        cache.write_text(json.dumps(stale))
        assert S.load_ground_truth(paper)[0].label is None
        # A newer workbook invalidates it.
        time.sleep(0.01)
        wb.write_bytes(_workbook({"Figure 3b": [["Cycle Number", "Discharge Capacity"], [1, 5], [2, 6]]}))
        import os
        os.utime(wb, None)
        assert [(s.figure, s.panel) for s in S.load_ground_truth(paper)] == [(3, "b")]


class TestPredictionLoaders:
    def test_vlm_result_and_pipeline_block_share_a_loader(self):
        result = {
            "panels": {"g": {"property_fom": ["discharge_capacity", "coulombic_efficiency"]}},
            "series": [
                {"label": "A", "panel": "g", "property_fom": ["discharge_capacity"],
                 "data_points": [{"x": 1, "y": 150}, {"x": 2, "y": 149}, {"x": "bad", "y": 1}]},
                {"label": "B", "panel": "G", "data_points": [{"x": 1, "y": 99.5}, {"x": 2, "y": 99.6}]},
                {"label": "empty", "panel": "g", "data_points": []},
            ],
        }
        preds = S.predictions_from_vlm_result(4, result)
        assert [(p.label, p.panel, p.quantity, p.multi_fom) for p in preds] == [
            ("A", "g", "capacity", False), ("B", "g", "efficiency", True)]
        preds = S.predictions_from_extracted_data({"graph_digitization": {"Figure4": result, "junk": 1}})
        assert [p.figure for p in preds] == [4, 4]

    def test_legacy_points_layout(self):
        preds = S.predictions_from_vlm_result(2, {"series": [{"label": "x", "points": [[1, 2], [3, 4]]}]})
        assert preds[0].points == [(1.0, 2.0), (3.0, 4.0)] and preds[0].panel is None


# ── Article page parsing ─────────────────────────────────────────────────

_HTML = """
<html><head><title>T</title></head><body><h1>Non-flammable electrolyte</h1>
<div class="c-article-section__content"><p>As shown in Fig. 4g, cycling was stable.</p>
<p>Unrelated paragraph.</p></div>
<section><h2>Methods</h2><p>Cells were assembled with 1 M LiTFSI electrolyte.</p><p>NMR was recorded.</p></section>
<figure><figcaption><b>Fig. 4: Fabrication and performance of LPE-based cells.</b>
<p>a Schematic. g Cycling performance.</p></figcaption>
<img src="//media.springernature.com/lw685/springer-static/image/art%3A10.1038%2Fs41467-023-40394-8/MediaObjects/41467_2023_40394_Fig4_HTML.png"></figure>
<figure><b>Fig. 5: Interfaces.</b><p>SEM images.</p><img src="//media.springernature.com/lw685/x/Fig5_HTML.png"></figure>
<section><h2>Source data</h2>
<a data-track-label="source data" href="https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41467-023-40394-8/MediaObjects/41467_2023_40394_MOESM6_ESM.xlsx">Source Data (download XLSX)</a>
<a href="/articles/s41467-023-40394-8#Sec18">Source data</a>
<a href="https://media.springernature.com/original/x/41467_2023_40394_MOESM1_ESM.pdf">Supplementary Information</a>
</section></body></html>
"""


class TestArticlePage:
    def test_figures_source_data_and_context(self):
        article = C.parse_article_html("10.1038/s41467-023-40394-8", "u", _HTML)
        assert article.title == "Non-flammable electrolyte"
        assert [(f.number, f.title[:6]) for f in article.figures] == [(4, "Fig. 4"), (5, "Fig. 5")]
        assert article.figures[0].image_url.startswith("https://media.springernature.com/full/")
        assert article.figures[0].caption == "a Schematic. g Cycling performance."
        assert article.source_data_urls == [
            "https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41467-023-40394-8/MediaObjects/41467_2023_40394_MOESM6_ESM.xlsx"]
        assert article.context == {"4": ["As shown in Fig. 4g, cycling was stable."]}
        assert article.methods == ["Cells were assembled with 1 M LiTFSI electrolyte."]

    def test_doi_helpers(self):
        assert C.nature_url("https://doi.org/10.1038/s41467-023-40394-8") == "https://www.nature.com/articles/s41467-023-40394-8"
        assert C.doi_slug("10.1038/s41467-023-40394-8") == "10.1038_s41467-023-40394-8"
        with pytest.raises(ValueError):
            C.nature_url("10.1002/advs.202201718")

    def test_collect_article_classifies_status(self, tmp_path, monkeypatch):
        class FakeSession:
            def __init__(self, workbook):
                self.workbook = workbook
                self.urls = []

            def get(self, url, **kw):
                self.urls.append(url)
                class R:
                    pass
                r = R()
                if url.endswith(".xlsx"):
                    r.content = self.workbook
                elif url.endswith(".png"):
                    r.content = b"png"
                else:
                    r.text = _HTML
                return r

        good = _workbook({"Figure 4g": [["Cycle Number", "Discharge Capacity"], [None, "mAh/g"], [None, "A"], [1, 100], [2, 99]]})
        session = FakeSession(good)
        record = C.collect_article("10.1038/s41467-023-40394-8", tmp_path, session=session)
        assert record["status"] == "tabular" and record["n_cycling_series"] == 1
        assert record["figures_with_data"] == [4]
        assert (tmp_path / "10.1038_s41467-023-40394-8" / "Fig4.png").read_bytes() == b"png"
        assert not (tmp_path / "10.1038_s41467-023-40394-8" / "Fig5.png").exists()  # no data for it
        assert (tmp_path / "10.1038_s41467-023-40394-8" / "source_data" / "41467_2023_40394_MOESM6_ESM.xlsx").exists()

        empty = _workbook({"Fig.6e": []})
        record = C.collect_article("10.1038/s41467-023-40394-8", tmp_path, session=FakeSession(empty), force=True)
        assert record["status"] == "no_tabular_sheets"

        # Cached on the second call without --force.
        again = C.collect_article("10.1038/s41467-023-40394-8", tmp_path, session=FakeSession(good))
        assert again["status"] == "no_tabular_sheets"


class TestExport:
    def _paper(self, tmp_path, with_preds=True):
        paper = tmp_path / "data" / "10.1038_s41467-026-00001-x"
        paper.mkdir(parents=True)
        (paper / "article.json").write_text(json.dumps({
            "doi": "10.1038/s41467-026-00001-x", "title": "A paper", "url": "https://www.nature.com/x",
            "status": "tabular", "figures_with_data": [4, 2], "figures": []}))
        (paper / "Fig4.png").write_bytes(b"\x89PNG")
        if with_preds:
            pred = paper / "pred" / "ollama_qwen3.8_27b"
            pred.mkdir(parents=True)
            for n, panels in ((4, ["b", "a"]), (2, ["c"])):
                (pred / f"Fig{n}_vlm.json").write_text(json.dumps({
                    "schema_version": 5, "shared": {}, "panels": {}, "warnings": [], "method": "vlm", "model": "m",
                    "series": [{"label": f"s{p}", "panel": p, "data_points": []} for p in panels]}))
        return paper

    def test_export_writes_a_pipeline_style_document(self, tmp_path):
        from benchmarks.source_data.__main__ import export_paper
        paper = self._paper(tmp_path)
        out_root = tmp_path / "benchmark_LMB_image"
        extracted = export_paper(paper, "ollama_qwen3.8_27b", out_root)

        assert extracted["doi"] == "10.1038/s41467-026-00001-x" and extracted["provider"] == "benchmark"
        assert list(extracted["graph_digitization"]) == ["Figure2", "Figure4"]
        fig4 = extracted["graph_digitization"]["Figure4"]
        assert fig4["source"] == "Figure4.png" and fig4["target_panels"] == ["a", "b"]
        assert fig4["schema_version"] == 5 and len(fig4["series"]) == 2
        assert extracted["text_extraction"] == {}
        out_dir = out_root / paper.name
        assert json.loads((out_dir / "extracted_data.json").read_text()) == extracted
        assert (out_dir / "Figure4.png").read_bytes() == b"\x89PNG"
        assert not (out_dir / "Figure2.png").exists()   # no image on disk for Fig2

    def test_export_skips_papers_without_predictions(self, tmp_path):
        from benchmarks.source_data.__main__ import export_paper
        paper = self._paper(tmp_path, with_preds=False)
        assert export_paper(paper, "ollama_qwen3.8_27b", tmp_path / "out") is None
        assert not (tmp_path / "out").exists()

    def test_exported_document_is_readable_by_corpus_stats(self, tmp_path):
        import corpus_stats as cs
        from benchmarks.source_data.__main__ import export_paper
        paper = self._paper(tmp_path)
        export_paper(paper, "ollama_qwen3.8_27b", tmp_path / "out")
        papers = cs.load_papers([str(tmp_path / "out" / paper.name / "extracted_data.json")], tracked=set())
        stats = cs.compute_stats(papers, status_counts={})
        assert stats["corpus"]["papers"] == 1 and stats["corpus"]["figures"] == 2 and stats["corpus"]["series"] == 3
