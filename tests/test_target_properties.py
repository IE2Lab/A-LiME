"""Overpotential, activation energy and oxidative stability reach the extraction."""

import numpy as np
import pytest

from libs.caption.prompt import PROMPT_CAPTION
from libs.figure.cell_design import apply_condition_defaults
from libs.figure.panels import grow_past_frame
from libs.figure.property_names import normalize_property_fom
from libs.figure.vlm_digitizer import _normalize_panel
from libs.kg.builder import _series_warnings
from libs.text.statements import statement_score


@pytest.mark.parametrize("sentence", [
    "The ether electrolytes show much lower overpotential plateaus of ≈4 mV for DME and ≈8 mV for diglyme.",
    "The plating/stripping overpotentials for the carbonates range from ≈20 mV for EC:DMC to ≈50−100 mV for EC:DEC.",
    "The cell runs at an over-potential of 0.12 V.",
    "PC exhibited the maximum activation barrier (199 ± 17 meV).",
    "EC:DEC displayed an elevated diffusion energy barrier (≈200 meV).",
    "The activation energies fall from 0.35 eV to 0.21 eV.",
    "An activation energy of 24.3 kJ mol−1 was found for charge transfer.",
    "It has an oxidative stability of 4.5 V.",
])
def test_stated_value_is_a_candidate(sentence):
    assert statement_score(sentence) > 0


@pytest.mark.parametrize("sentence", [
    "Impedance spectra were collected with a 10 mV amplitude.",
    "A DC polarization of 10 mV was applied to the symmetric cell.",
    "The CIP state is the minimum and the energy barrier is around 5kBT (≈129 meV).",
    "The binding energy of Na+ with DME is −1.2 eV.",
    "Cells were cycled between 2.0 V and 4.0 V.",
])
def test_condition_or_other_quantity_is_not(sentence):
    assert statement_score(sentence) == 0


def test_activation_energy_gets_no_default_temperature():
    conditions = {"temperature": None}
    assert apply_condition_defaults(conditions, "activation_energy", None) == []
    assert conditions["temperature"] is None
    assert apply_condition_defaults(conditions, "viscosity", None) == ["temperature"]


def test_caption_prompt_names_the_properties_and_still_formats():
    prompt = PROMPT_CAPTION.format(captions="CAPTIONS")
    for name in ("Warburg", "Activation energy", "Oxidative stability", "Overpotential"):
        assert name in prompt
    assert "CAPTIONS" in prompt


def _plot(height=538, width=1000):
    """A framed plot (rows 50-450) with tick labels below and an axis title."""
    image = np.full((height, width), 255, dtype=np.uint8)
    image[50:452, [100, 101, 900, 901]] = 0
    image[[50, 51, 450, 451], 100:902] = 0
    image[465:485, 95:110] = 0
    image[500:520, 400:600] = 0
    return image


def test_box_that_cuts_the_plot_grows_to_its_axis():
    left, top, right, bottom = grow_past_frame(_plot(), (20, 0, 960, 216))
    assert (left, top, right) == (20, 0, 960)
    assert bottom >= 485                       # frame and tick labels are in


def test_box_that_cuts_the_top_grows_upwards():
    assert grow_past_frame(_plot(), (20, 250, 960, 538))[1] <= 50


@pytest.mark.parametrize("box", [(20, 0, 960, 538), (60, 30, 940, 490)])
def test_box_around_the_plot_is_kept(box):
    assert grow_past_frame(_plot(), box) == box


def test_photo_does_not_grow():
    image = np.zeros((500, 500), dtype=np.uint8)
    assert grow_past_frame(image, (100, 100, 300, 300)) == (100, 100, 300, 300)


@pytest.mark.parametrize("raw, expected", [
    ("S·s¹²", "S·s^1/2"), ("Ω s⁻¹²", "Ω s^-1/2"), ("mA s⁻¹", "mA s⁻¹"), ("cm² s⁻¹", "cm² s⁻¹"),
])
def test_half_power_keeps_its_slash(raw, expected):
    assert _normalize_panel({"y_label": "Warburg", "y_unit": raw})["y_unit"] == expected


