"""Tests for controlled vocabularies, name canonicalisation and quantity parsing."""

import pytest

from libs.figure.component_names import (
    BATTERY_CHEMISTRIES, normalize_chemistry, normalize_component,
    normalize_unit, parse_quantity, reconcile_chemistry_with_anode,
    reconcile_paper_chemistry, split_leading_concentration,
)
from libs.Preprocess import Preprocessing


class TestChemistry:
    @pytest.mark.parametrize("stated,expected", [
        ("Li-S", "lithium-sulfur"), ("lithium–sulfur batteries", "lithium-sulfur"),
        ("Li/S", "lithium-sulfur"), ("Li-ion", "lithium-ion"), ("LIB", "lithium-ion"),
        ("lithium metal battery", "lithium-metal"), ("Li-O2", "lithium-air"),
        ("Na-ion", "sodium-ion"), ("aqueous Zn-ion", "zinc-ion"), ("Zn–air", "zinc-air"),
        ("EDLC", "supercapacitor"), ("supercapacitors", "supercapacitor"),
        ("lithium-ion", "lithium-ion"),
    ])
    def test_synonyms_map_to_vocabulary(self, stated, expected):
        canonical, as_stated = normalize_chemistry([stated])
        assert canonical == [expected]
        assert as_stated == [stated]
        assert expected in BATTERY_CHEMISTRIES

    def test_unknown_becomes_other_but_is_kept(self):
        assert normalize_chemistry(["flux capacitor"]) == (["other"], ["flux capacitor"])

    def test_deduplicates_and_accepts_bare_string(self):
        assert normalize_chemistry("Li-S")[0] == ["lithium-sulfur"]
        assert normalize_chemistry(["Li-S", "lithium sulfur"])[0] == ["lithium-sulfur"]
        assert normalize_chemistry(None) == ([], [])


class TestComponent:
    @pytest.mark.parametrize("stated,name,form", [
        ("Ni-foam", "Ni", "foam"), ("nickel foam current collector", "Ni", "foam"),
        ("Li metal", "Li", None), ("lithium foil", "Li", "foil"), ("Cu foil", "Cu", "foil"),
        ("Celgard 2400", "Celgard", None), ("PVdF binder", "PVDF", None),
        ("LiNi0.8Co0.1Mn0.1O2 cathode", "NCM811", None), ("LiFePO4", "LFP", None),
        ("glass fiber (Whatman GF/D)", "glass-fiber", "fiber"),
        ("RGO-CMK-5 composite electrode", "RGO-CMK-5", None),
        ("Ni", "Ni", None), ("carbon cloth", "carbon-cloth", "cloth"),
    ])
    def test_canonical_name_and_form(self, stated, name, form):
        out = normalize_component(stated)
        assert out["name"] == name and out["form"] == form
        assert out["as_stated"] == stated

    @pytest.mark.parametrize("stated,name", [
        ("Na2Fe2(SO4)3 cathode", "Na2Fe2(SO4)3"), ("Na2.5Fe1.75(SO4)3", "Na2.5Fe1.75(SO4)3"),
        ("Na2.5−xFe1.75(SO4)3", "Na2.5−xFe1.75(SO4)3"), ("Na₂Fe₂(SO₄)₃", "Na₂Fe₂(SO₄)₃"),
        ("Na3V2(PO4)2F3", "Na3V2(PO4)2F3"), ("Na4Mn3(PO4)2(P2O7)", "Na4Mn3(PO4)2(P2O7)"),
        ("Li(Ni0.7Co0.1Mn0.2)O2", "Li(Ni0.7Co0.1Mn0.2)O2"), ("Na2Fe(CN)6", "Na2Fe(CN)6"),
        ("Na3V2(PO4)3", "NVP"), ("Na4Fe3(PO4)2(P2O7)", "NFPP"),
        ("Na2Fe2(SO4)3 (synthesised, polished pellet, d = 12 mm)", "Na2Fe2(SO4)3"),
    ])
    def test_formula_groups_are_kept(self, stated, name):
        assert normalize_component(stated)["name"] == name

    @pytest.mark.parametrize("stated,name", [
        ("Na0.67MnO2(P2)", "Na0.67MnO2"), ("LiNiPO4(C)", "LiNiPO4"),
        ("Li4Ti5O12 (LTO)", "LTO"), ("NaCrO2 (80 mg)", "NaCrO2"), ("FeS2(MTI)", "FeS2"),
        ("Na2Fe2(SO4)3(NFS)", "Na2Fe2(SO4)3"),
        ("Na2Fe2(SO4)3 (Au/Na2Fe2(SO4)3/Au sample; d = 12 mm)", "Na2Fe2(SO4)3"),
        ("LiNiPO4 (coin cell", "LiNiPO4 (coin cell"),
    ])
    def test_comments_in_parentheses_are_dropped(self, stated, name):
        assert normalize_component(stated)["name"] == name

    def test_electrode_composition_keeps_its_anion(self):
        from libs.figure.electrodes import normalize_electrode
        comp = normalize_electrode(normalize_component("Na2Fe2(SO4)3 cathode"), "cathode", fill_crystal_defaults=False)
        assert comp["composition"] == "Na2Fe2(SO4)3"

    def test_dict_input_and_explicit_form(self):
        assert normalize_component({"name": "Ni", "form": "Foam"}) == {"name": "Ni", "form": "foam", "as_stated": "Ni"}

    def test_null_like_is_none(self):
        assert normalize_component(None) is None
        assert normalize_component("not specified") is None
        assert normalize_component({"name": ""}) is None


