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
        assert r["schema_version"] == 8
        assert set(r) == {"schema_version", "shared", "panels", "series", "warnings"}
        assert set(r["shared"]) == {"battery_chemistry", "battery_chemistry_as_stated",
                                    "cell_components", "electrolyte", "conditions",
                                    "cell_design"}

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
            def __init__(self, names, roles=None):
                seen["names"] = list(names)
                self.smiles_dict = {"PC": "CC1COC(=O)O1", "KOH": "[K+].[OH-]",
                                    "LiPF6": "[Li+].F[P-](F)(F)(F)(F)F", "EC": "O=C1OCCO1", "DMC": "COC(=O)OC"}
                self.none_smiles_list = ["EMIF·2.3HF"]

        with patch("libs.SMILES.get_smiles.Get_smiles", FakeGetSmiles):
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
             patch.object(V, "_default_ollama_vision_thinking", return_value=None), \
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
             patch.object(V, "_default_ollama_vision_thinking", return_value=None):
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


def _dual_panel(**extra):
    panel = {"property_fom": ["discharge_capacity", "coulombic_efficiency"], "x_quantity": "cycle_number",
             "x_label": "Cycle number", "y_label": "Capacity (Ah)", "y_unit": "Ah"}
    panel.update(extra)
    return panel


def _qwen38_dual_axis():
    """Figure 6d as qwen3.8 returns it: one capacity series per legend entry."""
    return {"shared": {"battery_chemistry": ["lithium-metal"]},
            "panels": {"d": _dual_panel()},
            "series": [
                {"label": "Cu-DEL", "panel": "d", "data_points": [{"x": 1, "y": 1.1}, {"x": 30, "y": 0.35}]},
                {"label": "RH-DEL", "panel": "d",
                 "electrolyte": {"salts": [{"name": "LiPF6", "concentration": 1.3, "unit": "m"}]},
                 "conditions": {"C_rate": {"value": 0.5, "unit": "C"}},
                 "data_points": [{"x": 1, "y": 1.1}, {"x": 80, "y": 0.81}]},
            ],
            "warnings": []}