@pytest.mark.parametrize("label, unit, expected", [
    ("1000/T (K)", "K", "K⁻¹"), ("10³ T⁻¹", "K", "K⁻¹"), ("1000/T (K⁻¹)", "K⁻¹", "K⁻¹"),
    ("Temperature (K)", "K", "K"), ("T / K", "K", "K"),
])
def test_reciprocal_temperature_is_not_in_kelvin(label, unit, expected):
    panel = _normalize_panel({"x_label": label, "x_unit": unit, "x_quantity": "temperature"})
    assert panel["x_unit"] == expected


def test_log_of_a_diffusion_coefficient_is_flagged():
    metrics = {"yMin": -12.0, "yMax": -10.0}
    assert "logarithm" in _series_warnings(["diffusion_coefficient"], metrics, {"y_label": "ln(D_w)"}, "left")[0]
    assert _series_warnings(["diffusion_coefficient"], {"yMin": 1e-6, "yMax": 2e-6},
                            {"y_label": "D", "y_unit": "cm2/s"}, "left") == []


@pytest.mark.parametrize("found, used", [
    # Every letter found, each in a region of its own: the letters decide.
    ({"a": (0, 0, 400, 200), "b": (0, 200, 400, 400)}, (0, 200, 400, 400)),
    # "a" was missed, so b's region may hold both panels: the model's box decides.
    ({"b": (0, 0, 400, 399)}, (0, 192, 400, 252)),
    # Both letters share one region: the model's box decides.
    ({"a": (0, 0, 400, 399), "b": (0, 0, 400, 399)}, (0, 192, 400, 252)),
])
def test_cut_off_model_box_does_not_replace_the_panel_its_letter_marks(tmp_path, monkeypatch, found, used):
    # Fig. 7c of 10.1021/acselectrochem.6c00442: the model boxed the top half
    # of the Warburg bars, and the bar heights were made up.
    from PIL import Image

    from libs.figure import panel_inventory, panels, vlm_digitizer
    path = tmp_path / "Figure7.png"
    Image.new("RGB", (400, 400), "white").save(path)
    monkeypatch.setattr(panel_inventory, "inventory",
                        lambda *args: {"b": {"region": (0, 193, 400, 246), "series": []}})
    monkeypatch.setattr(panels, "locate_panels",
                        lambda image, caption, wanted: {p: r for p, r in found.items() if p in wanted})
    monkeypatch.setattr(vlm_digitizer, "call_vlm", lambda *a, **k: (
        '{"panels": {"b": {}}, "series": [{"label": "DME", "panel": "b", "data_points": [{"x": 1, "y": 2}]}]}'))
    monkeypatch.setattr(vlm_digitizer, "_annotate_smiles", lambda *_: None)
    result = vlm_digitizer.digitize_figure_vlm(path, tmp_path, caption_text="(a) one (b) two", panel_inventory=True,
                                               recover_right_axis=False, target_panels=["b"])
    assert tuple(result["panel_regions"]["b"]) == used


@pytest.mark.parametrize("stated, label, unit, expected", [
    ("other", "Warburg (S·s^1/2)", "S·s^1/2", "warburg_coefficient"),
    ("diffusion_coefficient", "Warburg (S·s^1/2)", "S·s^1/2", "warburg_coefficient"),
    (None, "σ_w", "Ω s^-1/2", "warburg_coefficient"),
    ("diffusion_coefficient", "Warburg diffusion coefficient (cm2/s)", "cm²/s", "diffusion_coefficient"),
    (None, "Warburg diffusion coefficient", "cm2 s-1", "diffusion_coefficient"),
    ("diffusion_coefficient", "ln(D_W)", None, "diffusion_coefficient"),
    (None, "Warburg impedance", "Ω", "impedance"),
])
def test_warburg_coefficient_is_not_a_diffusion_coefficient(stated, label, unit, expected):
    assert normalize_property_fom(stated, label, unit)[0] == [expected]


