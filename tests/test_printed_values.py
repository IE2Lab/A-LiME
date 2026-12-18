"""Values printed on a plot, average/Aurbach CE wording and back-referring sentences.

Fig. S38 of 10.1126/science.aee1630 is the model case: panel A is a Li||Cu
voltage profile whose inset lists each electrolyte's modified-Aurbach Li CE
in the legend colours; panel B is a bar chart of average CE with the values
printed on the bars. The inset numbers used to reach only a warning.
"""

import json

from PIL import Image

from libs.figure import vlm_digitizer
from libs.figure.property_names import method_of, statistic_of
from libs.figure.vlm_digitizer import normalize_vlm_result
from libs.records.figures import figure_measurement_records
from libs.records.schema import normalize_measurement
from libs.text.statements import antecedents, cited_captions, mine_statements

LEGEND = ["LiFSI : DME : TFF 1:1.2:1", "LiFSI : DME : TFF 1:1:1",
          "LiFSI : DEE : TFF 1:1.2:1", "LiFSI : EEP : TFF 1:1.2:1"]
INSET = [99.44, 99.52, 99.48, 99.48]
SOLVENT = {"LiFSI : DME : TFF 1:1.2:1": "DME", "LiFSI : DME : TFF 1:1:1": "DME",
           "LiFSI : DEE : TFF 1:1.2:1": "DEE", "LiFSI : EEP : TFF 1:1.2:1": "EEP"}


def _s38_response():
    curves = [{"label": label, "panel": "A", "y_axis": "left", "property_fom": ["voltage"],
               "electrolyte": {"solvents": [{"name": SOLVENT[label], "amount": None, "unit": None}],
                               "salts": [{"name": "LiFSI", "concentration": None, "unit": None}]},
               "data_points": [{"x": 0, "y": -0.04}, {"x": 20, "y": 1.0}]} for label in LEGEND]
    bars = [{"label": "LiFSI-DME-TFF 1 : 1.2 : 1", "panel": "B", "x_quantity": "category",
             "property_fom": ["coulombic_efficiency"],
             "data_points": [{"x": "LiFSI-DME-TFF 1 : 1.2 : 1",
                              "x_category": "LiFSI-DME-TFF 1 : 1.2 : 1", "x_index": 0, "y": 99.72}]}]
    printed = [{"label": label, "panel": "A", "property_fom": "coulombic_efficiency",
                "property_as_stated": "Li CE (modified Aurbach method)", "value": value,
                "value_as_stated": str(value), "unit": "%", "statistic": None,
                "method": "modified Aurbach method"} for label, value in zip(LEGEND, INSET)]
    # The bar label repeats the bar: it must not become a second record.
    printed.append({"label": "LiFSI-DME-TFF 1 : 1.2 : 1", "panel": "B",
                    "property_fom": "coulombic_efficiency", "property_as_stated": "Coulombic efficiency",
                    "value": 99.72, "unit": "%"})
    return {"panels": {"A": {"x_label": "Time", "x_unit": "h", "y_label": "Voltage", "y_unit": "V",
                             "property_fom": ["voltage"], "x_quantity": "time"},
                       "B": {"x_label": "", "y_label": "Coulombic efficiency", "y_unit": "%",
                             "property_fom": ["coulombic_efficiency"], "x_quantity": "category"}},
            "series": curves + bars, "annotated_values": printed, "warnings": []}


def _printed(result):
    return [s for s in result["series"] if s.get("annotation")]


def test_inset_values_become_their_own_ce_series():
    result = normalize_vlm_result(_s38_response())
    printed = _printed(result)
    assert [(s["label"], s["data_points"][0]["y"]) for s in printed] == list(zip(LEGEND, INSET))
    for series in printed:
        assert series["panel"] == "A"
        assert series["property_fom"] == ["coulombic_efficiency"]
        assert series["x_quantity"] == "category"
        assert (series["y_unit"], series["method"]) == ("%", "modified Aurbach method")
        assert series["data_points"][0]["source"] == "printed_value"
    # Metadata comes from the curve with the same legend entry.
    assert [s["electrolyte"]["solvents"][0]["name"] for s in printed] == ["DME", "DME", "DEE", "EEP"]
    # The voltage curves keep their own property.
    curves = [s for s in result["series"] if s["panel"] == "A" and not s.get("annotation")]
    assert all(s["property_fom"] == ["voltage"] for s in curves)


def test_printed_values_survive_renormalisation():
    once = normalize_vlm_result(_s38_response())
    twice = normalize_vlm_result(json.loads(json.dumps(once)))
    assert [(s["label"], s["data_points"][0]["y"], s["method"]) for s in _printed(twice)] == \
        [(s["label"], s["data_points"][0]["y"], s["method"]) for s in _printed(once)]


