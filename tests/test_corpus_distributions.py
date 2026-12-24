"""Distribution semantics and offline CLI smoke tests."""

import csv
import json

import numpy as np
import pytest

import corpus_distributions as cd


@pytest.fixture
def extraction(tmp_path):
    path = tmp_path / "extracted_data.json"
    data = {
        "doi": "10.1000/a",
        "graph_digitization": {"Fig1": {
            "schema_version": 8,
            "panels": {
                "a": {"y_unit": "V", "y2_label": "Coulombic efficiency", "y2_unit": "%"},
                "b": {"property_fom": ["viscosity"], "y_unit": "Pa.s", "x_quantity": "category"},
                "c": {"y_label": "lnσ", "y_unit": "S/cm"},
            },
            "series": [
                {"panel": "a", "y_axis": "right", "data_points": [[1, 98], [2, 100], [3, 90]]},
                {"panel": "b", "data_points": [{"y": 0.004}, {"y": 0.006}]},
                {"panel": "a", "y_unit": "mS cm^-1", "property_fom": ["ionic_conductivity"],
                 "data_points": [{"y": "3"}, {"y": 5}]},
                {"panel": "c", "property_fom": ["ionic_conductivity"], "data_points": [{"y": 0.3}]},
                {"panel": "a", "property_fom": ["specific_capacity", "coulombic_efficiency"],
                 "data_points": [[1, 45]]},
            ],
        }},
        "table_extraction": [{
            "shared": {"battery_chemistry": ["lithium-ion"]},
            "rows": [{"measurements": [
                {"property_fom": "viscosity", "value": 7, "unit": "cP"},
                {"property_fom": "capacity", "value": 0.13, "unit": "Ah/g"},
                {"property_fom": "capacity", "value": 3, "unit": "mAh/cm²"},
                {"property_fom": "capacity", "value": 1, "unit": "Ah"},
            ]}, {"is_this_work": False, "measurements": [
                {"property_fom": "viscosity", "value": 9, "unit": "cP"}]}],
        }],
        "text_measurements": {"rows": [{"measurements": [
            {"property_fom": "ionic_conductivity", "canonical_value": 0.002, "canonical_unit": "S/cm"},
            {"property_fom": "viscosity", "value": 30, "unit": "cSt"},
            {"property_fom": "viscosity", "value": 2, "unit": "cP", "value_as_stated": "<2"},
            {"property_fom": "coulombic_efficiency", "value": 200, "unit": "%"},
            {"property_fom": "coulombic_efficiency", "value": True, "unit": "%"},
            {"property_fom": "coulombic_efficiency", "value": "nan", "unit": "%"},
        ]}]},
    }
    path.write_text(json.dumps(data))
    return str(path)


def test_comparable_values_and_exclusions(extraction):
    papers = cd.cs.load_papers([extraction, extraction], set())
    values, excluded = cd.collect(papers, cd.DEFAULTS)
    assert [(v.property_fom, v.value, v.n_raw) for v in values] == [
        ("coulombic_efficiency", 98, 3), ("viscosity", 4, 1), ("viscosity", 6, 1),
        ("ionic_conductivity", 0.004, 2), ("viscosity", 7, 1),
        ("specific_capacity", 130, 1), ("viscosity", 9, 1), ("ionic_conductivity", 0.002, 1),
    ]
    assert {k[-1]: count for k, count in excluded.items()} == {
        "ambiguous property": 1, "transformed axis or property": 1, "missing or incompatible unit": 1,
        "invalid value": 2, "inequality": 1, "outside plausibility range": 1,
    }
    values, _ = cd.collect(papers, ["areal_capacity", "capacity"], group_by="chemistry")
    assert [(v.value, v.unit, v.group) for v in values] == [
        (3, "mAh/cm2", "lithium-ion"), (1000, "mAh", "lithium-ion")]


