"""Solubility: units, the mole-fraction conversion, photo captions, and the graph.

Everything is offline: densities and SMILES are supplied, models are fakes.
"""

import json

import pytest

from libs.figure.property_names import PROPERTY_FOMS, normalize_property_fom
from libs.figure.property_units import canonical_measurement
from libs.figure.vlm_digitizer import normalize_vlm_result
from libs.kg import build_paper_graph, observation_rows
from libs.records import normalize_measurement, normalize_records
from libs.repair.units.diagnostics import REPAIRABLE, inspect_quantity
from libs.solubility import photos
from libs.text.statements import statement_score
from libs.unit import DensityLookup, annotate_solubility, convert_electrolyte, convert_solubility
from libs.unit.solubility import blend_from_axis, find_solute
from libs.unit.units import classify_unit, on_basis, split_basis

SMILES = {"NaFSI": "[Na+].[N-](S(=O)(=O)F)S(=O)(=O)F", "DME": "COCCOC", "ACN": "CC#N",
          "EMC": "CCOC(=O)OC", "LiNO3": "[Li+].[O-][N+](=O)[O-]", "TTE": "FC(F)C(F)(F)COC(F)(F)C(F)F"}
MW_NAFSI, MW_ACN = 203.12, 41.053
RHO = {"NaFSI": 2.4, "DME": 0.86285, "ACN": 0.786, "EMC": 1.006, "LiNO3": 2.38, "TTE": 1.53}


@pytest.fixture
def densities():
    return DensityLookup(RHO, table_path=None, cache_path=None, online=False)


def item(name, **fields):
    return {"name": name, "SMILES": SMILES[name], **fields}


def electrolyte(*solvents, salt="NaFSI"):
    return {"solvents": [item(s) for s in solvents], "salts": [item(salt)] if salt else [],
            "additives": [], "fillers": []}


def measurement(value, unit, **fields):
    return {"property_fom": "solubility", "value": value, "unit": unit, "canonical_value": None,
            "canonical_unit": None, "warnings": [], "conditions": {}, **fields}


# ── Units ─────────────────────────────────────────────────────────────────

class TestUnits:
    @pytest.mark.parametrize("unit, kind, scale", [
        ("g/100 mL", "mass_concentration", 10.0), ("g 100 mL−1", "mass_concentration", 10.0),
        ("g per 100 mL", "mass_concentration", 10.0), ("g/100 g", "mass_per_mass", 0.01),
        ("mg/g", "mass_per_mass", 1e-3), ("g/L", "mass_concentration", 1.0)])
    def test_solubility_units_are_classified(self, unit, kind, scale):
        spec = classify_unit(unit)
        assert (spec.kind, spec.scale) == (kind, pytest.approx(scale))

    def test_basis_word_is_split_from_the_unit(self):
        assert split_basis("g/100 mL of solvent") == ("g/100 mL", "solvent")
        assert split_basis("mol/L solution") == ("mol/L", "solution")
        assert split_basis("M") == ("M", None)

    def test_basis_changes_what_the_number_states(self):
        assert on_basis(classify_unit("g/100 mL"), "solvent").kind == "mass_per_solvent_volume"
        assert on_basis(classify_unit("M"), "solvent").kind == "moles_per_solvent_volume"
        assert on_basis(classify_unit("g/100 g"), "solvent").kind == "mass_per_solvent_mass"
        assert on_basis(classify_unit("g/100 g"), "solution").kind == "mass_fraction"
        assert on_basis(classify_unit("M"), "solution").kind == "molarity"


