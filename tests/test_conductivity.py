"""A conductivity the paper calls electrical is never recorded as ionic."""

import json

import pytest

from libs.figure.conductivity import (
    CONDUCTIVITY_RULES, ELECTRICAL, caption_part, label_records, stated_conductivity,
)
from libs.figure.property_names import PROPERTY_FOMS, normalize_property_fom
from libs.figure.property_units import canonical_measurement
from libs.figure.vlm_digitizer import normalize_vlm_result
from libs.records.schema import normalize_records

# Fig. 4 of 10.1016/j.ssi.2019.02.007, which was recorded as ionic conductivity.
CAPTION = ("(a) Electrical conductivity of Na2.5Fe1.75(SO4)3 measured with an Au/ Na2.5Fe1.75(SO4)3/Au "
           "cell and (b) schematic crystal structure of Na2Fe2(SO4)3")


def figure(fom="ionic_conductivity", y_label="log σ/σ0", description=None, **series):
    return {"panels": {"a": {"x_label": "1000/T", "x_unit": "K^-1", "y_label": y_label,
                             "description": description, "property_fom": [fom]}},
            "series": [{"label": "sample", "panel": "a", "property_fom": [fom],
                        "data_points": [{"x": 1.5, "y": -3.9}], **series}]}


def labels(parsed, caption):
    out = normalize_vlm_result(parsed, caption)
    return out["panels"]["a"]["property_fom"], [s["property_fom"] for s in out["series"]]


@pytest.mark.parametrize("text,kind", [
    ("Electrical conductivity (σ)", ELECTRICAL), ("electric conductivity", ELECTRICAL),
    ("electrically conducting", ELECTRICAL), ("Electrical DC conductivity", ELECTRICAL),
    ("Ionic conductivity", "ionic_conductivity"), ("Li-ion conducting", "ionic_conductivity"),
    ("electronic conductivity", "electronic_conductivity"),
    ("Electrical conductivity of ionic liquid electrolytes", ELECTRICAL),
    ("ionic and electrical conductivity", None), ("conductivity", None), ("log σ", None),
    ("electric field and ionic strength", None), (None, None),
])
def test_stated_kind(text, kind):
    assert stated_conductivity(text) == kind


def test_nearest_decisive_text_wins():
    assert stated_conductivity("σ", "ionic conductivity", "electrical conductivity") == "ionic_conductivity"
    assert stated_conductivity("ionic/electrical conductivity", "electrical conductivity") == ELECTRICAL


@pytest.mark.parametrize("caption,panel,expected", [
    (CAPTION, "b", ("schematic crystal structure of Na2Fe2(SO4)3", "")),
    ("Properties. (a, b) Viscosity; (c) density", "b", ("Viscosity;", "Properties.")),
    ("Data (a–c) for salts and (d) for solvents", "B", ("for salts and", "Data")),
    ("Ionic (a) and electrical (b) conductivity", "a", ("and electrical", "Ionic")),
    ("Viscosity (a) and density (b).", "b", ("and density", "")),
    ("Transport. a Ionic conductivity. b Viscosity.", "a", ("Ionic conductivity.", "Transport.")),
    ("One plot only", "main", ("", "One plot only")),
])
def test_caption_part(caption, panel, expected):
    assert caption_part(caption, panel) == expected


class TestFigures:
    @pytest.mark.parametrize("fom", ["ionic_conductivity", "electronic_conductivity", "other", "conductivity"])
    def test_caption_overrides_the_model(self, fom):
        assert labels(figure(fom), CAPTION) == ([ELECTRICAL], [[ELECTRICAL]])

    def test_description_is_used_without_a_caption(self):
        parsed = figure(description="Arrhenius plot of electrical conductivity")
        assert labels(parsed, "") == ([ELECTRICAL], [[ELECTRICAL]])

    def test_axis_label_is_enough(self):
        assert labels(figure(y_label="Electrical conductivity"), "")[1] == [[ELECTRICAL]]

    @pytest.mark.parametrize("y_label,caption", [
        ("log σ", "(a) Ionic conductivity of the electrolyte and (b) electrical conductivity of the cathode"),
        ("Ionic conductivity", "(a) Electrical conductivity of the pellet"),
        ("Conductivity (mS/cm)", "Conductivity of LiPF6 in EC/DMC"),
    ])
    def test_ionic_stays_ionic(self, y_label, caption):
        assert labels(figure(y_label=y_label), caption) == (["ionic_conductivity"], [["ionic_conductivity"]])

    def test_a_series_can_name_its_own_kind(self):
        parsed = figure()
        parsed["series"].append({**parsed["series"][0], "label": "ionic conductivity"})
        assert labels(parsed, CAPTION)[1] == [[ELECTRICAL], ["ionic_conductivity"]]

    def test_two_axes_of_two_kinds_are_kept(self):
        parsed = figure()
        parsed["panels"]["a"].update(y_label="Electrical conductivity", y2_label="Ionic conductivity",
                                     property_fom=[ELECTRICAL, "ionic_conductivity"])
        parsed["series"] = [{**parsed["series"][0], "property_fom": [f], "y_axis": axis}
                            for f, axis in ((ELECTRICAL, "left"), ("ionic_conductivity", "right"))]
        assert labels(parsed, CAPTION) == ([ELECTRICAL, "ionic_conductivity"], [[ELECTRICAL], ["ionic_conductivity"]])

    def test_other_quantities_are_untouched(self):
        parsed = figure()
        parsed["annotated_values"] = [{"label": "Ea", "panel": "a", "property_fom": "activation_energy",
                                       "property_as_stated": "Ea", "value": 0.78, "unit": "eV"}]
        assert labels(parsed, CAPTION)[1] == [[ELECTRICAL], ["activation_energy"]]
        assert labels(figure("other", "log Z"), CAPTION)[1] == [["other"]]

    def test_a_stored_result_keeps_its_label(self):
        parsed = figure(description="Arrhenius plot of electrical conductivity")
        assert normalize_vlm_result(parsed)["series"][0]["property_fom"] == ["ionic_conductivity"]

    def test_digitizer_passes_the_caption(self, monkeypatch, tmp_path):
        from PIL import Image
        from libs.figure import vlm_digitizer as V
        image = tmp_path / "Figure4.png"
        Image.new("RGB", (60, 60), "white").save(image)
        monkeypatch.setenv("A_LIME_PANEL_CROP", "off")
        prompts = []
        monkeypatch.setattr(V, "call_vlm", lambda model, prompt, *a, **k: prompts.append(prompt) or json.dumps(figure()))
        result = V.digitize_figure_vlm(image, tmp_path / "out", caption_text=CAPTION, vlm_model="openai/test",
                                       target_panels=["a"])
        assert result["series"][0]["property_fom"] == [ELECTRICAL]
        assert CONDUCTIVITY_RULES in prompts[0]