def test_levels_and_filters(extraction):
    papers = cd.cs.load_papers([extraction], set())
    values, _ = cd.collect(papers, ["coulombic_efficiency"], level="point", include_flagged=True)
    assert [v.value for v in values] == [98, 100, 90, 200]
    values, _ = cd.collect(papers, ["viscosity"], group_by="none", exclude_cited=True)
    papers_only, groups = cd.aggregate(values, "none", "paper")
    assert groups == ["All"]
    assert [(v.value, v.n_raw) for v in papers_only] == [(6, 3)]
    values, _ = cd.collect(papers, ["viscosity"], origin="table")
    assert [v.value for v in values] == [7, 9]


def test_swarm_is_bounded_and_reproducible():
    ys = np.array([0.2, 0.2, 0.2, 0.8, 0.81])
    x, size = cd.swarm_positions(ys, 40, 100)
    assert np.array_equal(x, cd.swarm_positions(ys, 40, 100)[0])
    assert len(set(x[:3])) == 3
    assert np.max(np.abs(x)) + size / 2 <= 20
    dense, _ = cd.swarm_positions(np.ones(200), 10, 100)
    assert np.max(np.abs(dense)) <= 5


@pytest.mark.parametrize("layers", ["violin", "bar", "swarm", "violin+swarm", "violin+bar",
                                    "bar+swarm", "violin+bar+swarm"])
def test_plot_modes(tmp_path, extraction, layers):
    assert cd.main([extraction, "--out", str(tmp_path), "--properties", "viscosity",
                    "--group-by", "none", "--plot", layers, "--format", "svg"]) == 0
    svg = (tmp_path / "distributions.svg").read_text()
    assert "Viscosity" in svg and "mPa s" in svg
    with (tmp_path / "summary.csv").open() as fh:
        summary, = csv.DictReader(fh)
    assert summary["median"] == "6.5" and summary["n"] == "4"
    assert len((tmp_path / "values.csv").read_text().splitlines()) == 5


def test_no_data_and_invalid_modes(tmp_path, extraction):
    assert cd.main([extraction, "--out", str(tmp_path), "--properties", "density"]) == 1
    assert not (tmp_path / "distributions.pdf").exists()
    for args in (["--plot", "bar", "--scale", "log"], ["--plot", "unknown"]):
        with pytest.raises(SystemExit, match="2"):
            cd.main(args)


@pytest.fixture
def electrolytes(tmp_path):
    def row(chemistry, salts, value, **extra):
        return {"battery_chemistry": chemistry,
                "electrolyte": {"salts": [{"name": s} for s in salts]},
                "measurements": [{"property_fom": "viscosity", "value": value, "unit": "cP"}],
                **extra}

    data = {"doi": "10.1000/b", "table_extraction": [{
        "shared": {"electrolyte": {"salts": [{"name": "NaPF6"}]}},
        "rows": [
            row(["lithium-ion"], ["LiFSI", "LiTFSI"], 1),
            row(["sodium-ion"], [], 2),
            row(["lithium-metal"], ["LiFSI", "NaFSI"], 3),
            row(["other"], ["ZnSO4"], 4),
            row([], [], 5, electrolyte_is_complete=True),
            row(["lithium-ion", "sodium-ion"], [], 6, subject={"type": "material"}),
            row(["lithium-ion"], ["LiFSI", "unspecified"], 7),
        ],
    }]}
    path = tmp_path / "ions.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_selected_chemistries_preserve_order_and_exclude_catchalls(tmp_path, electrolytes):
    args = [electrolytes, "--properties", "viscosity", "--format", "svg", "--out", str(tmp_path)]
    assert cd.main(args + ["--chemistries", "sodium-ion", "Lithium-Ion", "lithium-ion"]) == 0
    with (tmp_path / "summary.csv").open() as fh:
        assert [(r["group"], r["n"]) for r in csv.DictReader(fh)] == [
            ("sodium-ion", "1"), ("lithium-ion", "2")]
    assert cd.main(args + ["--group-by", "chemistry"]) == 0
    with (tmp_path / "summary.csv").open() as fh:
        assert {r["group"] for r in csv.DictReader(fh)} == {"lithium-ion", "sodium-ion", "lithium-metal"}


