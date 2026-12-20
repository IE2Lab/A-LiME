"""Tests for corpus_stats: DOI merge across sources, solvent/salt classes, and the schemas."""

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


rdkit = pytest.importorskip("rdkit")


class TestFunctionalGroups:
    """The notebook's ``calc_func_grp_frac`` rules, one molecule at a time."""

    @pytest.mark.parametrize("smiles,expected", [
        ("COCCOC", ("Ether",)),                                   # DME
        ("FC(F)C(F)(F)COC(F)(F)C(F)F", ("Ether",)),               # TTE
        ("O=C1OCCO1", ("Carbonate",)),                            # EC
        ("COC(=O)OC", ("Carbonate",)),                            # DMC
        ("CCOC(=O)C", ("Ester",)),                                # EA
        ("CS(C)=O", ("Sulfoxide",)),
        ("O=S1(=O)CCCC1", ("Sulfone",)),
        ("CCOP(=O)(OCC)OCC", ("Phosphate",)),                     # TEP
        ("CN(C)C=O", ("Amide",)),                                 # DMF
        ("C[Si](C)(C)OCCO[Si](C)(C)C", ("Silyl ether",)),
        ("CN(C)S(=O)(=O)F", ("Sulfonyl fluoride", "Amine")),
        # Notebook rule: a carbonate is also an Ether only if fr_ether < fr_C_O,
        # and fr_ether counts the carbonate oxygens too.
        ("COCCOC(=O)OCCOC", ("Carbonate",)),
        ("COC(=O)C(F)(F)S(=O)(=O)F", ("Sulfonyl fluoride", "Ester")),   # MDFA
        ("Fc1ccccc1", ("Others",)),                               # FB
        ("ClCCl", ("Others",)),
    ])
    def test_notebook_classes(self, smiles, expected):
        assert cs.solvent_functional_groups(smiles) == expected

    @pytest.mark.parametrize("smiles", ["CC1COC(=O)O1", "O=C1OCC(F)O1", "O=C1OC(F)C(F)O1", "C1=COC(=O)O1"])
    def test_ring_carbonates_with_a_ch_are_carbonates(self, smiles):
        # thermo's ``[!H]`` reads as "not one H" in RDKit: PC/FEC/DFEC/VC came out as ethers.
        assert cs.solvent_functional_groups(smiles) == ("Carbonate",)

    def test_nitrile_is_not_an_amine(self):
        assert cs.solvent_functional_groups("CC#N") == ("Nitrile",)

    def test_unparseable(self):
        assert cs.solvent_functional_groups("not a smiles") == ()


class TestClassifySolvent:
    @pytest.mark.parametrize("name,expected", [
        ("H2O", ["Water"]), ("water", ["Water"]),
        ("DME", ["Ether"]), ("DOL", ["Ether"]), ("G2", ["Ether"]), ("diglyme", ["Ether"]),
        ("TEGDME", ["Ether"]), ("BTFE", ["Ether"]),
        ("EC", ["Carbonate"]), ("PC", ["Carbonate"]), ("FEC", ["Carbonate"]),
        ("EC/DMC", ["Carbonate"]), ("EC:DEC", ["Carbonate"]), ("DME/EC", ["Carbonate", "Ether"]),
        ("DMSO", ["Sulfoxide"]), ("SL", ["Sulfone"]), ("AN", ["Nitrile"]), ("ACN", ["Nitrile"]),
        ("TEP", ["Phosphate"]), ("DMF", ["Amide"]),
        ("[EMIM][DEP]", ["Ionic liquid"]), ("Pyr14TFSI", ["Ionic liquid"]),
        ("PEG 200", ["Polymer"]), ("PDIL-SPE", ["Polymer"]), ("PDOL", ["Polymer"]), ("PPZ-8", ["Polymer"]),
        ("PVDF-HFP", ["Polymer"]),
        ("DME (dimethoxyethane)", ["Ether"]), ("1 M DME", ["Ether"]),
        ("XYZ-7", [cs.UNRESOLVED]),
        ("<not specified>", ["unspecified"]), (None, ["unspecified"]),
    ])
    def test_names(self, name, expected):
        assert cs.classify_solvent(name) == expected

    def test_registry_beats_a_wrong_smiles(self):
        # TEP is stored on disk as a peroxide; the registry has triethyl phosphate.
        assert cs.classify_solvent("TEP", "COOP(OOC)OOC") == ["Phosphate"]

    def test_unknown_name_falls_back_to_smiles(self):
        assert cs.classify_solvent("XYZ", "CCOC(=O)OCC") == ["Carbonate"]      # DEC
        assert cs.classify_solvent("XYZ", "COCCOCCOC") == ["Ether"]
        assert cs.classify_solvent("XYZ", "CC#N") == ["Nitrile"]
        assert cs.classify_solvent("XYZ", "O") == ["Water"]
        assert cs.classify_solvent("XYZ", "not a smiles") == [cs.UNRESOLVED]

    def test_an_ion_is_not_read_as_a_solvent(self):
        # "carbonate" resolved to CO3 2-: fall back to the name.
        assert cs.classify_solvent("carbonate", "O=C([O-])[O-]") == ["Carbonate"]
        assert cs.classify_solvent("XYZ", "CC[n+]1ccn(C)c1.CCOP(=O)([O-])OCC") == ["Ionic liquid"]