class TestQuantity:
    @pytest.mark.parametrize("value,unit,expected", [
        ("1 M", None, (1.0, "M")), ("1M", None, (1.0, "M")), (0.5, "mol/L", (0.5, "M")),
        ("4 m", None, (4.0, "m")), ("2 wt%", None, (2.0, "wt%")), ("~5 vol.%", None, (5.0, "vol%")),
        ("1:1 v/v", None, ("1:1", "v:v")), ("3:5:2 wt", None, ("3:5:2", "w:w")),
        ("1", "v:v", (1.0, "v:v")), (None, "M", (None, "M")), ("trace", None, ("trace", None)),
        ("not specified", None, (None, None)),
    ])
    def test_parse_quantity(self, value, unit, expected):
        assert parse_quantity(value, unit) == expected

    def test_molar_vs_molal_case_is_preserved(self):
        assert normalize_unit("M") == "M" and normalize_unit("m") == "m"
        assert normalize_unit("mol/kg") == "m" and normalize_unit("mol L-1") == "M"

    @pytest.mark.parametrize("unit,expected", [
        ("mmol", "mmol"), ("mmol/L", "mM"), ("mmol L-1", "mM"), ("mM", "mM"), ("mol", "mol"),
        ("µmol", "µmol"), ("L", "L"), ("µL", "µL"), ("uL", "µL"), ("μL", "µL"), ("µg", "µg"),
        ("mL", "mL"),
    ])
    def test_amounts_are_not_concentrations_and_micro_is_kept(self, unit, expected):
        # "mmol" used to become mM, and dropping "µ" made "L" read as µL.
        assert normalize_unit(unit) == expected

    def test_split_leading_concentration(self):
        assert split_leading_concentration("1 M LiPF6") == ("LiPF6", 1.0, "M")
        assert split_leading_concentration("1M Et3MeNBF4") == ("Et3MeNBF4", 1.0, "M")
        assert split_leading_concentration("LiPF6") == ("LiPF6", None, None)


class TestElectrolyteStatements:
    def test_selects_composition_sentences_only(self):
        pp = Preprocessing.__new__(Preprocessing)
        pp.texts = [
            "The electrolyte was 1 M LiPF6 in EC/DMC (1:1 v/v) with 2 wt% FEC. Cells were cycled at 25 °C.",
            "The ratio of active material:carbon:binder was 8:1:1.",
            "A 6 M KOH aqueous electrolyte was used.",
            "A 6 M KOH aqueous electrolyte was used.",
        ]
        got = pp.get_electrolyte_statements()
        assert got == [
            "The electrolyte was 1 M LiPF6 in EC/DMC (1:1 v/v) with 2 wt% FEC.",
            "A 6 M KOH aqueous electrolyte was used.",
        ]

    def test_cap(self):
        pp = Preprocessing.__new__(Preprocessing)
        pp.texts = [f"The electrolyte number {i} was {i} M LiPF6 in PC." for i in range(40)]
        assert len(pp.get_electrolyte_statements(max_statements=5)) == 5


