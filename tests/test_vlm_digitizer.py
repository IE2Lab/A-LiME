"""Unit tests for the per-series VLM result schema (no model or network)."""

import json
from unittest.mock import patch

import pytest

from libs.figure import vlm_digitizer as V


def _raw():
    return {
        "cell_components": {"cathode": None, "other": ["PPC-600"]},
        "shared": {
            "electrolyte": {"solvents": [{"name": "PC", "amount": None}],
                            "salts": [], "additives": []},
            "conditions": {"C_rate": None, "current_density": None,
                           "voltage_range": None, "temperature": "70 °C"},
        },
        "panels": {
            "A": {"x_label": "Voltage", "x_unit": "V", "y_label": "I", "y_unit": "A/g"},
            "D": {"x_label": "t", "x_unit": "day", "y_label": "ΔC", "y_unit": "%"},
        },
        "series": [
            {"label": "KOH (Panel A)",
             "electrolyte": {"salts": [{"name": "KOH", "concentration": "6 M"}]},
             "conditions": {"voltage_range": "0-1 V"},
             "data_points": [{"x": 0, "y": 1}]},
            {"label": "LiPF6", "panel": "A",
             "electrolyte": {"salts": [{"name": "LiPF6", "concentration": "1 M"}]},
             "conditions": {}, "data_points": []},
            {"label": "EMIF·2.3HF (2.0 V)", "panel": "D",
             "electrolyte": {"salts": ["EMIF·2.3HF"]},
             "conditions": {"voltage_range": "2.0 V", "temperature": "Not specified"},
             "data_points": []},
        ],
        "warnings": ["approximate"],
    }


class TestNormalizeVlmResult:
    def test_each_series_carries_its_own_electrolyte(self):
        r = V.normalize_vlm_result(_raw())
        salts = [s["electrolyte"]["salts"][0]["name"] for s in r["series"]]
        assert salts == ["KOH", "LiPF6", "EMIF·2.3HF"]
        assert r["series"][0]["electrolyte"]["salts"][0]["concentration"] == "6 M"

    def test_shared_values_are_inherited_and_marked(self):
        r = V.normalize_vlm_result(_raw())
        first = r["series"][0]
        assert first["electrolyte"]["solvents"][0]["name"] == "PC"
        assert first["conditions"]["temperature"] == "70 °C"
        assert first["conditions"]["voltage_range"] == "0-1 V"
        assert set(first["inherited"]) == {"solvents", "temperature"}

    def test_series_value_overrides_shared(self):
        raw = _raw()
        raw["series"][0]["electrolyte"]["solvents"] = [{"name": "DMC"}]
        r = V.normalize_vlm_result(raw)
        assert r["series"][0]["electrolyte"]["solvents"][0]["name"] == "DMC"
        assert "solvents" not in r["series"][0]["inherited"]

    def test_panel_suffix_is_stripped_from_label(self):
        r = V.normalize_vlm_result(_raw())
        assert r["series"][0]["label"] == "KOH"
        assert r["series"][0]["panel"] == "A"

    def test_null_strings_become_none_and_inherit(self):
        r = V.normalize_vlm_result(_raw())
        assert r["series"][2]["conditions"]["temperature"] == "70 °C"
        assert "temperature" in r["series"][2]["inherited"]

    def test_bare_string_chemical_names_are_accepted(self):
        r = V.normalize_vlm_result(_raw())
        assert r["series"][2]["electrolyte"]["salts"] == [{"name": "EMIF·2.3HF"}]

    def test_schema_version_and_top_level_keys(self):
        r = V.normalize_vlm_result(_raw())
        assert r["schema_version"] == 2
        assert set(r) == {"schema_version", "cell_components", "shared",
                          "panels", "series", "warnings"}

    def test_legacy_figure_level_layout_is_mapped(self):
        legacy = {
            "metadata": {
                "cell_components": {"binder": "PVDF"},
                "electrolyte_details": {"salts": [{"name": "LiPF6"}]},
                "cycling_conditions": {"C_rate": 0.5},
            },
            "axes": {"x_label": "Cycle"},
            "series": [{"label": "cell A", "data_points": [{"x": 1, "y": 2}]}],
        }
        r = V.normalize_vlm_result(legacy)
        assert r["cell_components"] == {"binder": "PVDF"}
        assert r["panels"] == {"main": {"x_label": "Cycle"}}
        s = r["series"][0]
        assert s["panel"] == "main"
        assert s["electrolyte"]["salts"][0]["name"] == "LiPF6"
        assert s["conditions"]["C_rate"] == 0.5
        assert set(s["inherited"]) == {"salts", "C_rate"}

    def test_empty_response_is_safe(self):
        r = V.normalize_vlm_result({"series": [], "warnings": ["No extractable data found"]})
        assert r["series"] == [] and r["panels"] == {}
        assert r["shared"]["electrolyte"] == V.empty_electrolyte()


class TestAnnotateSmiles:
    def test_names_deduplicated_and_stamped_everywhere(self):
        r = V.normalize_vlm_result(_raw())
        seen = {}

        class FakeGetSmiles:
            def __init__(self, names):
                seen["names"] = list(names)
                self.smiles_dict = {"PC": "CC1COC(=O)O1", "KOH": "[K+].[OH-]",
                                    "LiPF6": "[Li+].F[P-](F)(F)(F)(F)F"}
                self.none_smiles_list = ["EMIF·2.3HF"]

        with patch("SMILES.get_smiles.Get_smiles", FakeGetSmiles):
            V._annotate_smiles(r, "Figure7.png")

        # PC appears in shared and is inherited by three series: looked up once.
        assert seen["names"] == ["PC", "KOH", "LiPF6", "EMIF·2.3HF"]
        assert r["shared"]["electrolyte"]["solvents"][0]["SMILES"] == "CC1COC(=O)O1"
        for s in r["series"]:
            assert s["electrolyte"]["solvents"][0]["SMILES"] == "CC1COC(=O)O1"
        assert r["series"][1]["electrolyte"]["salts"][0]["SMILES"].startswith("[Li+]")
        assert r["series"][2]["electrolyte"]["salts"][0]["SMILES"] is None


class TestParseVlmJson:
    @pytest.mark.parametrize("raw", [
        '{"series": []}',
        '```json\n{"series": []}\n```',
        'Here you go:\n{"series": []}',
        '<think>x</think>{"series": []}',
    ])
    def test_wrappers_are_unwrapped(self, raw):
        assert V._parse_vlm_json(raw) == {"series": []}

    def test_non_object_is_rejected(self):
        assert V._parse_vlm_json("[1, 2]") is None
        assert V._parse_vlm_json("not json") is None


def test_prompt_formats_without_key_errors():
    text = V._EXTRACTION_PROMPT.format(caption_block="CAP", context_block="CTX")
    assert '"shared"' in text and '"panel"' in text and "CAP" in text
