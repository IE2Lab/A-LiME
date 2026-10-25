"""Tests for libs/unit: unit classification, density lookup and mole-fraction conversion."""

import json

import pytest

from libs.unit import (
    DensityLookup, UnitSpec, classify_unit, convert_electrolyte, convert_experimental,
    molecular_weight, parse_density_text, parse_reported_density,
)
from libs.unit.density import choose_density

EC, DMC, DME, WATER = "O=C1OCCO1", "COC(=O)OC", "COCCOC", "O"
BTFE, FEC = "FC(F)(F)COCC(F)(F)F", "O=C1OCC(F)O1"
LIPF6 = "[Li+].F[P-](F)(F)(F)(F)F"
LIFSI = "[Li+].O=S(=O)(F)[N-]S(=O)(=O)F"
LITFSI = "[Li+].O=S(=O)(C(F)(F)F)[N-]S(=O)(=O)C(F)(F)F"
LINO3 = "[Li+].[O-][N+](=O)[O-]"
RHO = {"EC": 1.321, "DMC": 1.069, "DME": 0.867, "water": 0.997, "BTFE": 1.404, "FEC": 1.485}


@pytest.fixture
def densities():
    return DensityLookup(RHO, table_path=None, cache_path=None, online=False)


def mw(smiles):
    return molecular_weight(smiles)


def solvent(name, smiles, amount=None, unit=None):
    return {"name": name, "amount": amount, "unit": unit, "SMILES": smiles}


def salt(name, smiles, concentration=None, unit=None):
    return {"name": name, "concentration": concentration, "unit": unit, "SMILES": smiles}


class TestClassifyUnit:
    @pytest.mark.parametrize("unit,kind,scale", [
        ("v:v", "volume_ratio", 1), ("v/v/v", "volume_ratio", 1), ("by volume", "volume_ratio", 1),
        ("v", "volume_ratio", 1), ("w:w", "mass_ratio", 1), ("wt", "mass_ratio", 1),
        ("mol:mol", "mole_ratio", 1), ("molar ratio", "mole_ratio", 1),
        ("vol%", "volume_fraction", 0.01), ("v%", "volume_fraction", 0.01),
        ("wt.%", "mass_fraction", 0.01), ("wt %", "mass_fraction", 0.01),
        ("mol%", "mole_fraction", 0.01), ("molar fraction", "mole_fraction", 1),
        ("%", "percent", 0.01),
        ("M", "molarity", 1), ("mol L−1", "molarity", 1), ("mol·L⁻¹", "molarity", 1),
        ("mol/L", "molarity", 1), ("mM", "molarity", 1e-3), ("mmol/L", "molarity", 1e-3),
        ("m", "molality", 1), ("mol kg-1", "molality", 1), ("mol/kg", "molality", 1),
        ("g/L", "mass_concentration", 1), ("mg/mL", "mass_concentration", 1),
        ("mol", "amount", 1), ("mmol", "amount", 1e-3),
        ("mg", "mass", 1e-3), ("g", "mass", 1), ("µL", "volume", 1e-3), ("mL", "volume", 1),
    ])
    def test_kinds(self, unit, kind, scale):
        spec = classify_unit(unit)
        assert spec.kind == kind and spec.scale == pytest.approx(scale)

    @pytest.mark.parametrize("unit,cation", [("EO:Li", "Li"), ("O/Li", "Li"), ("[EO]:[Li+]", "Li"),
                                             ("EO/Na", "Na")])
    def test_eo_ratio(self, unit, cation):
        assert classify_unit(unit) == UnitSpec("eo_ratio", cation=cation)

    @pytest.mark.parametrize("unit", [None, "", "1:1", "S/cm"])
    def test_unknown(self, unit):
        assert classify_unit(unit) is None