class TestClassifySalt:
    @pytest.mark.parametrize("name,anion,cation", [
        ("LiFSI", "FSI", "Li"), ("LiFSA", "FSI", "Li"), ("KFSI", "FSI", "K"), ("NaFSI", "FSI", "Na"),
        ("LiTFSI", "TFSI", "Li"), ("Mg(TFSI)2", "TFSI", "Mg"),
        ("LiPF6", "PF6", "Li"), ("NaPF6", "PF6", "Na"), ("LiBF4", "BF4", "Li"),
        ("LiBOB", "Oxalatoborate (BOB/DFOB)", "Li"), ("LiDFOB", "Oxalatoborate (BOB/DFOB)", "Li"),
        ("LiDFP", "Difluorophosphate (PO2F2)", "Li"), ("LiPO2F2", "Difluorophosphate (PO2F2)", "Li"),
        ("LiClO4", "Perchlorate", "Li"), ("NaClO4", "Perchlorate", "Na"),
        ("Zn(OTf)2", "Triflate (OTf)", "Zn"), ("ZnSO4", "Sulfate", "Zn"), ("LiNO3", "Nitrate", "Li"),
        ("Mg(BH4)2", "Borohydride", "Mg"), ("KOH", "Hydroxide", "K"),
        ("LiCl", "Halide", "Li"), ("Li2ZnCl4", "Halide", "Li"), ("ZnCl2·3H2O", "Halide", "Zn"),
        ("Li5.5PS4.5Cl1.5", "Solid electrolyte (sulfide)", "Li"), ("LPSC", "Solid electrolyte (sulfide)", "Li"),
        ("LLZO", "Solid electrolyte (oxide)", "Li"),
        ("TMP", "Neutral (not a salt)", "None (neutral)"),
        ("Pyr14TFSI", "TFSI", "Organic cation"),
        ("XYZ", cs.UNRESOLVED, cs.UNRESOLVED),
        ("<not specified>", "unspecified", "unspecified"),
    ])
    def test_names(self, name, anion, cation):
        assert cs.classify_salt(name) == anion
        assert cs.salt_cation(name) == cation

    def test_smiles_on_disk_is_used_when_the_registry_has_no_name(self):
        assert cs.classify_salt("salt-X", "[Na+].F[B-](F)(F)F") == "BF4"
        assert cs.salt_cation("salt-X", "[Na+].F[B-](F)(F)F") == "Na"
        assert cs.classify_salt("salt-Y", "Cl[Zn]Cl") == "Halide"