def test_salt_groups_do_not_infer_from_chemistry_or_duplicate_mixtures(electrolytes):
    papers = cd.cs.load_papers([electrolytes], set())
    values, excluded = cd.collect(papers, ["viscosity"], group_by="cation")
    assert [(v.group, v.value) for v in values] == [("Li", 1), ("Na", 2), ("Zn", 4)]
    assert sum(excluded.values()) == 4
    assert {k[-1] for k in excluded} == {"multiple cation", "unspecified cation", "unresolved cation"}
    values, _ = cd.collect(papers, ["viscosity"], group_by="anion")
    assert [(v.group, v.value) for v in values] == [("PF6", 2), ("FSI", 3), ("Sulfate", 4)]


def test_ion_listing_and_chemistry_filter(electrolytes, capsys):
    assert cd.main([electrolytes, "--group-by", "ion", "--properties", "viscosity", "--ions", "Na", "Li",
                    "--chemistries", "lithium-ion", "sodium-ion", "--list-groups"]) == 0
    assert capsys.readouterr().out.splitlines() == ["cation\tviscosity", "Na\t1", "Li\t1"]


def test_more_than_six_chemistries_are_paginated(tmp_path):
    path = tmp_path / "example.json"
    rows = [{"battery_chemistry": [f"chem-{i}"],
             "measurements": [{"property_fom": "viscosity", "value": 1, "unit": "cP"}]}
            for i in range(7)]
    path.write_text(json.dumps({"text_measurements": {"rows": rows}}))
    assert cd.main([str(path), "--properties", "viscosity", "--group-by", "chemistry",
                    "--format", "svg", "--out", str(tmp_path)]) == 0
    assert "chem-6" in (tmp_path / "distributions_2.svg").read_text()
    assert len((tmp_path / "summary.csv").read_text().splitlines()) == 8


def test_reported_recipe_components_and_units(tmp_path):
    contents = {
        "solvents": [{"name": "EC", "amount": 3, "unit": "v/v"},
                     {"name": "EMC", "amount": 7, "unit": "v:v"}],
        "salts": [{"name": "LiPF6", "concentration": 500, "unit": "mM", "mol_fraction": 0.3},
                  {"name": "LiFSI", "concentration": 2, "unit": "m"},
                  {"name": "LiCl", "concentration": 5, "unit": "M", "unit_origin": "salt_sum_matches_total"},
                  {"name": "LiTFSI", "concentration": 4, "unit": "M",
                   "quantity_as_extracted": {"value": 4, "unit": None}}],
        "additives": [{"name": "FEC", "amount": 2, "unit": "wt%"},
                      {"name": "VC", "amount": 1, "unit": "vol%"},
                      {"name": "X", "amount": 6, "unit": "%"},
                      {"name": "LiNO3", "amount": 50, "unit": "mM"}],
    }
    rows = [{"electrolyte": contents, "measurements": [{}, {}]},
            {"electrolyte": {"solvents": [{"name": "DME", "amount": 1, "unit": "v:v"}]}},
            {"electrolyte": {"solvents": [{"name": "EC", "amount": 1, "unit": "w:w"},
                                          {"name": "DMC", "amount": 1, "unit": "w/w"}]}}]
    path = tmp_path / "recipe.json"
    path.write_text(json.dumps({"table_extraction": [{"rows": rows}]}))
    papers = cd.cs.load_papers([str(path)], set())
    values, audit = cd.collect(papers, cd.RECIPE_UNITS)
    assert [(v.component, v.value, v.unit) for v in values] == [
        ("EC", 3, "v:v"), ("EMC", 7, "v:v"), ("LiPF6", 0.5, "M"), ("LiFSI", 2, "m"),
        ("FEC", 2, "wt%"), ("VC", 1, "vol%"), ("LiNO3", 0.05, "M"),
        ("EC", 1, "w:w"), ("DMC", 1, "w:w")]
    assert values[2].field_path == "electrolyte.salts[0]" and values[2].extracted_unit == "mM"
    assert {key[-1] for key in audit} == {"no solvent mixture", "missing original unit",
                                         "inferred or default quantity", "missing or ambiguous recipe unit"}


