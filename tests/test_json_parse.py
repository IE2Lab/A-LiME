"""Tests for the shared LLM JSON extraction helpers."""

import pytest

from libs.llm import parse_llm_json, repair_truncated_json


class TestRepairTruncatedJson:
    def test_cut_inside_a_point_keeps_the_leading_series(self):
        raw = ('```json\n{"shared": {"battery_chemistry": ["lithium-metal"]}, '
               '"panels": {"a": {"x_label": "Cycle"}}, "series": [{"label": "A", '
               '"data_points": [{"x": 1, "y": 150.2}, {"x": 2, "y": 149.8}, {"x": 3, "y": 14')
        assert parse_llm_json(raw) is None
        got = repair_truncated_json(raw)
        assert got["shared"] == {"battery_chemistry": ["lithium-metal"]}
        assert got["panels"] == {"a": {"x_label": "Cycle"}}
        # The cut lands inside the third point: its complete members survive,
        # the half-written "y" does not.
        assert got["series"][0]["data_points"] == [{"x": 1, "y": 150.2},
                                                   {"x": 2, "y": 149.8}, {"x": 3}]

    def test_trailing_number_is_not_trusted(self):
        # "14" may be the start of "149.9" — drop it rather than keep a wrong value.
        got = repair_truncated_json('[{"x": 1, "y": 2}, {"x": 3, "y": 14')
        assert got == [{"x": 1, "y": 2}, {"x": 3}]
        assert repair_truncated_json('{"a": 1, "b": 14') == {"a": 1}

    def test_tail_ending_on_a_closed_container_is_kept(self):
        got = repair_truncated_json('{"series": [{"x": 1}, {"x": 2}]')
        assert got == {"series": [{"x": 1}, {"x": 2}]}

    def test_cut_inside_a_string_or_after_a_key(self):
        assert repair_truncated_json('{"a": 1, "b": "unterm') == {"a": 1}
        assert repair_truncated_json('{"a": 1, "b"') == {"a": 1}
        assert repair_truncated_json('{"a": 1, "b": ') == {"a": 1}

    def test_escaped_quotes_inside_strings(self):
        got = repair_truncated_json('{"a": "say \\"hi\\", ok", "b": [1, 2')
        assert got == {"a": 'say "hi", ok', "b": [1]}

    def test_complete_json_with_trailing_noise(self):
        assert repair_truncated_json('{"a": 1}\nThat is all.') == {"a": 1}

    @pytest.mark.parametrize("raw", [None, 5, "", "not json", "}{", "]", '{"a": '])
    def test_not_truncated_json_is_none(self, raw):
        assert repair_truncated_json(raw) is None