class TestClassifyElectrolyte:
    def test_solvent_classes_are_joined(self):
        electrolyte = {"solvents": [{"name": "DME"}, {"name": "FEC"}], "salts": [{"name": "LiFSI"}]}
        assert cs.classify_electrolyte(electrolyte) == "Carbonate + Ether"

    def test_neat_ionic_liquid_without_solvent(self):
        assert cs.classify_electrolyte({"solvents": [], "salts": [{"name": "EMIMTFSI"}]}) == "Ionic liquid (neat)"

    def test_nothing_known(self):
        assert cs.classify_electrolyte({"solvents": [{"name": "<not specified>"}], "salts": []}) == "unspecified"


class TestFigureKey:
    @pytest.mark.parametrize("name,kind,expected", [
        ("Figure5", "main", "Figure5"), ("Fig5", "benchmark", "Figure5"), ("Fig. 5", "main", "Figure5"),
        ("FigureS3", "main", "FigureS3"), ("Table1", "main", "Table1"),
    ])
    def test_main_and_benchmark(self, name, kind, expected):
        assert cs.figure_key(name, {}, kind, "p") == expected

    def test_supplementary_number_comes_from_the_label(self):
        assert cs.figure_key("Figure2", {"original_label": "Supplementary Fig. 24"}, "supplementary", "p") == "FigureS24"
        assert cs.figure_key("FigureS15", {}, "supplementary", "p") == "FigureS15"
        assert cs.figure_key("Figure2", {"original_label": "Supplementary Fig."}, "supplementary", "p") == "Figure2@p"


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
        (_, _, record), = list(cs.iter_records(paper))
        assert record["battery_chemistry"] == ["lithium-metal"]
        assert record["cathode"] == ["NCM811"] and record["anode"] == ["Li"]
        assert record["solvent_class"] == ["Ether"] and record["electrolyte_class"] == ["Ether"]
        assert record["salt"] == ["LiFSI"] and record["additive"] == ["LiNO3"]
        assert record["salt_class"] == ["FSI"] and record["salt_cation"] == ["Li"]
        assert record["property_fom"] == ["coulombic_efficiency"] and record["x_quantity"] == ["cycle_number"]

    def test_v4_fom_is_inferred_from_the_panel_axes(self):
        paper = {"doi": "10.1/b", "path": "b", "data": {"graph_digitization": {"Figure7": _v4_figure()}}, "duplicates": []}
        (_, _, record), = list(cs.iter_records(paper))
        assert record["property_fom"] == ["energy_density"] and record["x_quantity"] == ["power_density"]
        assert record["battery_chemistry"] == ["supercapacitor"]
        assert record["electrolyte_class"] == ["Water"]
        assert record["salt_class"] == ["Hydroxide"] and record["salt_cation"] == ["K"]

    def test_legacy_figure_gives_electrolyte_and_fom_only(self):
        paper = {"doi": "10.1/c", "path": "c", "data": {"graph_digitization": {"Figure10": _legacy_figure()}}, "duplicates": []}
        records = [r for _, _, r in cs.iter_records(paper)]
        assert len(records) == 2
        assert records[0]["property_fom"] == ["ionic_conductivity"] and records[0]["x_quantity"] == ["temperature"]
        assert records[0]["solvent_class"] == ["Carbonate"] and records[0]["salt"] == ["LiPF6"]
        assert records[0]["battery_chemistry"] == [] and records[0]["cathode"] == []


