"""Unit tests for All_ExperimentalMiner's handling of loosely shaped LLM JSON.

No model or network: a scripted fake LLM answers each prompt by keyword.
"""

import json

import pytest

from libs.experimental import Experimental_miner as EM
from libs.experimental.Experimental_miner import (
    All_ExperimentalMiner, _as_category_list, _as_cell_list,
    SUB_CATEGORIES, SUB_MEASUREMENTS,
)


class TestAsCellList:
    def test_array_passes_through_without_non_dicts(self):
        cells = [{"name_cell": "A"}, "stray", {"name_cell": "B"}]
        assert _as_cell_list(cells) == [{"name_cell": "A"}, {"name_cell": "B"}]

    def test_single_object_is_wrapped(self):
        assert _as_cell_list({"name_cell": "A", "name_anode": "Li"}) == [
            {"name_cell": "A", "name_anode": "Li"}]

    def test_wrapper_key_is_unwrapped(self):
        assert _as_cell_list({"cells": [{"name_cell": "A"}]}) == [{"name_cell": "A"}]

    @pytest.mark.parametrize("bad", [None, "text", 3, {"a": [], "b": []}, {"x": 1}])
    def test_anything_else_is_empty(self, bad):
        assert _as_cell_list(bad) == []


class TestAsCategoryList:
    def test_known_labels_are_kept_in_order_without_duplicates(self):
        got = _as_category_list(["electrolyte", "cathode", "else", "cathode"], SUB_CATEGORIES)
        assert got == ["electrolyte", "cathode"]

    def test_spelling_variants_are_normalised(self):
        got = _as_category_list(["Cathode", "current collector", "EIS"], SUB_CATEGORIES)
        assert got == ["cathode", "current_collector"]
        assert _as_category_list(["eis", "Cycle performance"], SUB_MEASUREMENTS) == [
            "EIS", "cycle_performance"]

    def test_string_and_dict_shapes(self):
        assert _as_category_list("anode", SUB_CATEGORIES) == ["anode"]
        assert _as_category_list({"categories": ["anode", "separator"]}, SUB_CATEGORIES) == [
            "anode", "separator"]
        assert _as_category_list({"type": "electrolyte"}, SUB_CATEGORIES) == ["electrolyte"]

    @pytest.mark.parametrize("bad", [None, 7, [1, None], ["nothing"]])
    def test_unknown_input_is_empty(self, bad):
        assert _as_category_list(bad, SUB_CATEGORIES) == []


class _ScriptedLLM:
    """Answer each prompt from its template's distinctive wording."""

    def __init__(self, cell_answer):
        self.cell_answer = cell_answer
        self.cell_prompts = []

    def predict(self, prompt):
        if "decide type of paragraph that it should be one or more listed in\n[\"material\"" in prompt:
            return '["material", "measurement"]'
        if '["cathode", "electrolyte", "anode", "current_collector", "separator", "else"]' in prompt:
            return '{"categories": ["Cathode", "electrolyte"]}'
        if '["cycle_performance", "EIS", "else"]' in prompt:
            return 'cycle_performance'
        if "Lithium metal battery cells" in prompt:
            self.cell_prompts.append(prompt)
            return self.cell_answer
        # Material/summary prompts — irrelevant here.
        return "[]"


def _summary():
    return [{
        "graph_data": {"figure": 3, "graph_label": "a"},
        "cell": [{
            "name_cell": "Li||NCM811 full cell",
            "name_cathode": "NCM811",
            "name_electrolyte": None,
            "name_anode": None,
            "name_separator": None,
            "name_current_collector": None,
            "name_interlayer": None,
            "measurement_condition": {
                "C_rate": [1.0],
                "current_density": None,
                "temperature": {"value": None, "unit": None},
            },
        }],
    }]


def _miner(cell_answer):
    return All_ExperimentalMiner(
        ["The cathode was NCM811 ...", "Cells were cycled at 1 C at 25 °C ..."],
        _summary(), llm=_ScriptedLLM(cell_answer))


class TestUpdateSummary:
    def test_single_object_answer_is_merged(self):
        # The exact shape from the failing runs: one cell, returned bare
        # instead of inside an array, which used to raise
        # "string indices must be integers".
        answer = json.dumps({
            "name_cell": "Li||NCM811 full cell",
            "name_electrolyte": "1 M LiPF6 in EC/DMC",
            "name_anode": "Li foil",
            "measurement_condition": {"temperature": {"value": 25, "unit": "°C"}},
        })
        cell = _miner(answer).cell_summary[0]["cell"][0]
        assert cell["name_electrolyte"] == "1 M LiPF6 in EC/DMC"
        assert cell["name_anode"] == "Li foil"
        assert cell["name_cathode"] == "NCM811"  # existing values are kept
        assert cell["measurement_condition"]["temperature"] == {"value": 25, "unit": "°C"}
        assert cell["measurement_condition"]["C_rate"] == [1.0]

    def test_wrapped_array_answer_is_merged(self):
        answer = json.dumps({"cells": [{"name_cell": "Li||NCM811 full cell",
                                        "name_separator": "Celgard 2400"}]})
        cell = _miner(answer).cell_summary[0]["cell"][0]
        assert cell["name_separator"] == "Celgard 2400"

    def test_garbage_answer_leaves_summary_untouched(self):
        miner = _miner("Sorry, I cannot find that information.")
        assert miner.cell_summary == _summary()

    def test_wrongly_typed_values_are_not_copied(self):
        answer = json.dumps([{
            "name_cell": "Li||NCM811 full cell",
            "name_electrolyte": ["LiPF6", "EC"],  # a list would break set.add later
            "measurement_condition": "1 C, 25 °C",  # a string has no items
        }])
        cell = _miner(answer).cell_summary[0]["cell"][0]
        assert cell["name_electrolyte"] is None
        assert cell["measurement_condition"]["temperature"] == {"value": None, "unit": None}

    def test_sub_categories_are_normalised(self):
        miner = _miner("[]")
        assert dict(miner.sub_categories)[0] == ["cathode", "electrolyte"]
        assert dict(miner.sub_measurement)[1] == ["cycle_performance"]
        assert "NCM811" in miner.sub_categories_dict["cathode"]
        assert "cycled" in miner.sub_categories_dict["cycle_performance"]