class TestSolverSolventBasis:
    def test_grams_per_100_ml_of_solvent_needs_no_solution_density(self, densities):
        mixture = electrolyte("ACN")
        mixture["salts"][0].update(concentration=204.1, unit="g/100 mL", basis="solvent")
        result = convert_electrolyte(mixture, densities=densities)
        salt, solvent = 204.1 / MW_NAFSI, 100 * RHO["ACN"] / MW_ACN
        assert result.status == "ok" and result.electrolyte_density_source is None
        assert result.mol_fractions()["NaFSI"] == pytest.approx(salt / (salt + solvent), rel=1e-4)

    def test_per_solvent_mass_equals_the_equivalent_weight_percent(self, densities):
        def fraction(value, unit, **extra):
            mixture = electrolyte("EMC")
            mixture["salts"][0].update(concentration=value, unit=unit, **extra)
            return convert_electrolyte(mixture, densities=densities).mol_fractions()["NaFSI"]
        assert fraction(25, "g/100 g", basis="solvent") == pytest.approx(fraction(20, "wt%"))
        assert fraction(25, "g/100 g solvent") == pytest.approx(fraction(20, "wt%"))
        assert fraction(25, "g/100 g", basis="solution") == pytest.approx(fraction(25, "wt%"))

    def test_g_per_g_without_a_basis_is_not_guessed_by_the_solver(self, densities):
        mixture = electrolyte("EMC")
        mixture["salts"][0].update(concentration=25, unit="g/100 g")
        result = convert_electrolyte(mixture, densities=densities)
        assert result.status != "ok"
        assert "solvent or of solution" in result.components[1].issue


# ── Conversion ────────────────────────────────────────────────────────────

class TestConversion:
    def test_molarity_beside_it_shows_g_per_100_ml_is_per_solvent(self, densities):
        """The published figure: 5.42 M printed with 204.1 g/100 mL (of solvent)."""
        block = convert_solubility(electrolyte("ACN"), measurement(204.1, "g/100 mL"),
                                   sibling_molarity=5.42, densities=densities)
        assert (block["status"], block["basis"], block["basis_source"]) == \
            ("ok", "solvent", "molarity_cross_check")
        assert block["method"] == "solvent_density" and not block["warnings"]
        assert block["mol_fraction"] == pytest.approx(0.3442, abs=5e-4)

    def test_molarity_beside_it_shows_g_per_100_ml_is_per_solution(self, densities):
        block = convert_solubility(electrolyte("EMC"), measurement(1.09 * MW_NAFSI / 10, "g/100 mL"),
                                   sibling_molarity=1.09, densities=densities)
        assert (block["basis"], block["basis_source"]) == ("solution", "matches_molarity")
        assert block["method"] == "electrolyte_density:ideal_mixing"

    def test_unstated_basis_is_assumed_and_flagged(self, densities):
        block = convert_solubility(electrolyte("EMC"), measurement(24.5, "g/100 mL"), densities=densities)
        assert (block["basis"], block["basis_source"]) == ("solvent", "assumed")
        assert any("per amount of solvent or of solution" in w for w in block["warnings"])
        per_litre = convert_solubility(electrolyte("EMC"), measurement(200, "g/L"), densities=densities)
        assert (per_litre["basis"], per_litre["basis_source"]) == ("solution", "assumed")

    def test_stated_basis_needs_no_assumption(self, densities):
        for fields in ({"basis": "solvent"}, {"property_as_stated": "Solubility (g per 100 mL of solvent)"}):
            block = convert_solubility(electrolyte("EMC"), measurement(24.5, "g/100 mL", **fields),
                                       densities=densities)
            assert (block["basis"], block["basis_source"], block["warnings"]) == ("solvent", "stated", [])

    def test_a_number_matching_neither_reading_is_flagged(self, densities):
        block = convert_solubility(electrolyte("ACN"), measurement(60.0, "g/100 mL"),
                                   sibling_molarity=5.42, densities=densities)
        assert block["basis_source"] == "assumed"
        assert any("matches neither reading" in w for w in block["warnings"])

    @pytest.mark.parametrize("value, unit, basis, method", [
        (5.42, "M", "solution", "electrolyte_density:ideal_mixing"),
        (1.5, "m", "solvent", "composition_only"),
        (20, "wt%", "solution", "composition_only"),
        (11, "mol%", "solution", "reported_mole_fraction")])
    def test_units_with_a_defined_basis(self, densities, value, unit, basis, method):
        block = convert_solubility(electrolyte("EMC"), measurement(value, unit), densities=densities)
        assert (block["status"], block["basis"], block["basis_source"], block["method"]) == \
            ("ok", basis, "unit_definition", method)
        assert 0 < block["mol_fraction"] < 1

    def test_reported_density_replaces_ideal_mixing(self, densities):
        ideal = convert_solubility(electrolyte("ACN"), measurement(5.42, "M"), densities=densities)
        measured = convert_solubility(electrolyte("ACN"), measurement(5.42, "M"), densities=densities,
                                      reported_density=1.45)
        assert measured["method"] == "electrolyte_density:reported"
        assert measured["mol_fraction"] > ideal["mol_fraction"]  # lighter solution, less solvent

    def test_unknown_solvent_ratio_is_left_unconverted(self, densities):
        block = convert_solubility(electrolyte("EMC", "DME"), measurement(1.09, "M"), densities=densities)
        assert block["status"] == "unresolved" and block["mol_fraction"] is None and block["issue"]

    def test_absolute_amounts_and_missing_units_are_not_concentrations(self, densities):
        for unit in ("g", None):
            block = convert_solubility(electrolyte("EMC"), measurement(2, unit), densities=densities)
            assert block["status"] == "unresolved"

    def test_solute_not_listed_in_the_electrolyte(self, densities):
        mixture = electrolyte("DME", salt=None)
        block = convert_solubility(mixture, measurement(0.8, "M", solute="LiNO3"), densities=densities,
                                   smiles_resolver=SMILES.get)
        assert block["status"] == "ok" and block["solute"] == "LiNO3"

    def test_a_liquid_dissolving_in_a_liquid(self, densities):
        mixture = {"solvents": [item("TTE"), item("DME")], "salts": [], "additives": [], "fillers": []}
        block = convert_solubility(mixture, measurement(30, "wt%", property_as_stated="Solubility of TTE"),
                                   densities=densities)
        assert (block["status"], block["solute"]) == ("ok", "TTE")

    def test_solute_is_never_guessed_between_two_salts(self):
        mixture = electrolyte("DME")
        mixture["salts"].append(item("LiNO3"))
        assert find_solute(mixture) is None
        assert find_solute(mixture, texts=("Solubility of LiNO3 (M)",))[1] == "LiNO3"
        assert find_solute(mixture, "NaFSI")[1] == "NaFSI"