def test_printed_values_reach_measurement_records_with_their_own_unit():
    records = figure_measurement_records(normalize_vlm_result(_s38_response()))
    printed = [m for row in records["rows"] for m in row["measurements"]
               if m.get("value_source") == "printed"]
    assert [m["value"] for m in printed] == INSET
    for m in printed:
        assert (m["property_fom"], m["unit"]) == ("coulombic_efficiency", "%")
        assert m["method"] == "modified Aurbach method"
        assert m["property_as_stated"] == "Li CE (modified Aurbach method)"
    bars = [m for row in records["rows"] for m in row["measurements"]
            if m.get("value_source") == "digitized"]
    assert [m["value"] for m in bars] == [99.72]


def test_average_annotation_beside_a_curve_is_an_average():
    raw = {"panels": {"D": {"x_label": "Cycle number", "y_label": "Capacity", "y_unit": "mAh",
                            "y2_label": "Coulombic efficiency", "y2_unit": "%"}},
           "series": [{"label": "Continuous protocol", "panel": "D", "y_axis": "right",
                       "property_fom": ["coulombic_efficiency"],
                       "data_points": [{"x": 1, "y": 99.4}, {"x": 50, "y": 99.5}]}],
           "annotated_values": [{"label": "Continuous protocol", "panel": "D",
                                 "property_fom": "coulombic_efficiency",
                                 "property_as_stated": "Li CE (overlined)", "value": "99.49%",
                                 "unit": "%", "statistic": "mean"}]}
    printed = _printed(normalize_vlm_result(raw))
    assert len(printed) == 1
    assert printed[0]["statistic"] == "average" and printed[0]["data_points"][0]["y"] == 99.49
    # A curve point that happens to read 99.49 is not the printed average.
    raw["series"][0]["data_points"].append({"x": 10, "y": 99.49})
    assert len(_printed(normalize_vlm_result(raw))) == 1


def test_limit_to_panels_drops_other_panels_printed_values():
    parsed = _s38_response()
    vlm_digitizer._limit_to_panels(parsed, ["b"])
    assert {a["panel"] for a in parsed["annotated_values"]} == {"B"}


def test_retry_does_not_mistake_a_printed_value_for_its_curve(tmp_path, monkeypatch):
    """The curve "A" is missing on the first read; its printed CE must not hide that."""
    from libs.figure import panel_inventory
    path = tmp_path / "Fig1.png"
    Image.new("RGB", (100, 100), "white").save(path)
    items = [{"label": "A", "axis": "left"}]
    monkeypatch.setattr(panel_inventory, "inventory",
                        lambda *args: {"a": {"region": (0, 0, 100, 100), "series": items}})
    calls = []

    def read(model, prompt, *args, **kw):
        calls.append(prompt)
        series = [] if len(calls) == 1 else [
            {"label": "A", "panel": "main", "data_points": [{"x": 0, "y": 0.1}, {"x": 1, "y": 0.2}]}]
        return json.dumps({"panels": {"main": {"x_label": "Time", "x_unit": "h",
                                               "y_label": "Voltage", "y_unit": "V"}},
                           "series": series,
                           "annotated_values": [{"label": "A", "property_fom": "coulombic_efficiency",
                                                 "property_as_stated": "Li CE", "value": 99.4,
                                                 "unit": "%"}]})

    monkeypatch.setattr(vlm_digitizer, "call_vlm", read)
    monkeypatch.setattr(vlm_digitizer, "_annotate_smiles", lambda *_: None)
    result = vlm_digitizer.digitize_figure_vlm(path, tmp_path, panel_inventory=True,
                                               recover_right_axis=False)
    assert len(calls) == 2
    kinds = sorted((bool(s.get("annotation")), s["label"]) for s in result["series"])
    assert kinds == [(False, "A"), (True, "A")]
    assert result["panel_inventory"]["a"]["missing_series"] == []
    printed = _printed(result)[0]
    assert printed["data_points"][0]["source"] == "printed_value"


def test_measurement_method_and_statistic_from_wording():
    aurbach = normalize_measurement({"property_fom": "coulombic_efficiency",
                                     "property_as_stated": "Li CE (Aurbach method)",
                                     "value": 99.82, "unit": "%"})
    assert aurbach["method"] == "Aurbach method" and "statistic" not in aurbach
    average = normalize_measurement({"property_fom": "coulombic_efficiency",
                                     "property_as_stated": "average Li CE", "value": 99.49,
                                     "unit": "%"})
    assert average["statistic"] == "average" and "method" not in average
    plain = normalize_measurement({"property_fom": "coulombic_efficiency",
                                   "property_as_stated": "Li CE", "value": 99.4, "unit": "%"})
    assert "method" not in plain and "statistic" not in plain
    assert statistic_of("bogus", "CE") is None
    assert method_of(None, "Li CE measured via the modified Aurbach method") == "modified Aurbach method"