class TestDualAxis:
    def test_prompt_asks_for_both_axes(self):
        text = V._EXTRACTION_PROMPT.format(caption_block="", context_block="", chemistry_vocab="",
                                           fom_vocab="", xq_vocab="")
        assert '"y_axis"' in text and '"y2_label"' in text and "right-axis" in text

    def test_left_and_right_series_get_their_own_property(self):
        r = V.normalize_vlm_result({"panels": {"d": _dual_panel(y2_label="Coulombic efficiency", y2_unit="%")},
                                    "series": [
            {"label": "RH-DEL", "panel": "d", "y_axis": "left", "data_points": [{"x": 1, "y": 1.1}]},
            {"label": "RH-DEL", "panel": "d", "y_axis": "Right", "data_points": [{"x": 1, "y": 99.5}]}]})
        assert [(s["y_axis"], s["property_fom"]) for s in r["series"]] == [
            ("left", ["discharge_capacity"]), ("right", ["coulombic_efficiency"])]
        assert not any("right-axis" in w for w in r["warnings"])

    def test_model_per_series_choice_wins(self):
        r = V.normalize_vlm_result({"panels": {"d": _dual_panel()}, "series": [
            {"label": "A", "panel": "d", "y_axis": "right", "property_fom": ["Coulombic efficiency"], "data_points": []},
            {"label": "A", "panel": "d", "y_axis": "left", "property_fom": ["discharge_capacity"], "data_points": []}]})
        assert [s["property_fom"] for s in r["series"]] == [["coulombic_efficiency"], ["discharge_capacity"]]

    def test_right_axis_label_extends_the_panel_property(self):
        r = V.normalize_vlm_result({"panels": {"d": {"x_label": "Cycle number", "y_label": "Capacity", "y_unit": "mAh g-1",
                                                     "y2_label": "Coulombic efficiency", "y2_unit": "%"}},
                                    "series": []})
        assert "coulombic_efficiency" in r["panels"]["d"]["property_fom"]
        assert len(r["panels"]["d"]["property_fom"]) == 2

    def test_ce_named_in_label_counts_as_right_axis(self):
        r = V.normalize_vlm_result({"panels": {"d": _dual_panel()}, "series": [
            {"label": "RH-DEL", "panel": "d", "data_points": []},
            {"label": "RH-DEL Coulombic efficiency", "panel": "d", "data_points": []}]})
        assert r["series"][1]["property_fom"] == ["coulombic_efficiency"]
        assert V.panels_missing_right_axis(r) == []

    def test_left_only_answer_is_detected_and_warned(self):
        r = V.normalize_vlm_result(_qwen38_dual_axis())
        assert V.panels_missing_right_axis(r) == ["d"]
        assert any("no right-axis series" in w and "d" in w for w in r["warnings"])
        # Not narrowed on the left label alone: it may really be a CE curve.
        assert r["series"][0]["property_fom"] == ["discharge_capacity", "coulombic_efficiency"]

    def test_single_axis_or_same_axis_panels_are_not_dual(self):
        r = V.normalize_vlm_result({"panels": {
            "a": {"property_fom": ["discharge_capacity", "charge_capacity"], "y_label": "Capacity"},
            "b": {"property_fom": ["coulombic_efficiency"], "y_label": "CE", "y_unit": "%"}},
            "series": [{"label": "x", "panel": "a", "data_points": []},
                       {"label": "x", "panel": "b", "data_points": []}]})
        assert V.panels_missing_right_axis(r) == []

    def test_recovered_series_copy_their_twin_and_narrow_it(self, tmp_path):
        from PIL import Image
        image = tmp_path / "Figure6.png"
        Image.new("RGB", (20, 20), "white").save(image)
        replies = [
            V.json.dumps(_qwen38_dual_axis()),
            V.json.dumps({"panels": {"d": {"y2_label": "Coulombic efficiency", "y2_unit": "%",
                                           "property_fom": "coulombic_efficiency"}},
                          "series": [{"label": "RH-DEL", "panel": "d", "data_points": [{"x": 1, "y": 97.0}, {"x": 80, "y": 99.6}]},
                                     {"label": "Cu-DEL", "panel": "d", "data_points": [{"x": 1, "y": 95.0}]},
                                     {"label": "ghost", "panel": "z", "data_points": [{"x": 1, "y": 1}]}]}),
        ]
        prompts = []
        options = V.OllamaVisionOptions(think="xhigh", seed=42, num_ctx=64000, num_predict=24000)

        def fake_call(model, prompt, b64, mime_type="", label="", ollama_options=None):
            assert ollama_options == options
            prompts.append(prompt)
            return replies[len(prompts) - 1]

        with patch.object(V, "call_vlm", side_effect=fake_call), patch.object(V, "_annotate_smiles"):
            r = V.digitize_figure_vlm(image, tmp_path / "out", vlm_model="ollama/qwen3.8:27b", ollama_options=options)
        assert len(prompts) == 2 and 'panel "d"' in prompts[1] and "Cu-DEL, RH-DEL" in prompts[1]
        got = [(s["label"], s["y_axis"], s["property_fom"]) for s in r["series"]]
        assert got == [("Cu-DEL", "left", ["discharge_capacity"]), ("RH-DEL", "left", ["discharge_capacity"]),
                       ("RH-DEL", "right", ["coulombic_efficiency"]), ("Cu-DEL", "right", ["coulombic_efficiency"])]
        ce = r["series"][2]
        assert ce["data_points"] == [{"x": 1, "y": 97.0}, {"x": 80, "y": 99.6}]
        assert ce["electrolyte"]["salts"][0]["name"] == "LiPF6" and ce["conditions"]["C_rate"]["value"] == 0.5
        assert r["panels"]["d"]["y2_label"] == "Coulombic efficiency"
        assert not any("no right-axis series" in w for w in r["warnings"])
        assert any("recovered by a follow-up" in w for w in r["warnings"])

    def test_recovery_can_be_switched_off(self, tmp_path):
        from PIL import Image
        image = tmp_path / "Figure6.png"
        Image.new("RGB", (20, 20), "white").save(image)
        with patch.object(V, "call_vlm", return_value=V.json.dumps(_qwen38_dual_axis())) as call, \
             patch.object(V, "_annotate_smiles"):
            r = V.digitize_figure_vlm(image, tmp_path / "out", vlm_model="ollama/x:1", recover_right_axis=False)
        assert call.call_count == 1
        assert any("no right-axis series" in w for w in r["warnings"])