class TestAnnotate:
    def doc(self):
        rows = [{"electrolyte": electrolyte("ACN"),
                 "measurements": [measurement(5.42, "M"), measurement(204.1, "g/100 mL"),
                                  measurement(3, "M", qualifier="minimum")]}]
        return {"table_extraction": [{"rows": rows}]}

    def test_rows_get_a_mole_fraction_beside_the_reported_value(self, densities):
        doc = self.doc()
        assert annotate_solubility(doc, densities=densities) == {"ok": 3}
        molar, per_solvent, bound = doc["table_extraction"][0]["rows"][0]["measurements"]
        assert (molar["value"], molar["unit"]) == (5.42, "M")
        assert molar["canonical_unit"] == per_solvent["canonical_unit"] == "mole fraction"
        # Two units, one sample: the two routes agree to well under 1 %.
        assert molar["canonical_value"] == pytest.approx(per_solvent["canonical_value"], rel=5e-3)
        assert per_solvent["solubility"]["basis_source"] == "molarity_cross_check"
        # The bound is not the saturation value, so it is not used as the cross-check.
        assert bound["qualifier"] == "minimum" and bound["canonical_value"] < molar["canonical_value"]

    def test_rerun_is_idempotent_and_clears_a_stale_value(self, densities):
        doc = self.doc()
        doc["table_extraction"][0]["rows"][0]["measurements"] = [measurement(24.5, "g/100 mL")]
        annotate_solubility(doc, densities=densities)
        first = json.dumps(doc, sort_keys=True)
        annotate_solubility(doc, densities=densities)
        assert json.dumps(doc, sort_keys=True) == first
        only = doc["table_extraction"][0]["rows"][0]["measurements"][0]
        assert len(only["warnings"]) == 1
        only["unit"] = "g"
        annotate_solubility(doc, densities=densities)
        assert only["canonical_value"] is None and only["warnings"] == []


