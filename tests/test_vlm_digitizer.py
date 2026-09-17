"""Unit tests for the per-series VLM result schema (no model or network)."""

from unittest.mock import patch

import pytest

from libs.figure import vlm_digitizer as V


def _raw():
    return {
        "shared": {
            "battery_chemistry": ["supercapacitor"],
            "cell_components": {"cathode": None, "anode": None, "binder": "PVdF binder",
                                "separator": None, "current_collector": "Ni-foam",
                                "counter_or_reference_electrode": None,
                                "other": [{"name": "PPC-600", "form": "powder"}]},
            "electrolyte": {"solvents": [{"name": "PC", "amount": None, "unit": None}],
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
             "electrolyte": {"salts": [{"name": "1 M LiPF6"}]},
             "conditions": {}, "data_points": []},
            {"label": "EMIF·2.3HF (2.0 V)", "panel": "D",
             "battery_chemistry": "Li-ion",
             "cell_components": {"cathode": {"name": "LiNi0.8Co0.1Mn0.1O2", "form": None},
                                 "current_collector": "Al foil"},
             "electrolyte": {"solvents": [{"name": "EC", "amount": "3:7 v/v"}, {"name": "DMC"}],
                             "salts": ["EMIF·2.3HF"]},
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
        koh = r["series"][0]["electrolyte"]["salts"][0]
        assert (koh["concentration"], koh["unit"]) == (6.0, "M")

    def test_concentration_embedded_in_name_is_split_out(self):
        s = V.normalize_vlm_result(_raw())["series"][1]["electrolyte"]["salts"][0]
        assert s == {"name": "LiPF6", "concentration": 1.0, "unit": "M"}

    def test_single_solvent_rule(self):
        r = V.normalize_vlm_result(_raw())
        assert r["shared"]["electrolyte"]["solvents"] == [{"name": "PC", "amount": 1.0, "unit": "v:v"}]
        assert r["series"][0]["electrolyte"]["solvents"][0]["amount"] == 1.0

    def test_ratio_string_is_distributed_over_solvents(self):
        sol = V.normalize_vlm_result(_raw())["series"][2]["electrolyte"]["solvents"]
        assert [(s["name"], s["amount"], s["unit"]) for s in sol] == [("EC", 3.0, "v:v"), ("DMC", 7.0, "v:v")]

    def test_components_per_series_with_inheritance(self):
        r = V.normalize_vlm_result(_raw())
        first, third = r["series"][0], r["series"][2]
        assert first["cell_components"]["current_collector"] == {"name": "Ni", "form": "foam", "as_stated": "Ni-foam"}
        assert first["cell_components"]["binder"]["name"] == "PVDF"
        assert first["cell_components"]["other"][0] == {"name": "PPC-600", "form": "powder", "as_stated": "PPC-600"}
        assert {"current_collector", "binder", "other"} <= set(first["inherited"])
        assert third["cell_components"]["cathode"]["name"] == "NCM811"
        assert third["cell_components"]["current_collector"] == {"name": "Al", "form": "foil", "as_stated": "Al foil"}
        assert "current_collector" not in third["inherited"] and "binder" in third["inherited"]

    def test_chemistry_is_canonical_with_inheritance_and_override(self):
        r = V.normalize_vlm_result(_raw())
        assert r["shared"]["battery_chemistry"] == ["supercapacitor"]
        assert r["series"][0]["battery_chemistry"] == ["supercapacitor"]
        assert "battery_chemistry" in r["series"][0]["inherited"]
        assert r["series"][2]["battery_chemistry"] == ["lithium-ion"]
        assert r["series"][2]["battery_chemistry_as_stated"] == ["Li-ion"]

    def test_unknown_chemistry_is_other_and_warned(self):
        raw = _raw(); raw["shared"]["battery_chemistry"] = ["flux capacitor"]
        r = V.normalize_vlm_result(raw)
        assert r["shared"]["battery_chemistry"] == ["other"]
        assert any("flux capacitor" in w for w in r["warnings"])

    def test_shared_values_are_inherited_and_marked(self):
        first = V.normalize_vlm_result(_raw())["series"][0]
        assert first["conditions"]["temperature"] == {"value": 70.0, "unit": "°C"}
        assert first["conditions"]["voltage_range"] == {"value": [0.0, 1.0], "unit": "V"}
        assert {"solvents", "temperature"} <= set(first["inherited"])

    def test_panel_suffix_is_stripped_from_label(self):
        first = V.normalize_vlm_result(_raw())["series"][0]
        assert first["label"] == "KOH" and first["panel"] == "A"

    def test_null_strings_become_none_and_inherit(self):
        third = V.normalize_vlm_result(_raw())["series"][2]
        assert third["conditions"]["temperature"] == {"value": 70.0, "unit": "°C"}
        assert third["conditions"]["voltage_range"] == {"value": [2.0], "unit": "V"}
        assert "temperature" in third["inherited"]

    def test_conditions_are_value_unit_objects_in_every_shape(self):
        raw = _raw()
        raw["series"][1]["conditions"] = {"voltage_range": {"value": [2.5, 4.2], "unit": "V"},
                                          "current_density": "0.5 mA cm-2", "C_rate": "C/10"}
        s = V.normalize_vlm_result(raw)["series"][1]["conditions"]
        assert s == {"C_rate": {"value": 0.1, "unit": "C"},
                     "current_density": {"value": 0.5, "unit": "mA/cm2"},
                     "voltage_range": {"value": [2.5, 4.2], "unit": "V"},
                     "temperature": {"value": 70.0, "unit": "°C"}}

    def test_schema_version_and_top_level_keys(self):
        r = V.normalize_vlm_result(_raw())
        assert r["schema_version"] == 5
        assert set(r) == {"schema_version", "shared", "panels", "series", "warnings"}
        assert set(r["shared"]) == {"battery_chemistry", "battery_chemistry_as_stated",
                                    "cell_components", "electrolyte", "conditions"}

    def test_legacy_figure_level_layouts_are_mapped(self):
        legacy = {
            "metadata": {
                "cell_components": {"binder": "PVDF"},
                "electrolyte_details": {"salts": [{"name": "LiPF6", "concentration": "1 M"}]},
                "cycling_conditions": {"C_rate": 0.5},
            },
            "axes": {"x_label": "Cycle"},
            "series": [{"label": "cell A", "data_points": [{"x": 1, "y": 2}]}],
        }
        r = V.normalize_vlm_result(legacy)
        assert r["panels"]["main"]["x_label"] == "Cycle"
        assert r["panels"]["main"]["x_quantity"] == "cycle_number"
        s = r["series"][0]
        assert s["panel"] == "main"
        assert s["cell_components"]["binder"]["name"] == "PVDF"
        assert s["electrolyte"]["salts"][0] == {"name": "LiPF6", "concentration": 1.0, "unit": "M"}
        assert s["conditions"]["C_rate"] == {"value": 0.5, "unit": "C"}
        assert {"binder", "salts", "C_rate"} <= set(s["inherited"])
        v2 = {"cell_components": {"anode": "Li metal"}, "shared": {}, "series": [{"label": "x", "data_points": []}]}
        assert V.normalize_vlm_result(v2)["series"][0]["cell_components"]["anode"]["name"] == "Li"

    def test_empty_response_is_safe(self):
        r = V.normalize_vlm_result({"series": [], "warnings": ["No extractable data found"]})
        assert r["series"] == [] and r["panels"] == {}
        assert r["shared"]["electrolyte"] == V.empty_electrolyte()
        assert r["shared"]["cell_components"] == V.empty_components()


class TestAnnotateSmiles:
    def test_names_deduplicated_and_stamped_everywhere(self):
        r = V.normalize_vlm_result(_raw())
        seen = {}

        class FakeGetSmiles:
            def __init__(self, names):
                seen["names"] = list(names)
                self.smiles_dict = {"PC": "CC1COC(=O)O1", "KOH": "[K+].[OH-]",
                                    "LiPF6": "[Li+].F[P-](F)(F)(F)(F)F", "EC": "O=C1OCCO1", "DMC": "COC(=O)OC"}
                self.none_smiles_list = ["EMIF·2.3HF"]

        with patch("SMILES.get_smiles.Get_smiles", FakeGetSmiles):
            V._annotate_smiles(r, "Figure7.png")

        assert seen["names"] == ["PC", "KOH", "LiPF6", "EC", "DMC", "EMIF·2.3HF"]
        assert r["shared"]["electrolyte"]["solvents"][0]["SMILES"] == "CC1COC(=O)O1"
        assert r["series"][0]["electrolyte"]["solvents"][0]["SMILES"] == "CC1COC(=O)O1"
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

    def test_truncated_response_is_repaired_and_flagged(self):
        # What a response stopped at num_predict looks like: the leading part
        # of the schema, cut in the middle of a data point.
        raw = ('```json\n{"shared": {"battery_chemistry": ["lithium-metal"]},\n'
               '"panels": {"a": {"x_label": "Cycle number", "y_label": "Capacity"}},\n'
               '"series": [{"label": "1 M LiPF6", "panel": "a", "data_points": ['
               '{"x": 1, "y": 150.2}, {"x": 2, "y": 149.8}, {"x": 3, "y": 14')
        got = V._parse_vlm_json(raw)
        assert got["shared"]["battery_chemistry"] == ["lithium-metal"]
        assert got["panels"]["a"]["x_label"] == "Cycle number"
        assert got["series"][0]["data_points"] == [{"x": 1, "y": 150.2}, {"x": 2, "y": 149.8}]
        assert got["warnings"] == [V.TRUNCATED_WARNING]
        # ... and the usual normalisation still accepts it.
        result = V.normalize_vlm_result(got)
        assert len(result["series"]) == 1
        assert V.TRUNCATED_WARNING in result["warnings"]


class TestOllamaVlmChat:
    def _fake_post(self, body):
        class _Resp:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return body

        return lambda *a, **k: _Resp()

    def test_truncation_is_logged(self, caplog):
        body = {"message": {"content": "{\"shared\": "}, "done_reason": "length"}
        with patch("requests.post", side_effect=self._fake_post(body)), \
             patch.object(V, "_ollama_model_thinks", return_value=False), \
             caplog.at_level("WARNING", logger=V.logger.name):
            text = V._ollama_vlm_chat("qwen", "prompt", "b64", num_predict=64)
        assert text == "{\"shared\": "
        assert any("num_predict=64" in r.message and "truncated" in r.message
                   for r in caplog.records)

    def test_num_predict_comes_from_the_environment(self, monkeypatch):
        seen = {}

        def post(url, json=None, timeout=None):
            seen.update(json["options"])
            return self._fake_post({"message": {"content": "{}"}, "done_reason": "stop"})()

        monkeypatch.setenv("A_LIME_VLM_NUM_PREDICT", "24000")
        with patch("requests.post", side_effect=post), \
             patch.object(V, "_ollama_model_thinks", return_value=False):
            V._ollama_vlm_chat("qwen", "prompt", "b64")
        assert seen["num_predict"] == 24000


def test_prompt_formats_and_lists_vocabulary():
    text = V._EXTRACTION_PROMPT.format(caption_block="CAP", context_block="CTX",
                                       chemistry_vocab=", ".join(V.BATTERY_CHEMISTRIES),
                                       fom_vocab=", ".join(V.PROPERTY_FOMS),
                                       xq_vocab=", ".join(V.X_QUANTITIES))
    assert '"shared"' in text and '"battery_chemistry"' in text and "lithium-sulfur" in text
    assert '"property_fom"' in text and "coulombic_efficiency" in text and "cycle_number" in text
    assert '"current_collector"' in text and "CAP" in text


class TestPanelProperties:
    def test_panels_carry_property_fom_and_x_quantity(self):
        raw = _raw()
        raw["panels"]["A"].update({"property_fom": ["current density"], "x_quantity": "voltage"})
        r = V.normalize_vlm_result(raw)
        assert r["panels"]["A"]["property_fom"] == ["current_density"]
        assert r["panels"]["A"]["x_quantity"] == "voltage"
        # panel D gave nothing: inferred from "ΔC / %" against "t / day"
        assert r["panels"]["D"]["property_fom"] == ["capacitance_retention"]
        assert r["panels"]["D"]["property_fom_as_stated"] == ["ΔC"]
        assert r["panels"]["D"]["x_quantity"] == "time"

    def test_series_are_stamped_from_their_panel(self):
        raw = _raw()
        raw["panels"]["A"].update({"property_fom": ["current density"], "x_quantity": "voltage"})
        r = V.normalize_vlm_result(raw)
        assert r["series"][0]["property_fom"] == ["current_density"] and r["series"][0]["x_quantity"] == "voltage"
        assert r["series"][2]["property_fom"] == ["capacitance_retention"] and r["series"][2]["x_quantity"] == "time"

    def test_unclassified_panel_is_warned(self):
        raw = _raw()
        raw["panels"]["Q"] = {"x_label": "Banana index", "y_label": "Wobble", "y_unit": "wb"}
        r = V.normalize_vlm_result(raw)
        assert r["panels"]["Q"]["property_fom"] == ["other"]
        assert any("property_fom" in w and "Wobble" in w for w in r["warnings"])

    def test_legacy_axes_are_classified_too(self):
        r = V.normalize_vlm_result({"axes": {"x_label": "Cycle number", "y_label": "Specific capacity", "y_unit": "mAh g-1"},
                                    "series": [{"label": "cell", "data_points": []}]})
        assert r["panels"]["main"]["property_fom"] == ["specific_capacity"]
        assert r["series"][0]["x_quantity"] == "cycle_number"


class TestPanelPropertyCleanup:
    def test_ragone_x_axis_is_not_a_y_property(self):
        r = V.normalize_vlm_result({"panels": {"B": {
            "property_fom": ["energy_density", "power_density"], "x_quantity": "power_density",
            "x_label": "Power density (W/kg)", "x_unit": "W/kg", "y_label": "Energy density (Wh/kg)", "y_unit": "Wh/kg"}},
            "series": []})
        assert r["panels"]["B"]["property_fom"] == ["energy_density"]
        assert r["panels"]["B"]["x_quantity"] == "power_density"

    def test_single_fom_equal_to_x_is_kept(self):
        r = V.normalize_vlm_result({"panels": {"P": {"property_fom": ["voltage"], "x_quantity": "voltage"}}, "series": []})
        assert r["panels"]["P"]["property_fom"] == ["voltage"]

    def test_schematic_panel_without_axes_is_not_warned(self):
        r = V.normalize_vlm_result({"panels": {"G": {"property_fom": ["other"], "x_quantity": "other",
                                                       "description": "schematic"}}, "series": []})
        assert r["panels"]["G"]["property_fom"] == ["other"]
        assert not any("property_fom" in w for w in r["warnings"])

    def test_model_choice_is_refined_by_unit_in_context(self):
        r = V.normalize_vlm_result({"panels": {
            "A": {"property_fom": ["current"], "x_quantity": "voltage", "y_label": "Current density (A/g)", "y_unit": "A/g"},
            "C": {"property_fom": ["specific_capacitance"], "x_quantity": "voltage", "y_label": "C / F cm-3", "y_unit": "F cm-3"}},
            "series": [{"label": "KOH", "panel": "A", "data_points": []}]})
        assert r["panels"]["A"]["property_fom"] == ["current_density"]
        assert r["panels"]["C"]["property_fom"] == ["volumetric_capacitance"]
        assert r["series"][0]["property_fom"] == ["current_density"]