class TestPanelScope:
    """Only the flagged panels of a composite figure are asked for and kept."""

    REPLY = {"panels": {"A": {"y_label": "CE", "y_unit": "%"}, "B": {"y_label": "Z"}},
             "series": [{"label": "x", "panel": "A", "data_points": [{"x": 1, "y": 99}]},
                        {"label": "y", "panel": "panel b", "data_points": [{"x": 1, "y": 5}]}],
             "warnings": []}

    @pytest.mark.parametrize("labels, expected", [
        (["a"], ["a"]), (["b", "d"], ["b", "d"]), (["(B)"], ["b"]), (["a-c", "e, f"], list("abcef")),
        (["c\u2013d"], ["c", "d"]), (["a", "a"], ["a"]),
        ([""], None), (["main"], None), (["a", ""], None), ([], None), (["d-b"], None),
    ])
    def test_labels(self, labels, expected):
        assert V.parse_panel_labels(labels) == expected

    def _run(self, tmp_path, reply=None, **kwargs):
        from PIL import Image
        image = tmp_path / "Figure4.png"
        Image.new("RGB", (20, 20), "white").save(image)
        with patch.object(V, "call_vlm", return_value=V.json.dumps(reply or self.REPLY)) as call, \
             patch.object(V, "_annotate_smiles"):
            result = V.digitize_figure_vlm(image, tmp_path / "out", vlm_model="ollama/x:1",
                                           recover_right_axis=False, **kwargs)
        return result, call.call_args.args[1]

    def test_no_scope_leaves_prompt_and_result_alone(self, tmp_path):
        result, prompt = self._run(tmp_path)
        assert "Scope of this request" not in prompt and "Point limit" not in prompt
        assert len(result["series"]) == 2 and "max_points_per_series" not in result

    def test_scope_is_sent_and_enforced(self, tmp_path):
        result, prompt = self._run(tmp_path, target_panels=["a"], max_points=60)
        assert "ONLY panel(s) a." in prompt and "at most 60 data points" in prompt
        assert [s["label"] for s in result["series"]] == ["x"] and list(result["panels"]) == ["A"]
        assert any("1 series outside the requested panel(s) a" in w for w in result["warnings"])
        assert result["max_points_per_series"] == 60

    def test_unmatched_panels_are_kept_with_a_warning(self, tmp_path):
        result, _ = self._run(tmp_path, target_panels=["z"])
        assert len(result["series"]) == 2
        assert any("no series is labelled" in w for w in result["warnings"])