def record(fom, stated, statement=None, unit="S/cm"):
    return {"rows": [{"label": "x", "statement": statement, "measurements": [
        {"property_fom": fom, "property_as_stated": stated, "value": 2.4e-8, "unit": unit}]}]}


class TestRecords:
    @pytest.mark.parametrize("fom,stated,statement,caption,expected", [
        ("ionic_conductivity", "Electrical conductivity (σ)", None, None, ELECTRICAL),
        ("electronic_conductivity", "Electrical conductivity (σ)", None, None, ELECTRICAL),
        ("ionic_conductivity", "σ", "The electrical conductivity σ is 2.4e-8 S/cm.", None, ELECTRICAL),
        (None, "Conductivity", None, "Electrical conductivity of the pellets", ELECTRICAL),
        ("ionic_conductivity", "ionic conductivity", None, "Electrical conductivity of the pellets", "ionic_conductivity"),
        ("ionic_conductivity", "conductivity", "The conductivity is 1 mS/cm.", None, "ionic_conductivity"),
        ("electronic_conductivity", "electronic conductivity", None, None, "electronic_conductivity"),
    ])
    def test_wording_decides(self, fom, stated, statement, caption, expected):
        out = normalize_records(label_records(record(fom, stated, statement), caption), {"kind": "table"}, method="t")
        measurement = out["rows"][0]["measurements"][0]
        assert measurement["property_fom"] == expected
        assert (measurement["canonical_value"], measurement["canonical_unit"]) == (2.4e-8, "S/cm")

    def test_activation_energy_of_electrical_conductivity_is_untouched(self):
        parsed = record("activation_energy", "activation energy of electrical conductivity", unit="eV")
        assert label_records(parsed)["rows"][0]["measurements"][0]["property_fom"] == "activation_energy"

    @pytest.mark.parametrize("parsed", [{}, {"rows": None}, {"rows": ["x", {"measurements": [None]}]}])
    def test_malformed_answers_pass_through(self, parsed):
        assert label_records(parsed) is parsed

    def test_statement_mining_uses_the_cited_caption(self):
        from libs.text.statements import mine_statements
        sentence = "As shown in Fig. 4a, the sample reaches a value of 2.4e-8 S/cm at room temperature."

        class LLM:
            def predict(self, prompt):
                assert CONDUCTIVITY_RULES in prompt
                return json.dumps(record("ionic_conductivity", "σ", sentence))
        out = mine_statements([sentence], llm=LLM(), captions={sentence: CAPTION})
        assert out["rows"][0]["measurements"][0]["property_fom"] == ELECTRICAL


def test_vocabulary_units_and_table_prompts():
    from libs.table.prompt import PROMPT_TABLE_TEXT, PROMPT_TABLE_VLM
    assert ELECTRICAL in PROPERTY_FOMS
    assert normalize_property_fom(["Electrical conductivity"])[0] == [ELECTRICAL]
    assert normalize_property_fom(None, "Electrical conductivity", "S/cm")[0] == [ELECTRICAL]
    assert canonical_measurement(ELECTRICAL, 1.9, "mS/cm") == (0.0019, "S/cm")
    assert CONDUCTIVITY_RULES in PROMPT_TABLE_TEXT and CONDUCTIVITY_RULES in PROMPT_TABLE_VLM