class TestDensityText:
    @pytest.mark.parametrize("text,value,temperature", [
        ("1.0636 g/cu cm at 25 °C", 1.0636, 25.0),
        ("1.3214 at 39 °C", 1.3214, 39.0),
        ("0.868 at 68 °F (USCG, 1999) - Less dense than water; will float", 0.868, 20.0),
        ("0.86285 @ 20 °C/4 °C", 0.86285, 20.0),
        ("Relative density (water = 1): 1.07", 1.07, None),
        ("Density  (at 20 °C): 0.7 g/cm³", 0.7, 20.0),
        ("1069 kg/m3 at 25 °C", 1.069, 25.0),
    ])
    def test_parses(self, text, value, temperature):
        parsed = parse_density_text(text)
        assert parsed[0] == pytest.approx(value)
        assert parsed[1] == pytest.approx(temperature) if temperature is not None else parsed[1] is None

    @pytest.mark.parametrize("text", [
        "Relative vapor density (air = 1): 3.1",
        "Relative density of the vapour/air-mixture at 20 °C (air = 1): 1.9",
        "A cyclic acetal; bulk density (wt/gal): 8.2 lb at 20 °C",
        "density of sea water: approximately 1.025 g/cu cm at 25 °C",
        "Chemical and physical properties[Table#8152]",
    ])
    def test_rejects(self, text):
        assert parse_density_text(text) is None

    def test_choose_prefers_room_temperature_and_splits_readings(self):
        texts = ["0.792 at 68 °F (USCG, 1999)", "0.8100 at 0 °C/4 °C; 0.7866 at 25 °C/4 °C",
                 "Relative density (water = 1): 0.79"]
        assert choose_density(texts) == (pytest.approx(0.7866), 25.0)

    @pytest.mark.parametrize("raw,expected", [
        ({"value": 1.2, "unit": "g cm-3"}, 1.2), ({"value": 1290, "unit": "kg m−3"}, 1.29),
        ({"value": 1.3, "unit": "g/mL"}, 1.3), (1.1, 1.1), (None, None), ({"value": None}, None),
    ])
    def test_reported(self, raw, expected):
        assert parse_reported_density(raw) == (pytest.approx(expected) if expected else None)


class TestDensityLookup:
    def test_order_override_then_table(self, tmp_path):
        table = tmp_path / "t.csv"
        table.write_text("name,abbr,smiles,density_g_ml,temperature_c,source\n"
                         "ethyl methyl carbonate,EMC,CCOC(=O)OC,1.006,25,test\n")
        lookup = DensityLookup({"DMC": 1.07}, table_path=table, cache_path=None, online=False)
        assert lookup.lookup("DMC", DMC) == (1.07, "override")
        assert lookup.lookup("anything", "CCOC(=O)OC") == (1.006, "table:test")  # by structure
        assert lookup.lookup("EMC", None) == (1.006, "table:test")                 # by abbreviation
        assert lookup.lookup("unknown", "CCCCCCCC") == (None, None)                # offline miss

    def test_solvent_salt_list_table(self, tmp_path):
        table = tmp_path / "solvent_salt_list.csv"
        table.write_bytes(b"abbr,name,category,smiles,density_g_mL,temperature_C,ref_density\r\n"
                          b"EMC,ethylmethylcarbonate,solvent,CCOC(=O)OC,1.006,25,\r\n"
                          b"DEE,diethylether,solvent,CCOCC,0.7134,25,\r\n"
                          b"DEE,\"1,2-diethoxyethane\",solvent,CCOCCOCC,0.842,25,\r\n"
                          b"TCM,Chloroform,solvent,ClC(Cl)Cl\r\n")
        cache = tmp_path / "c.json"
        cache.write_text('{"name:emc": {"cid": 1, "texts": ["9.9"]}}')
        lookup = DensityLookup(table_path=table, cache_path=cache, online=False)
        source = "table:solvent_salt_list.csv"
        assert lookup.lookup("EMC", None) == (1.006, source)       # table before the PubChem cache
        assert lookup.lookup("x", "COC(=O)OCC") == (1.006, source)  # any SMILES spelling
        assert lookup.lookup("DEE", "CCOCCOCC") == (0.842, source)  # structure settles DEE
        assert lookup.lookup("DEE", None) == (None, None)           # ambiguous abbreviation
        assert lookup.lookup("1,2-diethoxyethane", None) == (0.842, source)
        assert lookup.lookup("TCM", None) == (None, None)           # row without a density

    def test_default_table_is_solvent_salt_list(self):
        from libs.unit.density import DEFAULT_TABLE
        assert DEFAULT_TABLE.name == "solvent_salt_list.csv" and DEFAULT_TABLE.exists()
        lookup = DensityLookup(cache_path=None, online=False)
        assert lookup.lookup("anything", "O=C1OCC(F)O1") == (1.485, "table:solvent_salt_list.csv")

    def test_paper_density_beats_table(self, tmp_path):
        from libs.unit import annotate_molar_composition
        table = tmp_path / "t.csv"
        table.write_text("abbr,name,smiles,density_g_mL\nEC,ethylcarbonate,O=C1OCCO1,1.32\n"
                         "DMC,dimethylcarbonate,COC(=O)OC,1.069\n")
        doc = {"table_extraction": [{"rows": [{"electrolyte": {
            "solvents": [solvent("EC", EC, 2, "v:v"), solvent("DMC", DMC, 1, "v:v")],
            "salts": [salt("LiPF6", LIPF6, 1, "M")]}}]}]}
        doc["table_extraction"][0]["rows"][0]["electrolyte"]["solvents"][0]["density"] = {
            "value": 1.4, "unit": "g/mL", "source": "supplementary"}
        lookup = DensityLookup(table_path=table, cache_path=None, online=False)
        annotate_molar_composition(doc, densities=lookup, density_model="major_solvent")
        # EC's SI value (1.4) sets the major-solvent ρ_e, not the table's 1.32.
        summary = doc["table_extraction"][0]["rows"][0]["molar_composition"]
        assert summary["electrolyte_density_source"] == "major_solvent:EC"
        assert summary["electrolyte_density"] == pytest.approx(1.4)

    def test_cache_is_reparsed(self, tmp_path):
        cache = tmp_path / "c.json"
        cache.write_text('{"name:foo": {"cid": 1, "density": 9.9, "texts": ["0.9 at 25 °C"]}}')
        lookup = DensityLookup(table_path=None, cache_path=cache, online=False)
        assert lookup.lookup("foo") == (0.9, "pubchem:1")