class TestCurves:
    def figure(self, x_label="Molar % of DME in solvent", x_quantity="composition"):
        figure = normalize_vlm_result({
            "shared": {"electrolyte": {"solvents": [{"name": "DME"}, {"name": "ACN"}],
                                       "salts": [{"name": "NaFSI"}]}},
            "panels": {"a": {"property_fom": ["solubility"], "y_label": "Solubility (M)", "y_unit": "M",
                             "x_quantity": x_quantity, "x_label": x_label, "x_unit": "%"}},
            "series": [{"label": "Observed Solubility", "panel": "a",
                        "data_points": [{"x": 0, "y": 5.42}, {"x": 36, "y": 4.85}, {"x": 100, "y": 4.46}]}]})
        for category in ("solvents", "salts"):
            for entry in figure["series"][0]["electrolyte"][category]:
                entry["SMILES"] = SMILES[entry["name"]]
        return figure

    def test_each_point_uses_the_blend_its_x_states(self, densities):
        figure = self.figure()
        assert annotate_solubility({"graph_digitization": {"Figure1": figure}}, densities=densities) == {"ok": 1}
        series = figure["series"][0]
        fractions = [p["canonical_y"] for p in series["data_points"]]
        pure_acn = convert_solubility(electrolyte("ACN"), measurement(5.42, "M"), densities=densities)
        pure_dme = convert_solubility(electrolyte("DME"), measurement(4.46, "M"), densities=densities)
        assert fractions[0] == pytest.approx(pure_acn["mol_fraction"])
        assert fractions[2] == pytest.approx(pure_dme["mol_fraction"])
        assert fractions[0] < fractions[1] < fractions[2]
        assert series["solubility"]["points_converted"] == 3
        assert all(p["canonical_unit"] == "mole fraction" for p in series["data_points"])

    def test_blend_is_read_only_from_an_unambiguous_axis(self):
        solvents = [item("DME"), item("ACN")]
        blend = blend_from_axis({"x_label": "Molar % of DME in solvent", "x_unit": "%"}, solvents)
        assert [(s["name"], s["amount"], s["unit"]) for s in blend(36)] == \
            [("DME", 0.36, "mol:mol"), ("ACN", 0.64, "mol:mol")]
        assert [s["name"] for s in blend(0)] == ["ACN"] and blend(120) is None
        assert blend_from_axis({"x_label": "DME content", "x_unit": "%"}, solvents) is None
        assert blend_from_axis({"x_label": "vol% of DME and ACN", "x_unit": "%"}, solvents) is None
        assert blend_from_axis({"x_label": "vol% DME", "x_unit": "%"}, solvents[:1]) is None

    def test_a_varying_mixture_the_axis_does_not_pin_down_is_not_converted(self, densities):
        figure = self.figure(x_label="Composition")
        annotate_solubility({"graph_digitization": {"Figure1": figure}}, densities=densities)
        series = figure["series"][0]
        assert series["solubility"]["status"] == "unresolved"
        assert all("canonical_y" not in p for p in series["data_points"])


