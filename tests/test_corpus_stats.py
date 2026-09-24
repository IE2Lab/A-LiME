"""Tests for corpus_stats: DOI dedupe, solvent classes, and the three schemas."""

import json

import pytest

import corpus_stats as cs


class TestNormalizeDoi:
    @pytest.mark.parametrize("raw", [
        "10.1002/bte2.20240002", "10.1002_bte2.20240002", "10.1002-bte2.20240002",
        "https://doi.org/10.1002/bte2.20240002", "10.1002/BTE2.20240002",
    ])
    def test_spellings_collapse(self, raw):
        assert cs.normalize_doi(raw) == "10.1002/bte2.20240002"

    def test_only_first_separator_is_touched(self):
        assert cs.normalize_doi("10.21203/rs.3.rs-9953870/v1") == "10.21203/rs.3.rs-9953870/v1"
        assert cs.normalize_doi("10.21203_rs.3.rs-9953870_v1") == "10.21203/rs.3.rs-9953870_v1"


class TestClassifySolvent:
    @pytest.mark.parametrize("name,expected", [
        ("H2O", "aqueous"), ("water", "aqueous"),
        ("DME", "ether"), ("DOL", "ether"), ("G2", "ether"), ("diglyme", "ether"),
        ("TTEE", "fluorinated ether"), ("BTFE", "fluorinated ether"),
        ("EC", "carbonate"), ("EC/DMC", "carbonate"), ("EC:DEC", "carbonate"),
        ("DMSO", "sulfone/sulfoxide"), ("methanol", "alcohol/glycol"), ("MeOH", "alcohol/glycol"),
        ("[EMIM][DEP]", "ionic liquid"), ("Pyr14TFSI", "ionic liquid"),
        ("PEG 200", "polymer"), ("PDIL-SPE", "polymer"), ("PDOL", "polymer"), ("PPZ-8", "polymer"),
        ("PEO-PI-DBDP", "polymer"), ("PC", "carbonate"), ("PN", "nitrile"), ("LE", "other"),
        ("DME (dimethoxyethane)", "ether"), ("1 M DME", "ether"),
        ("<not specified>", "unspecified"), (None, "unspecified"),
    ])
    def test_names(self, name, expected):
        assert cs.classify_solvent(name) == expected

    def test_mixed_abbreviation_lists_both_classes(self):
        assert cs.classify_solvent("DME/EC") == "carbonate + ether"

    def test_name_table_beats_a_wrong_smiles(self):
        # The on-disk SMILES for "EG" is a peptide; the abbreviation wins.
        assert cs.classify_solvent("EG", "C(CC(=O)O)C(C(=O)NCC(=O)O)N") == "alcohol/glycol"

    def test_unknown_name_falls_back_to_smiles(self):
        pytest.importorskip("rdkit")
        assert cs.classify_solvent("XYZ", "CCOC(=O)OCC") == "carbonate"       # DEC
        assert cs.classify_solvent("XYZ", "COCCOCCOC") == "ether"
        assert cs.classify_solvent("XYZ", "FC(F)(F)COCC(F)(F)F") == "fluorinated ether"
        assert cs.classify_solvent("XYZ", "CC#N") == "nitrile"
        assert cs.classify_solvent("XYZ", "not a smiles") == "other"


class TestClassifyElectrolyte:
    def test_solvent_classes_are_joined(self):
        electrolyte = {"solvents": [{"name": "DME"}, {"name": "TTEE"}], "salts": [{"name": "LiFSI"}]}
        assert cs.classify_electrolyte(electrolyte) == "ether + fluorinated ether"

    def test_neat_ionic_liquid_without_solvent(self):
        assert cs.classify_electrolyte({"solvents": [], "salts": [{"name": "EMIMTFSI"}]}) == "ionic liquid (neat)"

    def test_nothing_known(self):
        assert cs.classify_electrolyte({"solvents": [{"name": "<not specified>"}], "salts": []}) == "unspecified"


def _v5_figure():
    return {
        "schema_version": 5,
        "panels": {"a": {"property_fom": ["coulombic_efficiency"], "x_quantity": "cycle_number"}},
        "series": [{
            "label": "s1", "panel": "a",
            "battery_chemistry": ["lithium-metal"],
            "cell_components": {"cathode": {"name": "NCM811", "form": None}, "anode": {"name": "Li", "form": "foil"}},
            "electrolyte": {"solvents": [{"name": "DME", "SMILES": "COCCOC"}],
                            "salts": [{"name": "LiFSI"}], "additives": [{"name": "LiNO3"}]},
            "property_fom": ["coulombic_efficiency"], "x_quantity": "cycle_number",
            "data_points": [{"x": 1, "y": 99}],
        }],
    }


def _v4_figure():
    return {
        "schema_version": 4,
        "panels": {"B": {"y_label": "Energy density (Wh/kg)", "y_unit": "Wh/kg",
                         "x_label": "Power density (W/kg)", "x_unit": "W/kg"}},
        "series": [{
            "label": "s1", "panel": "B", "battery_chemistry": ["supercapacitor"],
            "cell_components": {"cathode": None, "anode": None},
            "electrolyte": {"solvents": [{"name": "H2O"}], "salts": [{"name": "KOH"}], "additives": []},
            "data_points": [],
        }],
    }