def test_each_figure_is_digitized_once(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import download_and_extract as D

    for n in (4, 5):
        (tmp_path / f"Figure{n}.png").write_bytes(b"x")
    calls = []
    monkeypatch.setattr(D, "digitize_figure_vlm", lambda **kw: calls.append(
        (kw["image_path"].name, kw["target_panels"], kw["max_points"])) or {"series": [{}], "warnings": []})
    monkeypatch.delenv("A_LIME_VLM_MAX_POINTS", raising=False)
    cm = SimpleNamespace(index=[["5", "b"], ["4", "a"], ["5", "d"], ["5", "b"]])
    pp = SimpleNamespace(experimental_texts=[])
    rm = SimpleNamespace(graph_text_dict={})
    out = D._digitize_figures("10.1/x", cm, rm, pp, tmp_path, use_vlm_filter=False,
                              digitization_method="vlm", vlm_model="m")
    assert calls == [("Figure5.png", ["b", "d"], None), ("Figure4.png", ["a"], None)]
    assert out["Figure5"]["target_panels"] == ["b", "d"]
    monkeypatch.setenv("A_LIME_VLM_MAX_POINTS", "0")
    D._digitize_figures("10.1/x", cm, rm, pp, tmp_path, use_vlm_filter=False,
                        digitization_method="vlm", vlm_model="m")
    assert calls[-1][2] is None


def test_production_qwen_panel_uses_xhigh_and_saves_more_than_six_points(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    from PIL import Image
    from download_and_extract import _digitize_figures

    Image.new("RGB", (80, 80), "white").save(tmp_path / "Figure1.png")
    monkeypatch.delenv("A_LIME_VLM_MAX_POINTS", raising=False)
    monkeypatch.setenv("A_LIME_PANEL_CROP", "off")
    points = [{"x": i, "y": 120 - i} for i in range(12)]
    inventory = {"panels": [{"panel": "a", "series": [{"label": "LFP", "axis": "left"}]}]}
    reading = {"panels": {"a": {"x_label": "Cycle number", "y_label": "Specific capacity"}},
               "series": [{"label": "LFP", "panel": "a", "data_points": points}]}
    with patch.object(V, "ollama_model_info", return_value={
        "capabilities": ["vision", "thinking"], "thinking": {"values": [False, "low", "medium", "xhigh"]},
    }), patch("requests.post") as chat:
        chat.side_effect = [Mock(status_code=200, json=Mock(return_value={"message": {"content": json.dumps(reply)}}))
                            for reply in (inventory, reading)]
        result = _digitize_figures("10.1/test", SimpleNamespace(index=[("1", "a")]),
                                   SimpleNamespace(graph_text_dict={}), SimpleNamespace(experimental_texts=[]),
                                   tmp_path, use_vlm_filter=False, digitization_method="vlm",
                                   vlm_model="ollama/qwen3.8:27b")
    assert [call.kwargs["json"]["think"] for call in chat.call_args_list] == ["xhigh", "xhigh"]
    saved = json.loads((tmp_path / "digitized_Figure1" / "Figure1_vlm.json").read_text())
    for figure in (result["Figure1"], saved):
        assert [(p["x"], p["y"]) for p in figure["series"][0]["data_points"]] == [(p["x"], p["y"]) for p in points]


def _fake_litellm(reject_temperature):
    import types
    calls = []

    def completion(**kwargs):
        calls.append(dict(kwargs))
        if reject_temperature and "temperature" in kwargs:
            raise Exception("litellm.BadRequestError: OpenAIException - Unsupported value: 'temperature' "
                            "does not support 0.1 with this model. Only the default (1) value is supported.")
        message = types.SimpleNamespace(content='{"series": []}')
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message, finish_reason="stop")])

    return types.SimpleNamespace(completion=completion, drop_params=False), calls


def test_call_vlm_retries_without_rejected_temperature(monkeypatch):
    import sys
    fake, calls = _fake_litellm(reject_temperature=True)
    monkeypatch.setitem(sys.modules, "litellm", fake)
    monkeypatch.setattr(V, "_FIXED_TEMPERATURE_MODELS", set())
    assert V.call_vlm("openai/fixed-temp", "p", "b64") == '{"series": []}'
    assert [("temperature" in c) for c in calls] == [True, False]
    # Later calls for the same model skip the temperature straight away.
    assert V.call_vlm("openai/fixed-temp", "p", "b64") == '{"series": []}'
    assert len(calls) == 3 and "temperature" not in calls[2]


def test_call_vlm_keeps_temperature_when_accepted(monkeypatch):
    import sys
    fake, calls = _fake_litellm(reject_temperature=False)
    monkeypatch.setitem(sys.modules, "litellm", fake)
    monkeypatch.setattr(V, "_FIXED_TEMPERATURE_MODELS", set())
    assert V.call_vlm("openai/gpt-4o", "p", "b64") == '{"series": []}'
    assert len(calls) == 1 and calls[0]["temperature"] == V.VLM_TEMPERATURE