class TestStackedMolarPercentBars:
    """10.1021/acscentsci.5c01711, Figure S13: LiFSI, LiBETI and solvent stacked in mol%."""

    LIBETI = "[Li+].O=S(=O)([N-]S(=O)(=O)C(F)(F)C(F)(F)F)C(F)(F)C(F)(F)F"
    PANEL = {"y_label": "Molar percentage", "y_unit": "%", "x_quantity": "category",
             "description": "Molar percentage of components at maximum LiBETI solubility"}

    def segment(self, legend, value, salts=("LiFSI", "LiBETI"), **panel):
        smiles = {"LiFSI": "[Li+].[N-](S(=O)(=O)F)S(=O)(=O)F", "LiBETI": self.LIBETI}
        series = {"label": "Ely2", "source_series_label": legend, "panel": "main", "y_axis": "left",
                  "property_fom": ["solubility"], "x_quantity": "category",
                  "electrolyte": {"solvents": [{**item("DME"), "amount": 1.0, "unit": "mol:mol"},
                                               {**item("TTE"), "amount": 1.0, "unit": "mol:mol"}],
                                  "salts": [{"name": n, "SMILES": smiles[n], "concentration": None,
                                             "unit": None} for n in salts]},
                  "data_points": [{"x": "Ely2", "y": value}]}
        return series, {"graph_digitization": {"FigureS13": {
            "panels": {"main": {**self.PANEL, **panel}}, "series": [series]}}}

    def test_the_axis_name_makes_a_bare_percent_molar(self, densities):
        series, doc = self.segment("LiBETI", 20.5)
        assert annotate_solubility(doc, densities=densities) == {"ok": 1}
        assert series["data_points"][0]["canonical_y"] == pytest.approx(0.205)
        assert series["solubility"]["solute"] == "LiBETI"
        assert not any("wt%" in a for a in series["solubility"]["assumptions"])

    def test_an_axis_naming_no_share_keeps_the_weight_reading(self, densities):
        series, doc = self.segment("LiBETI", 20.5, y_label="Solubility")
        annotate_solubility(doc, densities=densities)
        assert "LiBETI: bare % read as wt%" in series["solubility"]["assumptions"]
        assert series["data_points"][0]["canonical_y"] != pytest.approx(0.205)

    def test_a_co_salt_segment_is_not_the_other_salts_solubility(self, densities):
        series, doc = self.segment("LiFSI", 4.8)
        assert annotate_solubility(doc, densities=densities) == {"unresolved": 1}
        assert "amount of LiFSI" in series["solubility"]["issue"]
        assert "canonical_y" not in series["data_points"][0]

    def test_an_empty_segment_is_not_given_to_the_only_salt(self, densities, monkeypatch):
        monkeypatch.setattr("libs.unit.solubility._local_smiles", {"LiBETI": self.LIBETI}.get)
        series, doc = self.segment("LiBETI", 0, salts=("LiFSI",))
        assert annotate_solubility(doc, densities=densities) == {"unresolved": 1}
        assert series["solubility"]["issue"] == "LiBETI is not a component of this sample"
        series, doc = self.segment("LiFSI", 6.0, salts=("LiFSI",))
        annotate_solubility(doc, densities=densities)
        assert series["data_points"][0]["canonical_y"] == pytest.approx(0.06)

    def test_a_table_heading_names_the_share_too(self, densities):
        block = convert_solubility(electrolyte("DME"),
                                   measurement(12, "%", property_as_stated="Solubility (molar percentage)"),
                                   densities=densities)
        assert (block["mol_fraction"], block["method"]) == (pytest.approx(0.12), "reported_mole_fraction")


def test_libeti_is_registered_without_a_counter_molecule():
    from rdkit import Chem
    from libs.SMILES.local_lookup import lookup_local_smiles
    assert Chem.CanonSmiles(lookup_local_smiles("LiBETI")) == Chem.CanonSmiles(TestStackedMolarPercentBars.LIBETI)


# ── Vocabulary, records, the unit-repair agent, text harvesting ───────────

def test_vocabulary_and_record_fields():
    assert "solubility" in PROPERTY_FOMS
    assert normalize_property_fom(None, "Solubility limit", "mol/L")[0] == ["solubility"]
    kept = normalize_measurement({"property_fom": "solubility", "value": 3, "unit": "M",
                                  "solute": " NaFSI ", "basis": "Solvent", "value_as_stated": "<3 M"})
    assert (kept["solute"], kept["basis"], kept["qualifier"]) == ("NaFSI", "solvent", "maximum")
    other = normalize_measurement({"property_fom": "viscosity", "value": 3, "unit": "mPa s", "basis": "x"})
    assert "basis" not in other and "solute" not in other


def test_solubility_units_never_reach_the_unit_repair_agent():
    """A "5 M" solubility has no unit-only canonical form; that must not look like a broken unit."""
    assert canonical_measurement("solubility", 5.4, "M") == (None, None)
    issues = inspect_quantity({"property_fom": "solubility", "value": 5.4, "unit": "M"})
    assert not set(issues) & REPAIRABLE