def _recipe(solvents, concentration=1.0):
    return {"label": None, "evidence": {"quote": "q"}, "electrolyte": {
        "salts": [{"name": "NaPF6", "concentration": concentration, "unit": "M"}],
        "solvents": [{"name": n, "amount": 1.0, "unit": "w:w"} for n in solvents], "additives": [], "fillers": []}}


@pytest.mark.parametrize("definitions, fom, solvents, extra, salts", [
    # The paper's only salt recipe, and one electrolyte with this solvent.
    ([("DME",), ("EC", "DEC")], "overpotential", ["DME"], {}, ["NaPF6"]),
    ([("DME",), ("EC", "DEC")], "activation_energy", ["DEC", "EC"], {}, ["NaPF6"]),
    # No electrolyte with exactly these solvents.
    ([("DME",), ("EC", "DEC")], "overpotential", ["EC"], {}, []),
    # The neat solvent has a viscosity too.
    ([("DME",), ("EC", "DEC")], "viscosity", ["DME"], {}, []),
    # Two concentrations in the paper: which one is not stated.
    ([("DME",), ("EC", "DEC", 3.0)], "overpotential", ["DME"], {}, []),
    # Another paper's value.
    ([("DME",), ("EC", "DEC")], "overpotential", ["DME"], {"is_this_work": False}, []),
])
def test_solvent_only_record_gets_the_papers_one_recipe(definitions, fom, solvents, extra, salts):
    from libs.formulations import apply_formulations
    context = {"doi": "10.1/x", "definitions": [
        _recipe([n for n in d if isinstance(n, str)], *[c for c in d if isinstance(c, float)]) for d in definitions]}
    record = {"label": "/".join(solvents), "measurements": [{"property_fom": fom, "value": 4, "unit": "mV"}],
              "electrolyte": {"solvents": [{"name": n, "amount": None, "unit": None} for n in solvents],
                              "salts": [], "additives": [], "fillers": []}, **extra}
    apply_formulations({"doi": "10.1/x", "text_measurements": {"series": [record]}}, context, validate_roles=False)
    assert [s["name"] for s in record["electrolyte"]["salts"]] == salts


@pytest.mark.parametrize("statement, salt, expected", [
    ("Electrolytes (1.0 M unless otherwise stated) were prepared in a glovebox.", [], 1.0),
    ("Electrolytes (2 M unless noted otherwise) were prepared.", [], 2.0),
    # The record may name the salt without its concentration.
    ("Electrolytes (1.0 M unless otherwise stated) were prepared.", [{"name": "NaPF6"}], 1.0),
    ("Electrolytes (1.0 M unless otherwise stated) were prepared.", [{"name": "NaFSI"}], None),
    ("Electrolytes (0.5 M unless otherwise stated) were prepared.", [], None),
    ("Electrolytes at 1.0 M and 2.0 M were prepared.", [], None),
])
def test_stated_default_concentration_picks_the_recipe(statement, salt, expected):
    from libs.formulations import apply_formulations, scan_formulations
    context = scan_formulations([statement], doi="10.1/x")
    context["definitions"] = [_recipe(["DME"]), _recipe(["DME"], 2.0), _recipe(["PC"]), _recipe(["PC"], 2.0)]
    record = {"label": "DME", "measurements": [{"property_fom": "overpotential", "value": 4, "unit": "mV"}],
              "electrolyte": {"solvents": [{"name": "DME"}], "salts": salt, "additives": [], "fillers": []}}
    apply_formulations({"doi": "10.1/x", "text_measurements": {"series": [record]}}, context, validate_roles=False)
    assert next((s.get("concentration") for s in record["electrolyte"]["salts"]), None) == expected


@pytest.mark.parametrize("quote, basis", [
    ("1 M NaPF6 in 1:1 wt/wt EC:DMC", {"mass"}),
    ("EC:DMC (1:1 w/w)", {"mass"}),
    ("EC:DMC (1:1 vol/vol)", {"volume"}),
    ("EC:DMC (1:1 v/v)", {"volume"}),
    ("1:1 EC:DMC", set()),
])
def test_ratio_basis_spellings(quote, basis):
    from libs.recipes import _bases
    assert _bases(quote, [("EC", 1.0), ("DMC", 1.0)]) == basis