class TestLoadAndCount:
    def test_duplicates_collapse_and_counts_are_per_level(self, tmp_path):
        # Same DOI in two spellings: the v5 copy should win over the legacy one.
        for sub, doi, fig in (("openalex", "10.1/x", _legacy_figure()), ("local", "10.1_x", _v5_figure())):
            d = tmp_path / sub
            d.mkdir()
            (d / "extracted_data.json").write_text(json.dumps({"doi": doi, "graph_digitization": {"F": fig}}))
        other = tmp_path / "other"
        other.mkdir()
        (other / "extracted_data.json").write_text(json.dumps({"doi": "10.1/y", "graph_digitization": {"F": _v5_figure(), "G": _v5_figure()}}))

        papers = cs.load_papers(sorted(str(p) for p in tmp_path.glob("*/extracted_data.json")), tracked=set())
        assert [p["doi"] for p in papers] == ["10.1/x", "10.1/y"]
        assert papers[0]["path"].endswith("local/extracted_data.json") and len(papers[0]["duplicates"]) == 1

        stats = cs.compute_stats(papers, status_counts={})
        corpus = stats["corpus"]
        assert (corpus["papers"], corpus["figures"], corpus["series"]) == (2, 3, 3)
        assert (corpus["tables"], corpus["table_rows"], corpus["text_blocks"], corpus["text_rows"]) == (0, 0, 0, 0)
        assert corpus["papers_by_schema"] == {"5": 2} and corpus["papers_by_source"] == {"main": 2}
        assert corpus["units_by_source"] == {"figure": {"main": 3}, "table": {}, "text": {}}
        chem = stats["histograms"]["battery_chemistry"]["views"]
        assert chem["all"]["papers"] == {"lithium-metal": 2}
        assert chem["all"]["sources"] == {"lithium-metal": 3}
        assert chem["all"]["records"] == {"lithium-metal": 3}
        assert chem["figure"] == chem["all"] and chem["table"]["papers"] == {}

    def test_tracked_path_wins_the_dedupe(self, tmp_path):
        paths = []
        for sub in ("a", "b"):
            d = tmp_path / sub
            d.mkdir()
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
        assert "| value | papers | figure series | table rows | text statements |" in md
        assert "| NCM811 | 1 | 1 | 0 | 0 |" in md


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))
    return str(path)