@pytest.mark.parametrize("sentence, expected", [
    ("The solubility of LiNO3 in DME is only 0.8 M at room temperature.", 1),
    ("NaFSI is soluble up to 5.4 M in acetonitrile.", 1),
    ("LiNO3 cannot be fully dissolved in carbonate solvents beyond 0.1 M.", 1),
    # No "solubility"/"soluble up to": the limit is told by what went clear and what did not
    # (10.1021/acsaem.0c00522).
    ("The maximum concentration of NaBOB in TMP, that is 0.5 M, was achieved as a clear solution "
     "after both heating and rigorous stirring while a 0.6 M sample remained turbid after an "
     "identical treatment.", 1),
    ("The solutions of 0.3, 0.4, 0.5 M, and above required heating (\u223c60 \u00b0C) to dissolve, "
     "while 0.6 M solution remained turbid even after heating.", 1),
    ("A 0.6 M sample remained turbid after stirring.", 1),
    ("Solutions of 0.3 M and above required heating to dissolve.", 1),
    ("Even at 0.1 M, a large amount of undissolved Li salt can be observed at the bottom.", 1),
    ("The mixture turned turbid when 1 M HCl was added.", 0),
    ("At the highest concentration (3.4 M), Li deposition proceeded at 0.40 V.", 0),
    ("The maximum concentration investigated was 16 m for LiTFSI/ACN.", 0),
    ("The salt was dissolved in ethanol to obtain a 0.1 M transparent solution.", 0),
    ("The electrolyte was prepared by dissolving 1 M LiPF6 in EC/DEC (1:1 by volume).", 0),
    ("The solubility of polysulfides is suppressed in this electrolyte.", 0),
    ("The precipitate was washed with 1 M HCl.", 0)])
def test_only_solubility_sentences_with_a_concentration_are_harvested(sentence, expected):
    assert statement_score(sentence) == expected


# ── Photographs ───────────────────────────────────────────────────────────

CAPTIONS = [
    {"label": "Figure 1", "caption": "Schematic of the cell. a Photograph of the pouch cell."},
    {"label": "Figure 2", "caption": "SEM images of Li after 50 cycles in 1 M LiPF6 EC/DEC. "
                                     "Digital photos of the separators."},
    {"label": "Figure S3", "caption": "Optical photographs of (b) 2 M and (c) 3 M NaFSI in EMC. The salt "
                                      "is fully dissolved at 2 M while undissolved salt remains at 3 M."},
    {"label": "Figure S4", "caption": "Digital photos of LiNO3 in DME at different concentrations."},
    {"label": "Figure 5", "caption": "Photographs of the cycled Li anodes showing dissolution of polysulfides."},
    {"label": "Figure 6", "caption": "Cycling performance at 1 C of Li||NMC811 cells with 1 M LiFSI."},
    {"label": "Figure 7", "caption": "Photographs of a transparent solution of the polymer and the cast membrane."},
]
TEXTS = ["As shown in Fig. S4, LiNO3 cannot be fully dissolved in DME at 1 M. Figure 5 shows the anodes."]


def photo_answer(*extra):
    def row(label, panel, value, qualifier, observation, figure="S3"):
        return {"label": label, "figure": figure, "panel": panel,
                "subject": {"type": "electrolyte_formulation", "name": label},
                "statement": "The salt is fully dissolved at 2 M while undissolved salt remains at 3 M.",
                "electrolyte": {"solvents": [{"name": "EMC"}], "salts": [{"name": "NaFSI"}]},
                "measurements": [{"property_fom": "solubility", "value": value, "unit": "M",
                                  "solute": "NaFSI", "qualifier": qualifier, "observation": observation}]}
    return json.dumps({"rows": [row("2 M NaFSI in EMC", "b", 2, "minimum", "dissolved"),
                                row("3 M NaFSI in EMC", "c", 3, "maximum", "undissolved"), *extra]})


class FakeLLM:
    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def predict(self, prompt):
        self.prompts.append(prompt)
        return self.answer


@pytest.fixture
def no_smiles_lookup(monkeypatch):
    monkeypatch.setattr(photos, "annotate_smiles", lambda *a, **k: None)


class TestPhotoGate:
    def test_only_dissolution_photographs_with_a_concentration_pass(self):
        found = photos.find_candidates(CAPTIONS, TEXTS, limit=10)
        assert [c["figure"] for c in found] == ["S3", "S4"]
        assert found[1]["sentences"] == ["As shown in Fig. S4, LiNO3 cannot be fully dissolved in DME at 1 M."]

    def test_the_cap_bounds_the_work_per_paper(self, monkeypatch):
        assert len(photos.find_candidates(CAPTIONS, TEXTS, limit=1)) == 1
        monkeypatch.setenv("A_LIME_SOLUBILITY_PHOTO_MAX", "0")
        assert photos.find_candidates(CAPTIONS, TEXTS) == []

    def test_no_model_is_called_when_no_caption_passes(self, tmp_path):
        llm = FakeLLM(photo_answer())
        calls = []
        result = photos.mine_photo_solubility(tmp_path, [], llm=llm, vlm_model="m", mode="check",
                                              captions=CAPTIONS[:2] + CAPTIONS[4:],
                                              vlm=lambda *a: calls.append(a))
        assert result is None and llm.prompts == [] and calls == []

    def test_off_mode_does_nothing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("A_LIME_SOLUBILITY_PHOTOS", "off")
        llm = FakeLLM(photo_answer())
        assert photos.mine_photo_solubility(tmp_path, TEXTS, llm=llm, captions=CAPTIONS) is None
        assert llm.prompts == []