class TestPubChemFormulaGuard:
    """PubChem's name search is fuzzy; a formula-like query must match by elements."""

    def test_hf_is_not_hafnium(self):
        from libs.SMILES.get_smiles import formula_consistent
        assert formula_consistent("HF", "Hf") is False

    @pytest.mark.parametrize("name,formula", [
        ("LiPF6", "F6LiP"), ("NaClO4", "ClNaO4"), ("H2O", "H2O"), ("Zn(TFSI)2", "C4F12N2O8S4Zn"),
    ])
    def test_consistent_formulas_pass(self, name, formula):
        from libs.SMILES.get_smiles import formula_consistent
        assert formula_consistent(name, formula)

    def test_acronyms_are_not_checked(self):
        from libs.SMILES.get_smiles import formula_consistent
        assert formula_consistent("DMC", "C3H6O3") and formula_consistent("FEC", "C3H3FO3")

    def test_local_table_wins_for_hf_and_fluoride_salts(self):
        from libs.SMILES.local_lookup import lookup_local_smiles
        assert lookup_local_smiles("HF") == "F"
        assert lookup_local_smiles("Hf") != "F"
        assert lookup_local_smiles("EMIF") == "CCn1cc[n+](C)c1.[F-]"



class TestConditionParsers:
    @pytest.mark.parametrize("raw,expected", [
        ("0.0-3.2 V", {"value": [0.0, 3.2], "unit": "V"}),
        ("−0.6 to 1.6 V", {"value": [-0.6, 1.6], "unit": "V"}),
        ("3.0 V", {"value": [3.0], "unit": "V"}),
        ([0, 4.3], {"value": [0.0, 4.3], "unit": "V"}),
        ({"value": [2.5, 4.2], "unit": "V"}, {"value": [2.5, 4.2], "unit": "V"}),
        ("500 mV", {"value": [500.0], "unit": "mV"}), ("2.0 V–4.5 V", {"value": [2.0, 4.5], "unit": "V"}),
        ("Not specified", None), (None, None),
    ])
    def test_voltage_range(self, raw, expected):
        from libs.figure.component_names import parse_voltage_range
        assert parse_voltage_range(raw) == expected

    @pytest.mark.parametrize("raw,expected", [
        ("70 °C", {"value": 70.0, "unit": "°C"}), ("25 C", {"value": 25.0, "unit": "°C"}),
        ("298 K", {"value": 298.0, "unit": "K"}), ("room temperature", {"value": 25.0, "unit": "°C"}),
        ({"value": 60, "unit": "C"}, {"value": 60.0, "unit": "°C"}), ("-20 °C", {"value": -20.0, "unit": "°C"}),
        (25, {"value": 25.0, "unit": "°C"}), ("25 and 60 °C", {"value": [25.0, 60.0], "unit": "°C"}),
        ("25 °C–300 °C", {"value": [25.0, 300.0], "unit": "°C"}), ("25-300 °C", {"value": [25.0, 300.0], "unit": "°C"}),
        ("25 °C – 300 °C", {"value": [25.0, 300.0], "unit": "°C"}), ("298 K−373 K", {"value": [298.0, 373.0], "unit": "K"}),
        ("−20 °C–60 °C", {"value": [-20.0, 60.0], "unit": "°C"}), ("25 °C to −20 °C", {"value": [25.0, -20.0], "unit": "°C"}),
        ("25, −20 °C", {"value": [25.0, -20.0], "unit": "°C"}), ("-40--20 °C", {"value": [-40.0, -20.0], "unit": "°C"}),
    ])
    def test_temperature(self, raw, expected):
        from libs.figure.component_names import parse_temperature
        assert parse_temperature(raw) == expected

    @pytest.mark.parametrize("raw,expected", [
        ("1 A/g", {"value": 1.0, "unit": "A/g"}), ("0.5 mA cm-2", {"value": 0.5, "unit": "mA/cm2"}),
        ("0.5 mA cm−2", {"value": 0.5, "unit": "mA/cm2"}), ("100 mA g-1", {"value": 100.0, "unit": "mA/g"}),
        ({"value": 2, "unit": "A g-1"}, {"value": 2.0, "unit": "A/g"}),
    ])
    def test_current_density(self, raw, expected):
        from libs.figure.component_names import parse_current_density
        assert parse_current_density(raw) == expected

    @pytest.mark.parametrize("raw,expected", [
        (0.5, {"value": 0.5, "unit": "C"}), ([1, 2, 5], {"value": [1.0, 2.0, 5.0], "unit": "C"}),
        ("C/10", {"value": 0.1, "unit": "C"}), ("1/8C", {"value": 0.125, "unit": "C"}),
        ("0.5 C", {"value": 0.5, "unit": "C"}), ({"value": [0.2, 1], "unit": "C"}, {"value": [0.2, 1.0], "unit": "C"}),
        ("Not specified", None),
    ])
    def test_c_rate(self, raw, expected):
        from libs.figure.component_names import parse_c_rate
        assert parse_c_rate(raw) == expected