def _legacy_figure():
    return {
        "axes": {"x_label": "1000/T (K⁻¹)", "x_unit": "K⁻¹", "y_label": "Ionic conductivity", "y_unit": "mS cm⁻¹"},
        "metadata": {"electrolyte_details": {"solvents": [{"name": "EC/DMC"}], "salts": [{"name": "LiPF6"}], "additives": []}},
        "series": [{"label": "LE", "data_points": []}, {"label": "GPE", "data_points": []}],
    }


class TestIterRecords:
    def test_v5_series_is_read_directly(self):
        paper = {"doi": "10.1/a", "path": "a", "data": {"graph_digitization": {"Figure1": _v5_figure()}}, "duplicates": []}
        (_, record), = list(cs.iter_records(paper))
        assert record["battery_chemistry"] == ["lithium-metal"]
        assert record["cathode"] == ["NCM811"] and record["anode"] == ["Li"]
        assert record["solvent_class"] == ["ether"] and record["electrolyte_class"] == ["ether"]
        assert record["salt"] == ["LiFSI"] and record["additive"] == ["LiNO3"]
        assert record["property_fom"] == ["coulombic_efficiency"] and record["x_quantity"] == ["cycle_number"]

    def test_v4_fom_is_inferred_from_the_panel_axes(self):
        paper = {"doi": "10.1/b", "path": "b", "data": {"graph_digitization": {"Figure7": _v4_figure()}}, "duplicates": []}
        (_, record), = list(cs.iter_records(paper))
        assert record["property_fom"] == ["energy_density"] and record["x_quantity"] == ["power_density"]
        assert record["battery_chemistry"] == ["supercapacitor"]
        assert record["electrolyte_class"] == ["aqueous"]

    def test_legacy_figure_gives_electrolyte_and_fom_only(self):
        paper = {"doi": "10.1/c", "path": "c", "data": {"graph_digitization": {"Figure10": _legacy_figure()}}, "duplicates": []}
        records = [r for _, r in cs.iter_records(paper)]
        assert len(records) == 2
        assert records[0]["property_fom"] == ["ionic_conductivity"] and records[0]["x_quantity"] == ["temperature"]
        assert records[0]["solvent_class"] == ["carbonate"] and records[0]["salt"] == ["LiPF6"]
        assert records[0]["battery_chemistry"] == [] and records[0]["cathode"] == []


class TestLoadAndCount:
    def test_duplicates_collapse_and_counts_are_per_level(self, tmp_path):
        # Same DOI in two spellings: the v5 copy should win over the legacy one.
        for sub, doi, fig in (("openalex", "10.1/x", _legacy_figure()), ("local", "10.1_x", _v5_figure())):
            d = tmp_path / sub; d.mkdir()
            (d / "extracted_data.json").write_text(json.dumps({"doi": doi, "graph_digitization": {"F": fig}}))
        other = tmp_path / "other"; other.mkdir()
        (other / "extracted_data.json").write_text(json.dumps({"doi": "10.1/y", "graph_digitization": {"F": _v5_figure(), "G": _v5_figure()}}))

        papers = cs.load_papers(sorted(str(p) for p in tmp_path.glob("*/extracted_data.json")), tracked=set())
        assert [p["doi"] for p in papers] == ["10.1/x", "10.1/y"]
        assert papers[0]["path"].endswith("local/extracted_data.json") and len(papers[0]["duplicates"]) == 1

        stats = cs.compute_stats(papers, status_counts={})
        assert stats["corpus"] == {"papers": 2, "figures": 3, "series": 3,
                                   "papers_by_schema": {"5": 2}, "db_status": {}}
        chem = stats["histograms"]["battery_chemistry"]
        assert chem["papers"] == {"lithium-metal": 2}
        assert chem["figures"] == {"lithium-metal": 3}
        assert chem["series"] == {"lithium-metal": 3}

    def test_tracked_path_wins_the_dedupe(self, tmp_path):
        paths = []
        for sub in ("a", "b"):
            d = tmp_path / sub; d.mkdir()
            p = d / "extracted_data.json"
            p.write_text(json.dumps({"doi": "10.1/z", "graph_digitization": {"F": _v5_figure()}}))
            paths.append(str(p))
        import os
        papers = cs.load_papers(paths, tracked={os.path.relpath(paths[1])})
        assert papers[0]["path"] == os.path.relpath(paths[1])

    def test_markdown_lists_every_histogram(self):
        paper = {"doi": "10.1/a", "path": "a", "data": {"graph_digitization": {"F": _v5_figure()}}, "duplicates": []}
        md = cs.render_markdown(cs.compute_stats([paper], {}), top=5)
        for _, title, _ in cs.HISTOGRAMS:
            assert f"## {title}" in md
        assert "| NCM811 | 1 | 1 | 1 |" in md