class TestPhotoRecords:
    def mine(self, tmp_path, seen, mode="check", answer=None, image=True):
        if image:
            (tmp_path / "FigureS3.png").write_bytes(b"png")
        llm = FakeLLM(answer or photo_answer())
        calls = []

        def vlm(prompt, path):
            calls.append((prompt, path.name))
            return json.dumps({"panels": seen})
        result = photos.mine_photo_solubility(tmp_path, TEXTS, llm=llm, vlm_model="ollama/vision",
                                              mode=mode, captions=CAPTIONS, vlm=vlm)
        return result, llm, calls

    def test_outcomes_come_from_the_caption_as_bounds(self, tmp_path, no_smiles_lookup):
        result, llm, calls = self.mine(tmp_path, {"b": "clear", "c": "undissolved"})
        assert len(llm.prompts) == 1 and "Figure S3 caption" in llm.prompts[0]
        assert "Figure S4 caption" in llm.prompts[0] and "Figure 1 caption" not in llm.prompts[0]
        assert [name for _prompt, name in calls] == ["FigureS3.png"]  # one look, both panels
        dissolved, undissolved = result["rows"]
        assert [(r["measurements"][0]["value"], r["measurements"][0]["qualifier"]) for r in result["rows"]] == \
            [(2.0, "minimum"), (3.0, "maximum")]
        assert dissolved["figure_evidence"]["photo_check"] == \
            {"model": "ollama/vision", "appearance": "clear", "agrees": True}
        assert undissolved["figure_evidence"]["photo_check"]["agrees"] is True
        assert not dissolved["measurements"][0]["warnings"]
        assert result["source"]["photo_solubility"] == {
            "mode": "check", "figures_considered": ["S3", "S4"], "text_calls": 1, "vision_calls": 1}

    def test_a_disagreeing_photograph_flags_but_never_changes_the_value(self, tmp_path, no_smiles_lookup):
        result, _llm, _calls = self.mine(tmp_path, {"b": "clear", "c": "clear"})
        undissolved = result["rows"][1]
        value = undissolved["measurements"][0]
        assert (value["value"], value["qualifier"]) == (3.0, "maximum")
        assert undissolved["figure_evidence"]["photo_check"]["agrees"] is False
        assert any("Photo cross-check disagrees" in w for w in value["warnings"])

    def test_an_unclear_or_missing_photograph_is_no_verdict(self, tmp_path, no_smiles_lookup):
        result, _llm, _calls = self.mine(tmp_path, {"b": "unclear"})
        assert [r["figure_evidence"]["photo_check"]["agrees"] for r in result["rows"]] == [None, None]
        assert not any(r["measurements"][0]["warnings"] for r in result["rows"])
        result, _llm, calls = self.mine(tmp_path / "x", {}, image=False)
        assert calls == [] and result["rows"][0]["figure_evidence"]["photo_check"]["note"] == "image not found"

    def test_caption_mode_makes_no_vision_call(self, tmp_path, no_smiles_lookup):
        result, _llm, calls = self.mine(tmp_path, {"b": "clear"}, mode="caption")
        assert calls == [] and result["source"]["photo_solubility"]["vision_calls"] == 0
        assert result["rows"][0]["figure_evidence"]["photo_check"] is None

    def test_rows_without_a_stated_outcome_or_a_gated_figure_are_dropped(self, tmp_path, no_smiles_lookup):
        stray = {"label": "x", "figure": "9", "panel": None,
                 "measurements": [{"property_fom": "solubility", "value": 1, "unit": "M", "qualifier": "minimum"}]}
        vague = {"label": "y", "figure": "S3", "panel": "d",
                 "measurements": [{"property_fom": "solubility", "value": 4, "unit": "M", "qualifier": None}]}
        result, _llm, _calls = self.mine(tmp_path, {}, mode="caption", answer=photo_answer(stray, vague))
        assert [r["label"] for r in result["rows"]] == ["2 M NaFSI in EMC", "3 M NaFSI in EMC"]
        assert [r["row_index"] for r in result["rows"]] == [0, 1]
        nothing = photos.mine_photo_solubility(tmp_path, TEXTS, llm=FakeLLM(json.dumps({"rows": [stray]})),
                                               mode="caption", captions=CAPTIONS)
        assert nothing is None