def lp30():
    return {"solvents": [solvent("EC", EC, 1, "v:v"), solvent("DMC", DMC, 1, "v:v")],
            "salts": [salt("LiPF6", LIPF6, 1, "M")]}


class TestConvert:
    def test_molarity_with_reported_density(self, densities):
        # 1 L = 1300 g; LiPF6 takes its molar mass, EC and DMC split the rest by equal volumes.
        result = convert_electrolyte(lp30(), densities=densities, electrolyte_density=1.30)
        v = (1300 - mw(LIPF6)) / (1.321 + 1.069)
        n = {"EC": v * 1.321 / mw(EC), "DMC": v * 1.069 / mw(DMC), "LiPF6": 1.0}
        total = sum(n.values())
        assert result.status == "ok"
        assert result.electrolyte_density_source == "reported"
        for name, x in result.mol_fractions().items():
            assert x == pytest.approx(n[name] / total)

    def test_major_solvent_tie_uses_mean_of_tied(self, densities):
        result = convert_electrolyte(lp30(), densities=densities, density_model="major_solvent")
        # Equal volumes: volume-weighted mean of EC and DMC densities.
        assert result.electrolyte_density == pytest.approx((1.321 + 1.069) / 2)
        assert result.electrolyte_density_source == "major_solvent:EC+DMC"

    def test_major_solvent_picks_largest_volume(self, densities):
        e = lp30()
        e["solvents"][1]["amount"] = 3
        result = convert_electrolyte(e, densities=densities, density_model="major_solvent")
        assert result.electrolyte_density == pytest.approx(1.069)
        assert result.electrolyte_density_source == "major_solvent:DMC"

    def test_ideal_mixing_is_default_and_counts_salt_volume(self):
        lookup = DensityLookup({**RHO, "LiPF6": 2.0}, table_path=None, cache_path=None, online=False)
        result = convert_electrolyte(lp30(), densities=lookup)
        # 1 L = 1 mol LiPF6 at its own density + equal EC/DMC volumes in the rest.
        v = (1000 - mw(LIPF6) / 2.0) / 2
        n = {"EC": v * 1.321 / mw(EC), "DMC": v * 1.069 / mw(DMC), "LiPF6": 1.0}
        assert result.status == "ok"
        assert result.electrolyte_density_source == "ideal_mixing"
        for name, x in result.mol_fractions().items():
            assert x == pytest.approx(n[name] / sum(n.values()))
        mass = v * 1.321 + v * 1.069 + mw(LIPF6)
        assert result.electrolyte_density == pytest.approx(mass / 1000)
        assert not result.warnings

    def test_ideal_mixing_salt_without_density_borrows_blend(self, densities):
        ideal = convert_electrolyte(lp30(), densities=densities)
        blend = convert_electrolyte(lp30(), densities=densities, density_model="solvent_mixture")
        for name, x in ideal.mol_fractions().items():
            assert x == pytest.approx(blend.mol_fractions()[name])
        assert ideal.electrolyte_density == pytest.approx((1.321 + 1.069) / 2)
        assert any("no density for LiPF6" in a for a in ideal.assumptions)

    def test_ideal_mixing_salt_beyond_a_litre_falls_back(self):
        lookup = DensityLookup({"DME": 0.867, "LiFSI": 2.32}, table_path=None, cache_path=None,
                               online=False)
        e = {"solvents": [solvent("DME", DME)], "salts": [salt("LiFSI", LIFSI, 15, "M")]}
        result = convert_electrolyte(e, densities=lookup)  # 15 mol LiFSI alone fill 1.2 L
        assert result.electrolyte_density_source == "solvent_volume"
        assert any("ideal_mixing" in w for w in result.warnings)

    def test_solvent_volume_model(self, densities):
        result = convert_electrolyte(lp30(), densities=densities, density_model="solvent_volume")
        v = 1000 / 2  # 1 L of solvent, equal volumes
        n = {"EC": v * 1.321 / mw(EC), "DMC": v * 1.069 / mw(DMC), "LiPF6": 1.0}
        assert result.mol_fractions()["LiPF6"] == pytest.approx(1 / sum(n.values()))

    def test_molality(self, densities):
        e = {"solvents": [solvent("water", WATER, 1, "v:v")], "salts": [salt("LiTFSI", LITFSI, 1, "m")]}
        result = convert_electrolyte(e, densities=densities)
        assert result.mol_fractions()["LiTFSI"] == pytest.approx(1 / (1 + 1000 / mw(WATER)))
        assert result.electrolyte_density is None  # molality needs no density

    def test_volume_ratio_round_trip(self, densities):
        # DMC:BTFE 1:2 by moles -> volumes -> back to 1:2 (libs/unit/conversion.py's example).
        vols = [1 * mw(DMC) / 1.069, 2 * mw(BTFE) / 1.404]
        e = {"solvents": [solvent("DMC", DMC, vols[0], "v:v"), solvent("BTFE", BTFE, vols[1], "v:v")]}
        x = convert_electrolyte(e, densities=densities).mol_fractions()
        assert x["BTFE"] / x["DMC"] == pytest.approx(2.0)

    def test_mass_ratio_and_wt_percent_additive(self, densities):
        # EC:DMC 3:7 w/w, 1 M LiPF6, 2 wt% LiNO3 of the whole electrolyte.
        e = {"solvents": [solvent("EC", EC, 3, "w:w"), solvent("DMC", DMC, 7, "w:w")],
             "salts": [salt("LiPF6", LIPF6, 1, "M")],
             "additives": [{"name": "LiNO3", "amount": 2, "unit": "wt%", "SMILES": LINO3}]}
        result = convert_electrolyte(e, densities=densities, electrolyte_density=1.25)
        x = result.mol_fractions()
        mass = {"EC": mw(EC), "DMC": mw(DMC), "LiPF6": mw(LIPF6), "LiNO3": mw(LINO3)}
        grams = {k: x[k] * mass[k] for k in x}
        total = sum(grams.values())
        assert result.status == "ok"
        assert grams["EC"] / grams["DMC"] == pytest.approx(3 / 7)
        assert grams["LiNO3"] / total == pytest.approx(0.02)
        # 1 M: moles of LiPF6 per litre of solution at 1.25 g/mL.
        assert x["LiPF6"] / (total / 1250) == pytest.approx(1.0)

    def test_solvent_percent_is_share_of_blend(self, densities):
        e = {"solvents": [solvent("EC", EC, 30, "vol%"), solvent("DMC", DMC, 70, "vol%")],
             "additives": [{"name": "FEC", "amount": 5, "unit": "vol%", "SMILES": FEC}]}
        x = convert_electrolyte(e, densities=densities).mol_fractions()
        vol = {k: x[k] * mw(s) / RHO[k] for k, s in (("EC", EC), ("DMC", DMC), ("FEC", FEC))}
        assert vol["EC"] / vol["DMC"] == pytest.approx(30 / 70)
        assert vol["FEC"] / sum(vol.values()) == pytest.approx(0.05)  # of the liquid volume

    def test_shares_closing_to_100_are_one_ratio(self, densities):
        # Polymer electrolyte stated as a full wt% composition.
        e = {"solvents": [solvent("PVDF-HFP", "C=C(F)F", 70, "wt%")],
             "salts": [salt("LiTFSI", LITFSI, 30, "wt%")]}
        x = convert_electrolyte(e, densities=densities).mol_fractions()
        assert (x["LiTFSI"] * mw(LITFSI)) / (x["PVDF-HFP"] * mw("C=C(F)F")) == pytest.approx(30 / 70)

    def test_mole_ratio_across_categories(self, densities):
        e = {"solvents": [solvent("DME", DME, 1.2, "mol:mol")],
             "salts": [salt("LiFSI", LIFSI, 1, "mol:mol")]}
        x = convert_electrolyte(e, densities=densities).mol_fractions()
        assert x["LiFSI"] == pytest.approx(1 / 2.2)

    def test_absolute_amounts(self, densities):
        e = {"solvents": [solvent("DME", DME, 1, "mL")], "salts": [salt("LiFSI", LIFSI, 187.07, "mg")]}
        x = convert_electrolyte(e, densities=densities).mol_fractions()
        n_dme = 0.867 / mw(DME)
        n_salt = 0.18707 / mw(LIFSI)
        assert x["LiFSI"] == pytest.approx(n_salt / (n_salt + n_dme))

    def test_millimolar(self, densities):
        e = {"solvents": [solvent("water", WATER)], "salts": [salt("LiNO3", LINO3, 500, "mM")]}
        a = convert_electrolyte(e, densities=densities).mol_fractions()
        e["salts"][0].update(concentration=0.5, unit="M")
        assert a == pytest.approx(convert_electrolyte(e, densities=densities).mol_fractions())

    def test_eo_ratio(self, densities):
        e = {"solvents": [solvent("PEO", "OO")], "salts": [salt("LiTFSI", LITFSI, 20, "EO:Li")]}
        result = convert_electrolyte(e, densities=densities)
        assert result.mol_fractions()["LiTFSI"] == pytest.approx(1 / 21)
        assert any("EO repeat unit" in a for a in result.assumptions)

    def test_bare_percent_assumption(self, densities):
        e = {"solvents": [solvent("DME", DME)],
             "salts": [salt("LiFSI", LIFSI, 1, "M")],
             "additives": [{"name": "LiNO3", "amount": 1, "unit": "%", "SMILES": LINO3}]}
        result = convert_electrolyte(e, densities=densities)
        assert result.status == "ok"
        assert "LiNO3: bare % read as wt%" in result.assumptions

    def test_missing_salt_concentration_is_partial(self, densities):
        e = lp30()
        e["salts"].append(salt("LiNO3", LINO3))
        result = convert_electrolyte(e, densities=densities)
        assert result.status == "partial"
        issues = {c.name: c.issue for c in result.components}
        assert issues["LiNO3"] == "no amount reported"
        assert sum(result.mol_fractions().values()) == pytest.approx(1.0)

    def test_two_solvents_without_ratio(self, densities):
        e = {"solvents": [solvent("EC", EC), solvent("DMC", DMC)], "salts": [salt("LiPF6", LIPF6, 1, "M")]}
        assert convert_electrolyte(e, densities=densities).status == "unresolved"
        result = convert_electrolyte(e, densities=densities, assume_equal_solvent_volumes=True)
        assert result.status == "ok"
        assert result.mol_fractions() == pytest.approx(
            convert_electrolyte(lp30(), densities=densities).mol_fractions())

    def test_missing_density_blocks_only_what_needs_it(self, densities):
        densities.empirical = False  # Exercise a genuine miss with estimation disabled.
        e = {"solvents": [solvent("DME", DME), solvent("X", "CCCCCCCCO", 1, "v:v")]}
        e["solvents"][0].update(amount=1, unit="v:v")
        result = convert_electrolyte(e, densities=densities)
        assert "density of X unknown" in next(c.issue for c in result.components if c.name == "X")

    def test_no_molecular_weight(self, densities):
        e = {"solvents": [solvent("DME", DME)], "salts": [salt("mystery", None, 1, "M")]}
        result = convert_electrolyte(e, densities=densities, smiles_resolver=None)
        assert result.status == "unresolved"
        assert result.components[1].issue.startswith("no molecular weight")

    def test_heavy_salt_falls_back_to_solvent_volume(self, densities):
        # 8 M LiFSI weighs 1.5 kg/L: impossible at DME's 0.867 g/mL.
        e = {"solvents": [solvent("DME", DME)], "salts": [salt("LiFSI", LIFSI, 8, "M")]}
        result = convert_electrolyte(e, densities=densities)
        assert result.status == "ok"
        assert result.electrolyte_density_source == "solvent_volume"
        assert any("fell back" in w for w in result.warnings)
        x = result.mol_fractions()
        assert x["DME"] / x["LiFSI"] == pytest.approx(867 / mw(DME) / 8)

    def test_concentrated_warning(self, densities):
        e = {"solvents": [solvent("DME", DME)], "salts": [salt("LiFSI", LIFSI, 4, "M")]}
        result = convert_electrolyte(e, densities=densities)
        assert any("likely overestimated" in w for w in result.warnings)

    def test_contradiction(self, densities):
        e = {"solvents": [solvent("DME", DME)],
             "salts": [salt("LiFSI", LIFSI, 1, "mol:mol")],
             "additives": [{"name": "LiNO3", "amount": 60, "unit": "mol%", "SMILES": LINO3},
                           {"name": "LiPF6", "amount": 60, "unit": "mol%", "SMILES": LIPF6}]}
        assert convert_electrolyte(e, densities=densities).status == "inconsistent"

    def test_lone_share_is_unresolved(self, densities):
        e = {"additives": [{"name": "LiNO3", "amount": 2.5, "unit": "%", "SMILES": LINO3}]}
        assert convert_electrolyte(e, densities=densities).status == "unresolved"

    def test_pure_solvent(self, densities):
        result = convert_electrolyte({"solvents": [solvent("DME", DME)]}, densities=densities)
        assert result.status == "ok" and result.mol_fractions() == {"DME": 1.0}

    def test_ratio_string_amount(self, densities):
        e = {"solvents": [solvent("EC", EC, "1:1"), solvent("DMC", DMC)]}
        result = convert_electrolyte(e, densities=densities)
        assert "could not be read" in result.components[0].issue