class TestSources:
    def test_main_supplementary_and_benchmark_merge_per_figure(self, tmp_path):
        main = _write(tmp_path / "openalex_LMB_image" / "10.1_m" / "extracted_data.json",
                      {"doi": "10.1/m", "title": "Paper M", "provider": "openalex",
                       "graph_digitization": {"Figure3": _v5_figure()}})
        supp_fig = dict(_v5_figure(), original_label="Supplementary Fig. 7")
        supp = _write(tmp_path / "data" / "supplementary" / "10.1_m--h" / "extraction" / "r" / "extracted_data.json",
                      {"doi": "10.1/m", "provider": "supplementary", "title": "N/A",
                       "graph_digitization": {"Figure1": supp_fig}})
        bench_dir = tmp_path / "benchmarks" / "source_data" / "data" / "10.1_m"
        _write(bench_dir / "article.json", {"doi": "10.1/m", "title": "Paper M"})
        bench3 = _write(bench_dir / "pred" / "run" / "Fig3_vlm.json", _v5_figure())    # same as main Figure3
        bench5 = _write(bench_dir / "pred" / "run" / "Fig5_vlm.json", _v5_figure())    # new figure

        (paper,) = cs.load_papers([main, supp, bench3, bench5], tracked=set())
        assert paper["doi"] == "10.1/m" and paper["title"] == "Paper M" and paper["provider"] == "openalex"
        assert sorted(paper["units"]["figure"]) == ["Figure3", "Figure5", "FigureS7"]
        assert paper["unit_kinds"]["figure"]["FigureS7"] == "supplementary"
        assert paper["unit_kinds"]["figure"]["Figure5"] == "benchmark"
        assert paper["unit_kinds"]["figure"]["Figure3"] == "main"     # tie: main beats benchmark
        assert paper["sources"] == ["main", "supplementary", "benchmark"]

        stats = cs.compute_stats([paper], {})
        assert stats["corpus"]["figures"] == 3
        assert stats["corpus"]["units_by_source"]["figure"] == {"main": 1, "supplementary": 1, "benchmark": 1}
        assert stats["papers"][0]["sources"] == ["main", "supplementary", "benchmark"]

    def test_two_supplementary_runs_of_one_figure_collapse(self, tmp_path):
        paths = [_write(tmp_path / "data" / "supplementary" / "p" / "extraction" / run / "extracted_data.json",
                        {"doi": "10.1/s", "provider": "supplementary",
                         "graph_digitization": {"Figure1": dict(_v5_figure(), original_label="Supplementary Fig. 2")}})
                 for run in ("a", "b")]
        (paper,) = cs.load_papers(paths, tracked=set())
        assert list(paper["units"]["figure"]) == ["FigureS2"] and len(paper["duplicates"]) == 1

    def test_benchmark_doi_falls_back_to_the_directory_name(self, tmp_path):
        path = _write(tmp_path / "10.1038_abc" / "pred" / "run" / "Fig2_vlm.json", _v5_figure())
        (paper,) = cs.load_papers([path], tracked=set())
        assert paper["doi"] == "10.1038/abc" and list(paper["units"]["figure"]) == ["Figure2"]

    def test_discover_paths_honours_the_switches(self, monkeypatch, tmp_path):
        monkeypatch.setattr(cs, "PROJECT_ROOT", tmp_path)
        _write(tmp_path / "wiley_LMB_image" / "p" / "extracted_data.json", {})
        _write(tmp_path / "data" / "supplementary" / "p" / "extraction" / "r" / "extracted_data.json", {})
        _write(tmp_path / "benchmarks" / "source_data" / "data" / "d" / "pred" / cs.BENCHMARK_RUN / "Fig1_vlm.json", {})
        _write(tmp_path / "benchmarks" / "source_data" / "data" / "d" / "pred" / "other_run" / "Fig1_vlm.json", {})
        assert len(cs.discover_paths()) == 3
        assert len(cs.discover_paths(supplementary=False, benchmark_run=None)) == 1
        assert [p for p in cs.discover_paths(benchmark_run="other_run") if "other_run" in p]

    def test_exported_benchmark_document_counts_as_benchmark(self, tmp_path):
        # ``python -m benchmarks.source_data export`` writes benchmark_LMB_image/<doi>/extracted_data.json.
        path = _write(tmp_path / "benchmark_LMB_image" / "10.1_e" / "extracted_data.json",
                      {"doi": "10.1/e", "provider": "benchmark", "graph_digitization": {"Figure2": _v5_figure()}})
        raw = _write(tmp_path / "10.1_e" / "pred" / "run" / "Fig2_vlm.json", _v5_figure())
        (paper,) = cs.load_papers([path, raw], tracked=set())
        assert list(paper["units"]["figure"]) == ["Figure2"] and paper["sources"] == ["benchmark"]


def _row(salt="LiFSI", fom="ionic_conductivity", is_this_work=True, **extra):
    return {"battery_chemistry": ["lithium-metal"],
            "cell_components": {"cathode": None, "anode": {"name": "Li"}},
            "electrolyte": {"solvents": [{"name": "DME"}], "salts": [{"name": salt}], "additives": []},
            "is_this_work": is_this_work,
            "measurements": [{"property_fom": fom, "value": 1.0, "unit": "mS/cm"},
                             {"property_fom": "other", "property_as_stated": "HOMO (hartree)", "value": -0.3}],
            **extra}


def _table(label, rows, version=4):
    return {"schema_version": version, "source": {"kind": "table", "label": label}, "shared": {}, "rows": rows}


def _text(rows):
    return {"schema_version": 4, "source": {"kind": "text", "label": "In-text statements"}, "shared": {}, "rows": rows}