# ── Knowledge graph / observation view ────────────────────────────────────

def _stamp_smiles(node):
    if isinstance(node, dict):
        if node.get("name") in SMILES and "SMILES" not in node:
            node["SMILES"] = SMILES[node["name"]]
        for value in node.values():
            _stamp_smiles(value)
    elif isinstance(node, list):
        for value in node:
            _stamp_smiles(value)


def test_observations_carry_the_mole_fraction_its_derivation_and_the_photo(tmp_path, densities, no_smiles_lookup):
    (tmp_path / "FigureS3.png").write_bytes(b"png")
    photo_set = photos.mine_photo_solubility(
        tmp_path, TEXTS, llm=FakeLLM(photo_answer()), vlm_model="ollama/vision", mode="check",
        captions=CAPTIONS, vlm=lambda prompt, path: json.dumps({"panels": {"b": "clear", "c": "clear"}}))
    table = normalize_records({"rows": [{
        "label": "ACN", "subject": {"type": "electrolyte_formulation", "name": "NaFSI in ACN"},
        "electrolyte": {"solvents": [{"name": "ACN"}], "salts": [{"name": "NaFSI"}]},
        "measurements": [{"property_fom": "solubility", "value": 5.42, "unit": "M", "solute": "NaFSI"},
                         {"property_fom": "solubility", "value": 204.1, "unit": "g/100 mL",
                          "solute": "NaFSI"}]}]},
        {"kind": "table", "number": "S2", "label": "Table S2"}, method="table-llm", model="fixture")
    figure = TestCurves().figure()
    doc = {"doi": "10.1000/solubility", "provider": "test", "publication_date": "2025-01-01",
           "text_extraction": [], "graph_digitization": {"Figure1": figure},
           "table_extraction": [table], "text_measurements": photo_set}
    _stamp_smiles(doc)
    assert annotate_solubility(doc, densities=densities) == {"ok": 5}

    rows = [r for r in observation_rows(build_paper_graph(doc)) if r["property_fom"] == "solubility"]
    assert len(rows) == 7 and all(r["canonical_unit"] == "mole fraction" for r in rows)
    assert all(0 < r["canonical_value"] < 1 for r in rows)

    by_unit = {r["unit"]: r for r in rows if r["source"]["kind"] == "table"}
    assert by_unit["g/100 mL"]["derivation"]["canonical"] == {
        "status": "ok", "solute": "NaFSI", "basis": "solvent",
        "basis_source": "molarity_cross_check", "method": "solvent_density"}
    assert by_unit["M"]["derivation"]["canonical"]["method"] == "electrolyte_density:ideal_mixing"
    # One sample in two units is a repeat of the same result, not a conflict.
    assert by_unit["M"]["possible_duplicates"] == [by_unit["g/100 mL"]["observation_id"]]
    assert not by_unit["M"]["possible_conflicts"]

    curve = sorted((r for r in rows if r["observation_kind"] == "digitized_point"), key=lambda r: r["x"])
    assert [r["x"] for r in curve] == [0, 36, 100] and curve[0]["value"] == 5.42

    bounds = {r["qualifier"]: r for r in rows if r["source"]["kind"] == "text"}
    assert bounds["minimum"]["review_status"] == "unreviewed"
    assert bounds["minimum"]["source"]["locator"]["figure_evidence"]["image"] == "FigureS3.png"
    assert bounds["maximum"]["review_status"] == "flagged"  # the photograph disagreed
    assert bounds["maximum"]["source"]["locator"]["figure_evidence"]["photo_check"]["agrees"] is False