class TestExperimentalSchema:
    def test_reported_density_and_units(self, densities):
        entry = {"name_electrolyte": "LP30",
                 "Li_salt": {"material": ["LiPF6"], "concentration": [1.0], "unit": ["M"]},
                 "solvent": {"material": ["EC", "DMC"], "solvent_volume_ratio": [1, 1],
                             "unit": ["v", "v"]},
                 "density": {"value": 1.3, "unit": "g cm-3"}}
        result = convert_experimental(entry, densities=densities,
                                      smiles_resolver={"EC": EC, "DMC": DMC, "LiPF6": LIPF6}.get)
        assert result.electrolyte_density_source == "reported"
        assert result.mol_fractions() == pytest.approx(
            convert_electrolyte(lp30(), densities=densities, electrolyte_density=1.3).mol_fractions())


class TestAnnotate:
    """``annotate_molar_composition`` on a paper's output: every schema, in place."""

    @staticmethod
    def paper():
        lp30_series = {"electrolyte": lp30(), "label": "LP30"}
        return {
            "graph_digitization": {"Figure2": {
                "shared": {"electrolyte": lp30()},
                "series": [lp30_series, {"electrolyte": {
                    "solvents": [solvent("DME", DME)],
                    "salts": [salt("LiFSI", LIFSI, 1, "M"), salt("LiNO3", LINO3)]}}],
            }},
            "table_extraction": [{"rows": [{"electrolyte": {
                "solvents": [solvent("water", WATER)], "salts": [salt("LiTFSI", LITFSI, 1, "m")],
                "additives": [], "fillers": []}}]}],
            "text_extraction": [{"electrolyte": {
                "name_electrolyte": "LP30",
                "Li_salt": {"material": ["LiPF6"], "concentration": [1.0], "unit": ["M"]},
                "solvent": {"material": ["EC", "DMC"], "solvent_volume_ratio": [1, 1],
                            "unit": ["v", "v"]},
                "density": {"value": 1.3, "unit": "g cm-3"}}}],
        }

    def run(self, doc, densities):
        from libs.unit import annotate_molar_composition
        resolver = {"EC": EC, "DMC": DMC, "LiPF6": LIPF6}.get
        return annotate_molar_composition(doc, densities=densities, smiles_resolver=resolver)

    def test_categories_schema(self, densities):
        doc = self.paper()
        counts = self.run(doc, densities)
        assert counts == {"ok": 4, "partial": 1}
        fig = doc["graph_digitization"]["Figure2"]
        for block in (fig["shared"], fig["series"][0]):
            items = block["electrolyte"]["solvents"] + block["electrolyte"]["salts"]
            assert sum(i["mol_fraction"] for i in items) == pytest.approx(1.0, abs=1e-5)
            assert block["molar_composition"]["status"] == "ok"
            assert block["molar_composition"]["electrolyte_density_source"] == "ideal_mixing"
            # Reported values untouched.
            assert block["electrolyte"]["salts"][0]["concentration"] == 1
            assert block["electrolyte"]["salts"][0]["unit"] == "M"
        partial = fig["series"][1]
        assert partial["molar_composition"]["status"] == "partial"
        assert partial["electrolyte"]["salts"][1]["mol_fraction"] is None
        assert partial["molar_composition"]["unresolved"] == [
            {"category": "salts", "name": "LiNO3", "issue": "no amount reported"}]
        row = doc["table_extraction"][0]["rows"][0]
        assert row["electrolyte"]["salts"][0]["mol_fraction"] == pytest.approx(
            1 / (1 + 1000 / mw(WATER)), rel=1e-5)
        assert row["molar_composition"]["electrolyte_density"] is None  # molality needs none

    def test_experimental_schema_gets_parallel_lists(self, densities):
        doc = self.paper()
        self.run(doc, densities)
        entry = doc["text_extraction"][0]["electrolyte"]
        assert entry["molar_composition"]["electrolyte_density_source"] == "reported"
        fractions = entry["Li_salt"]["mol_fraction"] + entry["solvent"]["mol_fraction"]
        assert len(entry["solvent"]["mol_fraction"]) == 2
        assert sum(fractions) == pytest.approx(1.0, abs=1e-5)
        assert entry["Li_salt"]["mol_fraction"][0] == pytest.approx(0.0719, abs=1e-4)
        assert entry["solvent"]["solvent_volume_ratio"] == [1, 1]  # reported values untouched

    def test_rerun_is_stable_and_keeps_cell_identity(self, densities):
        from libs.kg.ontology import cell_hash
        doc = self.paper()
        before = cell_hash(doc["graph_digitization"]["Figure2"]["series"][0])
        self.run(doc, densities)
        first = json.dumps(doc, sort_keys=True)
        self.run(doc, densities)
        assert json.dumps(doc, sort_keys=True) == first
        assert cell_hash(doc["graph_digitization"]["Figure2"]["series"][0]) == before

    def test_empty_output(self, densities):
        assert self.run({"graph_digitization": {}}, densities) == {}
