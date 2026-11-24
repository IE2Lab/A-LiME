"""Tests for the shared LLM JSON extraction helpers."""

import pytest

from libs.llm import parse_last_llm_json, parse_llm_json, repair_truncated_json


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


def _pairs(value):
    return isinstance(value, list) and all(isinstance(v, list) for v in value)


class TestParseLastLlmJson:
    @pytest.mark.parametrize("raw, expected", [
        # One answer, however it is wrapped.
        ('[["4", "a"]]', [["4", "a"]]),
        ('```json\n[["4", "a"]]\n```', [["4", "a"]]),
        ('[]', []),
        ('Answer: [["4", "a"]]', [["4", "a"]]),
        ('[["4", "a"]]\n\nSee ref [2].', [["4", "a"]]),
        ('[["4", "a"]]\n\nFig. 6 is cut off [sic, and', [["4", "a"]]),
        # The reply that made a paper with target figures look like it had none.
        ('[["4","a"],["5","b"],["5","d"],["6","a"]]\n\nWait, let me reconsider Figure 6a - '
         "it's described as a digital photograph and table, not a plotted graph.\n\n"
         '[["4","a"],["5","b"],["5","d"]]', [["4", "a"], ["5", "b"], ["5", "d"]]),
        ('```json\n[["4","a"]]\n```\nOn reflection:\n```json\n[["5","b"]]\n```', [["5", "b"]]),
        ('[["4","a"]]\n\nNo, that is a photograph.\n\n[]', []),
    ])
    def test_final_answer(self, raw, expected):
        assert parse_last_llm_json(raw, _pairs, default="none") == expected

    @pytest.mark.parametrize("raw", [
        None, "", "no figures", "[1, 2]", '{"a": 1}',
        '[["4","a"]]\n\nBut I would drop [["6","a"]] here.',   # quoted, not an answer
        '[["4","a"]]\n\nCorrected:\n\n[["4","a"],["5"',        # cut off mid-correction
    ])
    def test_no_guess(self, raw):
        assert parse_last_llm_json(raw, _pairs) is None