def _cell(chemistry, anode=None):
    return {"battery_chemistry": list(chemistry),
            "cell_components": {"anode": normalize_component(anode) if anode else None}}


class TestChemistryFromAnode:
    @pytest.mark.parametrize("anode,stated,expected", [
        ("Li", "lithium-ion", "lithium-metal"),          # Li||NMC811 half cell
        ("lithium foil", "lithium-ion", "lithium-metal"),
        ("Na", "sodium-ion", "sodium-metal"),
        ("sodium metal", "sodium-ion", "sodium-metal"),
        ("K", "potassium-ion", "potassium-metal"),
        ("Zn foil", "zinc-ion", "zinc-metal"),
        ("Mg", "magnesium-ion", "magnesium-metal"),
        ("graphite", "lithium-metal", "lithium-ion"),
        ("hard carbon", "sodium-metal", "sodium-ion"),
    ])
    def test_the_anode_decides_ion_or_metal(self, anode, stated, expected):
        cell = _cell([stated], anode)
        assert reconcile_chemistry_with_anode(cell)
        assert cell["battery_chemistry"] == [expected]

    @pytest.mark.parametrize("anode,stated", [
        ("Li", "lithium-sulfur"), ("Li", "lithium-air"), ("Li", "lithium-metal"),
        ("graphite", "lithium-ion"), ("Cu", "lithium-ion"), (None, "lithium-ion"),
        ("Li", "sodium-ion"),
    ])
    def test_other_chemistries_are_left_alone(self, anode, stated):
        cell = _cell([stated], anode)
        assert reconcile_chemistry_with_anode(cell) == []
        assert cell["battery_chemistry"] == [stated]

    def test_duplicates_collapse(self):
        cell = _cell(["lithium-metal", "lithium-ion"], "Li")
        reconcile_chemistry_with_anode(cell)
        assert cell["battery_chemistry"] == ["lithium-metal"]

    def test_a_cell_less_block_follows_the_papers_cells(self):
        conductivity = _cell(["lithium-ion"])
        records = {"figure": {"shared": _cell(["lithium-metal"], "Li"),
                              "series": [conductivity]}}
        assert reconcile_paper_chemistry(records)
        assert conductivity["battery_chemistry"] == ["lithium-metal"]

    def test_a_paper_with_both_kinds_is_not_guessed(self):
        conductivity = _cell(["lithium-ion"])
        records = [_cell(["lithium-metal"], "Li"), _cell(["lithium-ion"], "graphite"),
                   conductivity]
        assert reconcile_paper_chemistry(records) == []
        assert conductivity["battery_chemistry"] == ["lithium-ion"]


def test_bare_na_is_sodium_not_not_available():
    assert normalize_component("Na")["name"] == "Na"
    assert normalize_component("NA") is None
    assert normalize_component("n/a") is None