class TestTablesAndText:
    def _paper(self):
        return {"doi": "10.1/t", "path": "t", "duplicates": [], "data": {
            "graph_digitization": {"Figure1": _v5_figure()},
            "table_extraction": [_table("Table 1", [_row(), _row(salt="LiPF6", fom="coulombic_efficiency")]),
                                 _table("Table 2", [])],
            "text_measurements": _text([_row(salt="LiTFSI", fom="cycle_life", is_this_work=False)]),
        }}

    def test_rows_become_records(self):
        records = list(cs.iter_records(self._paper()))
        assert [(o, k) for o, k, _ in records] == [("figure", "Figure1"), ("table", "Table 1"),
                                                   ("table", "Table 1"), ("text", "In-text statements")]
        _, _, row = records[1]
        assert row["battery_chemistry"] == ["lithium-metal"] and row["anode"] == ["Li"] and row["cathode"] == []
        assert row["solvent_class"] == ["Ether"] and row["salt_class"] == ["FSI"] and row["salt_cation"] == ["Li"]
        assert row["property_fom"] == ["ionic_conductivity", "other"] and row["x_quantity"] == []
        assert row["measurements"] == 2 and row["cited"] is False
        assert records[3][2]["cited"] is True

    def test_counts_per_view_and_level(self):
        stats = cs.compute_stats([self._paper()], {})
        c = stats["corpus"]
        assert (c["figures"], c["series"], c["tables"], c["table_rows"], c["text_blocks"], c["text_rows"]) == (1, 1, 1, 2, 1, 1)
        assert c["measurements"] == 6 and c["cited_rows"] == 1
        assert c["papers_by_origin"] == {"figure": 1, "table": 1, "text": 1}
        salt = stats["histograms"]["salt"]["views"]
        assert salt["all"]["records"] == {"LiFSI": 2, "LiPF6": 1, "LiTFSI": 1}
        assert salt["all"]["sources"] == {"LiFSI": 2, "LiPF6": 1, "LiTFSI": 1}   # Figure1 + Table 1
        assert salt["table"]["records"] == {"LiFSI": 1, "LiPF6": 1}
        assert salt["text"]["papers"] == {"LiTFSI": 1}
        anode = stats["histograms"]["anode"]["views"]
        assert anode["all"]["papers"] == {"Li": 1} and anode["all"]["records"] == {"Li": 4}
        assert stats["histograms"]["x_quantity"]["origins"] == ["figure"]
        assert stats["papers"][0]["table_rows"] == 2 and stats["papers"][0]["measurements"] == 6

    def test_cited_rows_can_be_left_out(self):
        stats = cs.compute_stats([self._paper()], {}, include_cited=False)
        assert stats["corpus"]["text_rows"] == 0 and stats["corpus"]["text_blocks"] == 0
        assert stats["corpus"]["cited_rows"] == 1 and stats["corpus"]["include_cited"] is False
        assert "LiTFSI" not in stats["histograms"]["salt"]["views"]["all"]["records"]

    @pytest.mark.parametrize("name,kind,expected", [
        ("Table 1", "main", "Table1"), ("Table S3", "main", "TableS3"),
        ("Supplementary Table 3", "supplementary", "TableS3"), ("Table 3", "supplementary", "TableS3"),
        ("Supplementary Table 2", "main", "TableS2"), ("Comparison", "main", "Comparison@p"),
    ])
    def test_table_key(self, name, kind, expected):
        assert cs.table_key(name, kind, "p") == expected

    def test_main_and_si_tables_and_text_merge(self, tmp_path):
        main = _write(tmp_path / "openalex_LMB_image" / "x" / "extracted_data.json",
                      {"doi": "10.1/x", "graph_digitization": {},
                       "table_extraction": [_table("Table S1", [_row()])],
                       "text_measurements": _text([_row()])})
        supp = [_write(tmp_path / "data" / "supplementary" / "x" / "extraction" / run / "extracted_data.json",
                       {"doi": "10.1/x", "provider": "supplementary", "graph_digitization": {},
                        "table_extraction": [_table("Supplementary Table 1", [_row(), _row()])],
                        "text_measurements": _text([_row()])})
                for run in ("a", "b")]
        (paper,) = cs.load_papers([main] + supp, tracked=set())
        # Table S1 of the article and Supplementary Table 1 are one table: the SI copy has more rows.
        assert list(paper["units"]["table"]) == ["TableS1"]
        assert paper["unit_kinds"]["table"]["TableS1"] == "supplementary"
        assert sorted(paper["units"]["text"]) == ["Text", "TextS"]
        assert len(paper["duplicates"]) == 1
        stats = cs.compute_stats([paper], {})
        assert stats["corpus"]["table_rows"] == 2 and stats["corpus"]["text_rows"] == 2
        assert stats["corpus"]["units_by_source"] == {"figure": {}, "table": {"supplementary": 1},
                                                      "text": {"main": 1, "supplementary": 1}}

    def test_html_carries_every_view(self):
        html = cs.render_html(cs.compute_stats([self._paper()], {}), top=5)
        for view in ("all", "figure", "table", "text"):
            assert f'value="{view}"' in html


