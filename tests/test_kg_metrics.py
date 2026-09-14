import pytest

from libs.kg.metrics import numeric_points, series_metrics


class TestNumericPoints:
    def test_accepts_dicts_and_pairs_and_drops_junk(self):
        pts = numeric_points([{"x": 2, "y": "3.5"}, [1, 2], {"x": "n/a", "y": 1}, None, [float("nan"), 1], [0, True]])
        assert pts == [(1.0, 2.0), (2.0, 3.5)]

    def test_sorted_by_x(self):
        assert numeric_points([[3, 1], [1, 1], [2, 1]]) == [(1.0, 1.0), (2.0, 1.0), (3.0, 1.0)]


class TestSeriesMetrics:
    def test_empty(self):
        assert series_metrics([]) == {"pointCount": 0}

    def test_extents_only_for_non_sequential_x(self):
        m = series_metrics([(0.0, -0.5), (1.0, 0.7)], "voltage", ["current_density"])
        assert m == {"pointCount": 2, "xMin": 0.0, "xMax": 1.0, "yMin": -0.5, "yMax": 0.7}

    def test_capacity_against_cycles(self):
        m = series_metrics([(1, 200.0), (500, 160.0), (1000, 150.0)], "cycle_number", ["specific_capacitance"])
        assert m["initialValue"] == 200.0 and m["finalValue"] == 150.0
        assert m["retention"] == pytest.approx(0.75) and m["cycleCount"] == 1000

    def test_efficiency_mean(self):
        m = series_metrics([(1, 98.0), (2, 99.0), (3, 100.0)], "cycle_number", ["coulombic_efficiency"])
        assert m["meanValue"] == pytest.approx(99.0) and "retention" not in m and m["cycleCount"] == 3

    def test_capacity_against_time_has_no_cycle_count(self):
        m = series_metrics([(0, 10.0), (24, 9.0)], "time", ["discharge_capacity"])
        assert m["retention"] == pytest.approx(0.9) and "cycleCount" not in m

    def test_zero_initial_has_no_retention(self):
        m = series_metrics([(1, 0.0), (2, 5.0)], "cycle_number", ["specific_capacity"])
        assert "retention" not in m and m["initialValue"] == 0.0