def test_reported_conditions_are_distinct_per_record(tmp_path):
    rows = [{
        "conditions": {"temperature": {"value": 25, "unit": "°C", "source": "default"},
                       "current_density": {"value": [1, 2, 1], "unit": "A/g"},
                       "C_rate": {"value": ["C/10", 0.5], "unit": "C"},
                       "voltage_range": {"value": [4200, 2500], "unit": "mV"}},
        "cell_design": {"n_p_ratio": {"value": 1.2, "source": "paper_text"},
                        "electrolyte_amount": {"value": 0.2, "unit": "mL"}},
        "measurements": [
            {"conditions": {"temperature": {"value": 298.15, "unit": "K"},
                            "current_density": {"value": 1000, "unit": "mA/g"}}, "cycle_number": 500},
            {"conditions": {"temperature": {"value": 25, "unit": "°C"}}, "cycle_number": 500}],
    }, {
        "cell_design": {"n_p_ratio": {"value": 2, "source": "inferred"}},
        "conditions": {"current_density": {"value": 100, "unit": "µA/cm²"}},
    }]
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"text_measurements": {"rows": rows}}))
    values, audit = cd.collect(cd.cs.load_papers([str(path)], set()), cd.CONDITION_UNITS, include_flagged=True)
    assert [(v.property_fom, v.value) for v in values] == [
        ("temperature", 25), ("gravimetric_current_density", 1000), ("gravimetric_current_density", 2000),
        ("c_rate", 0.1), ("c_rate", 0.5), ("n_p_ratio", 1.2), ("lower_cutoff_voltage", 2.5),
        ("upper_cutoff_voltage", 4.2), ("cycle_number", 500), ("electrolyte_volume", 200),
        ("areal_current_density", 0.1)]
    assert sum(audit.values()) == 2


def test_recipe_conditions_cli_and_shared_fields(tmp_path):
    path = tmp_path / "paper.json"
    shared = {"electrolyte": {"salts": [{"name": "NaPF6", "concentration": 1, "unit": "M"}]},
              "conditions": {"C_rate": {"value": 0.5, "unit": "C"}}}
    series = [{"data_points": [[1, 90], [2, 95]], "property_fom": ["coulombic_efficiency"], "y_unit": "%"},
              {"electrolyte_is_complete": True, "conditions": {"C_rate": {"value": 1, "unit": "C"}}}]
    path.write_text(json.dumps({"graph_digitization": {"Figure1": {"shared": shared, "series": series}}}))
    assert cd.main([str(path), "--recipe", "molarity", "--conditions", "C_rate", "--level", "paper",
                    "--format", "svg", "--out", str(tmp_path)]) == 0
    with (tmp_path / "summary.csv").open() as fh:
        assert [(r["property_fom"], r["n_raw"], r["median"]) for r in csv.DictReader(fh)] == [
            ("molarity", "1", "1.0"), ("c_rate", "2", "0.75")]
    assert cd.main([str(path), "--properties", "coulombic_efficiency", "--conditions", "--recipe",
                    "--group-by", "cation", "--format", "svg", "--out", str(tmp_path)]) == 0
    with (tmp_path / "values.csv").open() as fh:
        assert {r["property_fom"] for r in csv.DictReader(fh)} == {"molarity", "c_rate", "coulombic_efficiency"}