def test_materials_across_series_tables_and_text():
    figure = _v5_figure()
    figure["shared"] = {"cell_components": {"separator": "Celgard 2400", "current_collector": "Cu foil"}}
    cell = figure["series"][0]["cell_components"]
    cell.update(binder={"name": "PVDF"}, current_collector={"name": "Al", "form": "foil"})
    cell["cathode"]["binder"] = "poly(vinylidene fluoride)"
    cell["anode"]["binder"] = "CMC/SBR"
    table = _table("Table 1", [{"cell_components": {"anode": {"binder": "PVDF 5130"}}},
                               {"subject": {"type": "material"}}])
    table["shared"] = figure["shared"]
    text = _text([{"cell_components": {"separator": "PP", "binder": "CMC, SBR",
                                       "current_collector": "copper"}, "is_this_work": False}])
    paper = {"doi": "10.1/demo", "data": {"graph_digitization": {"Figure1": figure},
                                           "table_extraction": [table], "text_measurements": text}}
    stats = cs.compute_stats([paper], {})["histograms"]
    assert stats["separator"]["views"]["all"]["records"] == {"Celgard": 2, "PP": 1}
    assert stats["current_collector"]["views"]["all"]["records"] == {"Al": 1, "Cu": 2}
    assert stats["binder"]["views"]["all"]["records"] == {"PVDF": 2, "CMC": 2, "SBR": 2}
    assert stats["binder"]["views"]["all"]["papers"] == {"PVDF": 1, "CMC": 1, "SBR": 1}
    uncited = cs.compute_stats([paper], {}, include_cited=False)["histograms"]
    assert uncited["current_collector"]["views"]["all"]["sources"] == {"Al": 1, "Cu": 1}
    assert uncited["binder"]["views"]["text"]["records"] == {}


def test_cell_format_by_source_and_record():
    figure = _v5_figure()
    figure["shared"] = {"cell_design": {"cell_format": "CR2032"}}
    figure["series"].append({"cell_design": {"cell_format": {"value": "coin"}}})
    table = _table("Table 1", [{"cell_design": {"cell_format": "pouch cell"}},
                               {"cell_design": {"cell_format": None}},
                               {"subject": {"type": "material"}}])
    table["shared"] = figure["shared"]
    text = _text([{"cell_design": {"cell_format": "unknown"}},
                  {"cell_design": {"cell_format": "Swagelok"}, "is_this_work": False}])
    paper = {"doi": "10.1/demo", "data": {"graph_digitization": {"Figure1": figure},
                                           "table_extraction": [table], "text_measurements": text}}
    views = cs.compute_stats([paper], {})["histograms"]["cell_format"]["views"]
    assert views["all"]["papers"] == {"coin": 1, "pouch": 1, "swagelok": 1}
    assert views["all"]["sources"]["coin"] == 2
    assert views["figure"]["records"] == {"coin": 2}
    assert views["table"]["records"] == {"coin": 1, "pouch": 1}
    assert views["text"]["records"] == {"swagelok": 1}
    uncited = cs.compute_stats([paper], {}, include_cited=False)["histograms"]
    assert uncited["cell_format"]["views"]["text"]["records"] == {}


def test_missing_materials_and_generic_labels_are_ignored():
    row = {"cell_components": {"separator": "separator", "binder": {"name": "binder"},
                               "current_collector": "unspecified"}}
    for record in cs._row_records(_text([{}, row])):
        assert record["separator"] == record["binder"] == record["current_collector"] == []