PARAGRAPH = (
    "Based on this approach, we compared the performance of Cu||LFP pouch cells cycled under "
    "continuous operation (Fig. S7B) and under a discharge-aging protocol (Fig. S7C). "
    "As shown in Fig. S7D, the discharge-aging protocol leads to improved capacity retention. "
    "The increase in average Li CE from 99.49% to 99.55% correlates well with this improvement.")


def test_a_sentence_that_refers_back_gets_the_text_before_it():
    sentence = "The increase in average Li CE from 99.49% to 99.55% correlates well with this improvement."
    found = antecedents([PARAGRAPH], [sentence, "Cell X reached 99.9% Coulombic efficiency."])
    assert list(found) == [sentence]
    assert "discharge-aging protocol (Fig. S7C)" in found[sentence]
    assert "continuous operation" in found[sentence]

    class Capture:
        prompts = []

        def predict(self, prompt):
            self.prompts.append(prompt)
            return json.dumps({"rows": []})

    llm = Capture()
    mine_statements([sentence], llm=llm, preceding=found)
    assert '(context only -- the text before it: "' in llm.prompts[0]
    assert "continuous operation" in llm.prompts[0]


# 10.1038/s41467-025-64278-1: the sentence gives the average CE, the caption
# of the figure it cites gives the temperature and current density.
FIG4_CAPTION = ("Electrochemical properties of DCE41 and the interfacial chemistry of Zn metal. "
                "a Galvanostatic voltage profiles of the symmetrical Zn cells at 0.2 mA cm−2 and "
                "0.2 mA h cm−2 with a 20 h shelve for every 10 cycles at −60 °C. b CE performance of "
                "the asymmetrical Zn | |Cu cell at 0.2 mA cm−2 and 0.2 mA h cm−2 at −60 °C. "
                "c Galvanostatic voltage profiles of the symmetrical Zn cells at 0.2 mA cm−2 and "
                "0.2 mA h cm−2 at −70 °C. d Cross-sectional TEM image of Zn metal after 100 "
                "plating/stripping cycles. " + "e More panels described at length. " * 20)
CITING = ("As shown in Fig. 4b, the asymmetrical cell with DCE41 can exhibit a high average "
          "Coulombic efficiency (CE) of 99.56% and long Zn plating/stripping stability.")
SI_CITING = "The full battery delivers a high CE of 99.5% (Supplementary Fig. 50)."
CAPTIONS = [{"label": "Figure 4", "caption": FIG4_CAPTION},
            {"label": "Figure 5", "caption": "Electrochemical performance of full batteries."}]


def test_a_sentence_citing_a_figure_gets_the_cited_panel_of_its_caption():
    found = cited_captions([CITING, SI_CITING, "No figure here: 99.9% CE."], CAPTIONS, max_chars=400)
    # The main text's "Supplementary Fig. 50" is not the main paper's Figure 50.
    assert list(found) == [CITING]
    text = found[CITING]
    assert text.startswith("Fig. 4b: Electrochemical properties of DCE41")
    # Panel b survives although the whole caption is longer than the budget.
    assert "b CE performance of the asymmetrical Zn | |Cu cell at 0.2 mA cm−2 and 0.2 mA h cm−2 at −60 °C." in text
    assert "−70 °C" not in text and len(text) <= 400 + len("Fig. 4b: ")


def test_an_si_document_resolves_its_own_supplementary_figures():
    captions = [{"label": "Figure 50", "caption": "Cycling performance of Zn||PANI battery with DCE41 "
                 "at 0.5 A g-1 under -60 oC", "original_label": "Supplementary Fig. 50"}]
    found = cited_captions([SI_CITING, "In Fig. 50 of the main text, 99% CE."], captions, supplementary=True)
    assert found == {SI_CITING: "Supplementary Fig. 50: Cycling performance of Zn||PANI battery with "
                                "DCE41 at 0.5 A g-1 under -60 oC"}


def test_cited_caption_reaches_the_prompt_as_context():
    class Capture:
        prompts = []

        def predict(self, prompt):
            self.prompts.append(prompt)
            return json.dumps({"rows": []})

    llm = Capture()
    mine_statements([CITING], llm=llm, captions=cited_captions([CITING], CAPTIONS))
    assert '(context only -- caption of the cited figure: "Fig. 4b:' in llm.prompts[0]
    assert "Test conditions the sentence itself does not state" in llm.prompts[0]
