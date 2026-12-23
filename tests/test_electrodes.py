"""Offline regression coverage for electrode identity and grounded metadata."""
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest
from rdflib import Literal

from libs.figure.component_names import normalize_component
from libs.figure.electrodes import (
    annotate_electrodes, composition_key, formula, lookup_composition,
    normalize_electrode, remember_aliases, scan_electrodes,
)
from libs.figure.vlm_digitizer import normalize_vlm_result
from libs.kg.builder import build_paper_graph
from libs.kg.ontology import ALIME, cell_hash
from libs.records.schema import normalize_records
from libs.supplementary.context import grounded_facts


@pytest.fixture
def table(tmp_path):
    path = tmp_path / "cathode_anode_list.csv"
    path.write_text("abbr,name,category,composition\n"
                    "NMC811,Lithium nickel manganese cobalt oxide,cathode,LiNi0.8Mn0.1Co0.1O2\n"
                    "NCM811,Lithium nickel manganese cobalt oxide,cathode,LiNi0.8Mn0.1Co0.1O2\n"
                    "LFP,Lithium iron phosphate,cathode,LiFePO4\n"
                    "LTO,Lithium titanate,anode,Li4Ti5O12\n")
    return path


def fact(field, value, *, target="NMC811", role="cathode", sample="", unit=None, portable=False):
    shown = f"{value} {unit or ''}".strip()
    quote = f"{sample + ': ' if sample else ''}{target} has {field} {shown}."
    return grounded_facts([{"kind": "electrode", "field": field, "target": target,
                           "role": role, "sample": sample, "value": value, "unit": unit,
                           "passage_id": "p1", "quote": quote, "portable_alias": portable}],
                          [{"id": "p1", "text": quote, "asset_id": "si1", "sha256": "abc", "location": "page2"}])[0]


def block(name="NMC811", label="A"):
    return {"label": label, "cell_components": {"cathode": {"name": name}}, "measurements": []}


@pytest.fixture
def crystal_table(tmp_path):
    path = tmp_path / "cathode_anode_list.csv"
    path.write_text(
        "abbr,name,category,composition,crystal_system,space_group,space_group_no,structure_type,reference\n"
        "LFP,Lithium iron phosphate,cathode,LiFePO4,orthorhombic,Pnma,62,Olivine,https://example.org/lfp\n"
        "LNMO-dis,Disordered LNMO,cathode,LiNi0.5Mn1.5O4,cubic,Fd-3m,227,Disordered spinel,\n"
        "LNMO-ord,Ordered LNMO,cathode,LiNi0.5Mn1.5O4,cubic,P4332,212,Ordered spinel,\n"
        "Zn,Zinc,anode,Zn,hexagonal,P63/mmc,194,Metal,\n"
        "HC,Hard carbon,anode,C,disordered_amorphous,not_applicable,,Amorphous,\n")
    return path


def test_crystal_lookup_provenance_and_idempotence(crystal_table):
    comp = normalize_electrode(normalize_component("LFP"), "cathode", crystal_table)
    assert comp["crystal_system"] == "orthorhombic"
    assert comp["space_group"] == "Pnma"
    for field in ("crystal_system", "space_group"):
        assert comp[f"{field}_source"] == "table:cathode_anode_list.csv"
        assert comp["electrode_lookup"][field]["matches"][0]["reference"] == "https://example.org/lfp"
    saved = deepcopy(comp)
    assert normalize_electrode(comp, "cathode", crystal_table) == saved


@pytest.mark.parametrize("reported", [
    {"phase": "maricite"}, {"phase": "high pressure"},
    {"crystal_system": "monoclinic"}, {"space_group": "P21/c"},
    {"composition": "FePO4"},
])
def test_crystal_lookup_respects_incompatible_reported_metadata(crystal_table, reported):
    comp = normalize_electrode({"name": "LFP", **reported}, "cathode", crystal_table)
    for field in ("crystal_system", "space_group"):
        assert comp[field] == reported.get(field)
    assert "electrode_lookup" not in comp


def test_crystal_lookup_compatible_phase_and_numeric_group(crystal_table):
    comp = normalize_electrode({"name": "LFP", "phase": "olivine", "space_group": 62}, "cathode", crystal_table)
    assert comp["space_group"] == "62"  # preserve the reported representation
    assert comp["crystal_system"] == "orthorhombic"
    assert "space_group" not in comp["electrode_lookup"]


def test_polymorph_ambiguity_and_specific_aliases(crystal_table):
    comp = normalize_electrode({"name": "LiNi0.5Mn1.5O4"}, "cathode", crystal_table)
    assert comp["crystal_system"] == "cubic"
    assert comp["space_group"] is None
    for name, group in (("LNMO-dis", "Fd-3m"), ("LNMO-ord", "P4332")):
        assert normalize_electrode({"name": name}, "cathode", crystal_table)["space_group"] == group
    comp = normalize_electrode({"name": "LiNi0.5Mn1.5O4", "phase": "ordered spinel"}, "cathode", crystal_table)
    assert comp["space_group"] == "P4332"


def test_inapplicable_polymorph_prevents_space_group_consensus(crystal_table):
    with crystal_table.open("a") as stream:
        stream.write("LNMO-alt,Alternate LNMO,cathode,LiNi0.5Mn1.5O4,,not_applicable,,Amorphous,\n")
    comp = normalize_electrode({"name": "LiNi0.5Mn1.5O4"}, "cathode", crystal_table)
    assert comp["crystal_system"] is None and comp["space_group"] is None


def test_phase_evidence_alone_removes_previous_defaults(crystal_table):
    row = block("LFP")
    output = {"text_measurements": {"rows": [row]}}
    annotate_electrodes(output, table=crystal_table)
    output["electrode_context"] = {"facts": [fact("phase", "maricite", target="LFP")]}
    annotate_electrodes(output, table=crystal_table)
    comp = row["cell_components"]["cathode"]
    assert comp["phase"] == "maricite"
    assert comp["crystal_system"] is None and comp["space_group"] is None
    assert "electrode_lookup" not in comp


def test_crystal_lookup_does_not_use_parent_of_modified_material(crystal_table):
    comp = normalize_component({"name": "LFP (Al2O3-coated)", "composition": "LiFePO4"})
    normalize_electrode(comp, "cathode", crystal_table)
    assert comp["crystal_system"] is None and comp["space_group"] is None


def test_crystal_lookup_elements_inapplicable_and_role(crystal_table):
    comp = normalize_electrode({"name": "Zn"}, "anode", crystal_table)
    assert comp["composition"] is None
    assert comp["crystal_system"] == "hexagonal" and comp["space_group"] == "P63/mmc"
    for name, role in (("HC", "anode"), ("Zn", "cathode"), ("unknown", "cathode")):
        comp = normalize_electrode({"name": name}, role, crystal_table)
        assert comp["crystal_system"] is None and comp["space_group"] is None


def test_paper_evidence_replaces_defaults_and_alternate_phase_removes_them(crystal_table):
    row = block("LFP")
    output = {"table_extraction": [{"rows": [row]}]}
    annotate_electrodes(output, table=crystal_table)
    assert row["cell_components"]["cathode"]["space_group"] == "Pnma"
    output["supplementary_context"] = {"facts": [
        fact("phase", "maricite", target="LFP"), fact("space_group", "P21/c", target="LFP")]}
    annotate_electrodes(output, table=crystal_table)
    comp = row["cell_components"]["cathode"]
    assert comp["space_group"] == "P21/c" and comp["space_group_source"] == "supplementary"
    assert comp["crystal_system"] is None
    assert "electrode_lookup" not in comp and "crystal_system_source" not in comp
    saved = deepcopy(output)
    annotate_electrodes(output, table=crystal_table)
    assert output == saved


def test_conflicting_phase_facts_prevent_crystal_defaults(crystal_table):
    row = block("LFP")
    output = {"text_measurements": {"rows": [row]}, "electrode_context": {"facts": [
        fact("phase", "olivine", target="LFP"), fact("phase", "maricite", target="LFP")]}}
    annotate_electrodes(output, table=crystal_table)
    comp = row["cell_components"]["cathode"]
    assert comp["crystal_system"] is None and comp["space_group"] is None
    assert "phase" in comp["electrode_conflicts"]


def test_lookup_provenance_survives_records_and_kg(crystal_table):
    comp = normalize_electrode({"name": "LFP"}, "cathode", crystal_table)
    raw = {"rows": [{"label": "A", "cell_components": {"cathode": comp},
                     "measurements": [{"property_fom": "discharge_capacity", "value": 150, "unit": "mAh/g"}]}]}
    records = normalize_records(raw, {"table_number": "1"}, "text")
    graph = build_paper_graph({"doi": "10.1000/example", "table_extraction": [records]})
    assert list(graph.triples((None, ALIME.spaceGroup, Literal("Pnma"))))
    for predicate in (ALIME.crystalSystemSource, ALIME.spaceGroupSource):
        assert list(graph.triples((None, predicate, Literal("table:cathode_anode_list.csv"))))
    assert list(graph.objects(None, ALIME.electrodeLookup))


def test_reported_shared_structure_takes_precedence_over_series_defaults():
    raw = {"shared": {"cell_components": {"cathode": {"name": "LFP", "space_group": "P21/c", "phase": "alternate"}}},
           "series": [{"label": "A", "cell_components": {"cathode": {"name": "LFP"}}}]}
    result = normalize_vlm_result(raw)
    comp = result["series"][0]["cell_components"]["cathode"]
    assert comp["space_group"] == "P21/c"
    assert comp["crystal_system"] is None
    assert "electrode_lookup" not in comp
    raw["series"][0]["measurements"] = [{"property_fom": "discharge_capacity", "value": 150, "unit": "mAh/g"}]
    records = normalize_records({"shared": raw["shared"], "rows": raw["series"]}, {"table_number": "1"}, "text")
    assert records["rows"][0]["cell_components"]["cathode"]["space_group"] == "P21/c"


def test_lookup_alias_role_formula_order_and_nonmatches(table):
    expected = "LiNi0.8Mn0.1Co0.1O2"
    for name in ("NMC-811", "NCM811", "lithium nickel manganese cobalt oxide", "LiNi0.8Co0.1Mn0.1O2"):
        assert lookup_composition(name, "cathode", table) == expected
    assert lookup_composition("LTO", "anode", table) == "Li4Ti5O12"
    for name in ("NMC", "NCA811", "NMC811-C", "unknown"):
        assert lookup_composition(name, "cathode", table) is None
    assert lookup_composition("LTO", "cathode", table) is None


def test_ambiguous_full_name_does_not_choose_a_ratio(table):
    with table.open("a") as stream:
        stream.write("NMC622,Lithium nickel manganese cobalt oxide,cathode,LiNi0.6Mn0.2Co0.2O2\n")
    assert lookup_composition("Lithium nickel manganese cobalt oxide", "cathode", table) is None


def test_fraction_unicode_symbolic_and_phase_formulas():
    assert formula("LiNi₀.₈Mn₀.₁Co₀.₁O₂") == "LiNi0.8Mn0.1Co0.1O2"
    assert formula("P2-Na2/3Fe1/3Mn2/3O2") == "Na0.666666666667Fe0.333333333333Mn0.666666666667O2"
    assert formula("LiNi1-xMnxO2") == "LiNi1-xMnxO2"
    assert formula("Na3V2(PO4)3") == "Na3V2(PO4)3"
    assert formula("NMC811") is None
    assert composition_key("LiNi0.8Mn0.1Co0.1O2") == composition_key("LiNi0.8Co0.1Mn0.1O2")


@pytest.mark.parametrize("name", ["Li foil", "Zn", "graphite", "graphene", "hard carbon", "Cu", "NCA"])
def test_no_invented_metal_carbon_or_family_formula(name, table):
    comp = normalize_component(name)
    normalize_electrode(comp, "anode", table)
    assert comp["composition"] is None


def test_normalization_preserves_metadata_reported_name_and_separate_crystals(table):
    comp = normalize_component({"name": "NMC-811", "as_stated": "NMC-811 cathode",
                                "crystal": "hexagonal (R-3m)", "coating": "Al2O3",
                                "active_material_content": {"value": 80, "unit": "wt.%"}})
    normalize_electrode(comp, "cathode", table)
    assert comp["as_stated"] == "NMC-811 cathode"
    assert comp["crystal_system"] == "hexagonal" and comp["space_group"] == "R-3m"
    assert comp["active_material_content"] == {"value": 80.0, "unit": "wt%"}
    again = normalize_component(comp)
    normalize_electrode(again, "cathode", table)
    assert again == comp
    assert normalize_component("NCA811")["name"] != "NCM811"
    assert normalize_component("NMC532")["name"] == "NCM523"


def test_shared_metadata_inheritance_is_independent_and_role_scoped():
    parsed = {"shared": {"cell_components": {"cathode": {"name": "NMC811", "binder": "PVDF",
        "binder_content": {"value": 10, "unit": "wt%"}}}},
        "series": [{"label": "A", "cell_components": {"cathode": {"name": "NCM811", "coating": "Al2O3"}}},
                   {"label": "B"}, {"label": "C", "cell_components": {"cathode": {"name": "LFP"}}}]}
    series = normalize_vlm_result(parsed)["series"]
    assert series[0]["cell_components"]["cathode"]["binder"] == "PVDF"
    series[0]["cell_components"]["cathode"]["binder_content"]["value"] = 5
    assert series[1]["cell_components"]["cathode"]["binder_content"]["value"] == 10
    assert series[2]["cell_components"]["cathode"]["binder"] is None


def test_scoped_si_enrichment_conflicts_and_cited_rows(table):
    rows = [block(label="A"), block(label="B"), {**block(label="A"), "is_this_work": False}]
    output = {"table_extraction": [{"rows": rows}], "supplementary_context": {"facts": [
        fact("coating", "Al2O3", sample="A"), fact("binder", "PVDF", sample="A"),
        fact("binder_content", 10, sample="A", unit="wt%"), fact("crystal_system", "hexagonal"),
        fact("space_group", "R-3m"), fact("morphology", "spherical", sample="B"),
        fact("morphology", "rod-like", sample="B")]}}
    annotate_electrodes(output, table=table)
    a, b, cited = [r["cell_components"]["cathode"] for r in rows]
    assert a["coating"] == "Al2O3" and a["binder"] == "PVDF"
    assert a["binder_content"]["value"] == 10
    assert b["coating"] is None and cited["coating"] is None
    assert b["morphology"] is None and "morphology" in b["electrode_conflicts"]
    assert a["electrode_evidence"]["coating"]["asset_id"] == "si1"
    saved = deepcopy(output)
    annotate_electrodes(output, table=table)
    assert output == saved


def test_modified_parenthetical_sample_does_not_inherit_parent_metadata(table):
    row = block("NMC811 (Al2O3-coated)")
    output = {"text_measurements": {"rows": [row]}, "electrode_context": {"facts": [fact("binder", "PVDF")]}}
    annotate_electrodes(output, table=table)
    comp = row["cell_components"]["cathode"]
    assert comp["name"] != "NCM811"
    assert comp["composition"] is None and comp["binder"] is None


def test_invalid_ungrounded_facts_and_units_are_rejected():
    quote = "LTO anode binder content is 10 wt%."
    passage = {"id": "p1", "text": quote, "asset_id": "main", "sha256": "", "location": "p1"}
    raw = {"kind": "electrode", "role": "anode", "target": "LTO", "field": "binder_content",
           "value": 10, "unit": "wt%", "quote": quote, "passage_id": "p1"}
    assert len(grounded_facts([raw], [passage])) == 1
    for change in ({"value": 20}, {"sample": "A"}, {"role": "separator"}, {"target": "all"},
                   {"unit": None}, {"passage_id": "fake"}, {"quote": "Invented quote for LTO 10 wt%."}):
        assert grounded_facts([{**raw, **change}], [passage]) == []


def test_main_scan_fallback_and_formula_csv_audit(table):
    quote = "The NaFeO2 (NFO) cathode was prepared."
    raw = {"kind": "electrode", "role": "cathode", "target": "NFO", "field": "composition",
           "value": "NaFeO2", "portable_alias": True, "quote": quote, "passage_id": "main:0:0"}
    llm = Mock(predict=Mock(return_value=json.dumps({"facts": [raw]})))
    context = scan_electrodes([quote], llm)
    assert len(context["facts"]) == 1
    output = {"doi": "10.1/test", "text_measurements": {"rows": [block("NFO")]}, "electrode_context": context}
    annotate_electrodes(output, table=table, update_table=True)
    comp = output["text_measurements"]["rows"][0]["cell_components"]["cathode"]
    assert comp["composition"] == "NaFeO2" and comp["composition_source"] == "paper_text"
    assert lookup_composition("NFO", "cathode", table) == "NaFeO2"
    audit = [json.loads(line) for line in table.with_suffix(".evidence.jsonl").read_text().splitlines()]
    assert len(audit) == 1 and audit[0]["evidence"]["quote"] == quote
    assert remember_aliases(context["facts"], table=table) == []
    # Conflicting papers cannot silently overwrite a curated mapping.
    changed = deepcopy(context["facts"])
    changed[0]["value"] = "NaMnO2"
    assert remember_aliases(changed, table=table) == []
    assert lookup_composition("NFO", "cathode", table) == "NaFeO2"


def test_a_cited_works_alias_reaches_the_table_but_not_the_records(table):
    # Review 10.1039/d6ee03563a: every definition is cited work.
    quote = ("the electrolyte forms a stable CEI layer on NaNi0.68Mn0.22Co0.1O2 (NaNMC), "
             "with a morphology of secondary spheres")
    alias = {"kind": "electrode", "role": "cathode", "target": "NaNMC", "field": "composition",
             "value": "NaNi0.68Mn0.22Co0.1O2", "portable_alias": True, "literature": True,
             "quote": quote, "passage_id": "main:0:0"}
    other = {**alias, "field": "morphology", "value": "secondary spheres", "portable_alias": False}
    llm = Mock(predict=Mock(return_value=json.dumps({"facts": [alias, other]})))
    context = scan_electrodes([quote], llm)
    assert [f["field"] for f in context["facts"]] == ["composition"]   # no other cited-work facts
    output = {"doi": "10.1039/d6ee03563a", "electrode_context": context,
              "text_measurements": {"rows": [block("NaNMC")]}}
    annotate_electrodes(output, table=table, update_table=True)
    assert lookup_composition("NaNMC", "cathode", table) == "NaNi0.68Mn0.22Co0.1O2"
    comp = output["text_measurements"]["rows"][0]["cell_components"]["cathode"]
    assert "electrode_evidence" not in comp              # never cited as this paper's evidence


@pytest.mark.parametrize("abbr, formula_text, ok", [
    ("Na-CNFM", "NaCu1/9Ni2/9Fe1/3Mn1/3O2", True),
    ("NaNMC", "NaNi0.68Mn0.22Co0.1O2", True),
    ("NFM111", "NaNi1/3Fe1/3Mn1/3O2", True),
    ("O3-NNMO", "O3-NaNi0.5Mn0.5O2", True),        # a layered phase is part of the identity
    ("P2-NaNMC", "P2-NaNi0.68Mn0.22Co0.1O2", True),
    ("Fe-NMC", "NaNi0.6Fe0.1Mn0.3O2", False),     # a dopant prefix is a sample, not an alias
    ("Mg-NFM", "NaNi0.3Mg0.03Fe0.3Mn0.37O2", False),
    ("P-NFM", "NaNi0.3Fe0.3Mn0.4O2", False),      # an element symbol, not a phase
    ("Nmc", "NaNi0.6Mn0.3Co0.1O2", False),
])
def test_alkali_prefixed_aliases_are_portable(table, abbr, formula_text, ok):
    candidate = fact("composition", formula_text, target=abbr, portable=True)
    candidate["evidence"]["quote"] = f"{formula_text} ({abbr}) cathode."
    added = remember_aliases([candidate], table=table)
    assert bool(added) is ok
    if ok:
        assert lookup_composition(abbr, "cathode", table) == formula(formula_text)


def test_main_failure_does_not_discard_results():
    result = scan_electrodes(["The cathode was NMC811."], Mock(predict=Mock(side_effect=ValueError)))
    assert result["facts"] == [] and result["diagnostics"][0]["error"] == "ValueError"


def test_table_text_and_kg_keep_all_fields_and_recipe_identity():
    comp = {"name": "NMC811", "crystal_system": "hexagonal", "space_group": "R-3m",
            "coating": "Al2O3", "morphology": "spherical", "active_material_content": {"value": 80, "unit": "wt%"},
            "conductive_additive": "Super P", "conductive_additive_content": {"value": 10, "unit": "wt%"},
            "binder": "PVDF", "binder_content": {"value": 10, "unit": "wt%"}}
    raw = {"rows": [{"label": "A", "cell_components": {"cathode": comp},
                     "measurements": [{"property_fom": "discharge_capacity", "value": 180, "unit": "mAh/g"}]}]}
    records = normalize_records(raw, {"table_number": "1"}, "text")
    cell = records["rows"][0]
    graph = build_paper_graph({"doi": "10.1000/example", "table_extraction": [records]})
    assert list(graph.triples((None, ALIME.composition, Literal("LiNi0.8Mn0.1Co0.1O2"))))
    assert list(graph.triples((None, ALIME.spaceGroup, Literal("R-3m"))))
    for predicate in (ALIME.activeMaterialContent, ALIME.conductiveAdditiveContent, ALIME.binderContent):
        quantity = next(graph.objects(None, predicate))
        assert next(graph.objects(quantity, ALIME.value)) is not None
    changed = deepcopy(cell)
    changed["cell_components"]["cathode"]["coating"] = "TiO2"
    assert cell_hash(cell) != cell_hash(changed)
    alias = deepcopy(cell)
    alias["cell_components"]["cathode"].update(name="NCM811", composition="LiNi0.8Co0.1Mn0.1O2", as_stated="different spelling")
    assert cell_hash(cell) == cell_hash(alias)


def test_legacy_experimental_metadata_is_kept(table):
    electrode = {"name_cell": "A", "name_cathode": "NMC811", "coating": "Al2O3", "binder": "PVDF"}
    # Legacy material records also have a name_cell, so fields must be read
    # from the electrode dictionary even when a cell label is present.
    output = {"text_extraction": [{"cathode": [electrode]}]}
    annotate_electrodes(output, table=table)
    assert electrode["cell_components"]["cathode"]["binder"] == "PVDF"


def test_backfill_dry_run_and_write(tmp_path, monkeypatch):
    from backfill_extracted_data import backfill_paper
    source = tmp_path / "source.xml"
    quote = "The NaFeO2 (NFO) cathode is hexagonal."
    source.write_text(f"<article><p>{quote}</p></article>")
    import backfill_extracted_data as backfill
    monkeypatch.setattr(backfill, "find_content_file", lambda *_: source)
    path = tmp_path / "extracted_data.json"
    data = {"doi": "10.1000/test", "publication_date": "2025", "cell_design": {},
            "text_measurements": {"rows": [block("NFO")]}}
    path.write_text(json.dumps(data))
    before = path.read_bytes()
    raw = {"kind": "electrode", "role": "cathode", "target": "NFO", "field": "composition",
           "value": "NaFeO2", "quote": quote, "passage_id": "main:0:0"}
    llm = Mock(predict=Mock(return_value=json.dumps({"facts": [raw]})))
    report = backfill_paper(path, None, True, False, electrode_llm=llm)
    assert report["electrode compositions"] == 1
    assert path.read_bytes() == before and not (tmp_path / backfill.BACKUP_NAME).exists()
    backfill_paper(path, None, True, True, electrode_llm=llm)
    updated = json.loads(path.read_text())
    assert updated["text_measurements"]["rows"][0]["cell_components"]["cathode"]["composition"] == "NaFeO2"
    assert (tmp_path / backfill.BACKUP_NAME).read_bytes() == before
    assert (tmp_path / "knowledge_graph.ttl").is_file()


def test_phase_and_recipe_units_stay_separate(table):
    from libs.figure.electrodes import content
    comp = normalize_electrode({"name": "P2-NaFeO2", "composition": "P2-NaFeO2"}, "cathode", table)
    assert comp["phase"] == "P2" and comp["composition"] == "NaFeO2"
    assert comp["crystal_system"] is None and comp["space_group"] is None
    assert content({"value": 5, "unit": "mg/cm2"}) is None
    assert content({"value": 101, "unit": "wt%"}) is None
    assert normalize_electrode({"name": "LFP", "space_group": 62}, "cathode", table)["space_group"] == "62"


def test_portable_alias_requires_the_quoted_formula(table):
    candidate = fact("composition", "NaFeO2", target="NFO", portable=True)
    candidate["evidence"]["quote"] = "NaMnO2 (NFO) cathode."
    before = table.read_bytes()
    assert remember_aliases([candidate], table=table) == []
    assert table.read_bytes() == before


def test_reported_mass_ratio_becomes_recipe_percentages(table):
    from libs.figure.electrodes import recipe_values
    assert recipe_values("0.7:0.2:0.1") == [70, 20, 10]
    quote = "NMC811 active material, Super P conductive additive and PVDF binder were mixed at a mass ratio of 8:1:1."
    raw = {"kind": "electrode", "role": "cathode", "target": "NMC811", "field": "recipe",
           "value": "8:1:1", "unit": None, "recipe_components": ["NMC811", "Super P", "PVDF"],
           "quote": quote, "passage_id": "p1"}
    passages = [{"id": "p1", "text": quote, "asset_id": "main", "sha256": "", "location": "p1"}]
    recipes = grounded_facts([raw], passages)
    assert len(recipes) == 1
    output = {"text_measurements": {"rows": [block()]}, "electrode_context": {"facts": [
        *recipes, fact("binder", "PVDF"), fact("conductive_additive", "Super P")]}}
    annotate_electrodes(output, table=table)
    comp = output["text_measurements"]["rows"][0]["cell_components"]["cathode"]
    assert [comp[f]["value"] for f in ("active_material_content", "conductive_additive_content", "binder_content")] == [80, 10, 10]
    assert comp["binder_content"]["source"] == "reported_mass_ratio"
    assert grounded_facts([{**raw, "recipe_components": ["NMC811", "PVDF", "Super P"]}], passages) == []
    saved = deepcopy(output)
    annotate_electrodes(output, table=table)
    assert output == saved


@pytest.fixture
def mno2_table(crystal_table):
    with crystal_table.open("a", encoding="utf-8") as stream:
        stream.write("a-MnO2,Manganese dioxide (alpha),cathode,MnO2,tetragonal,I4/m,87,Hollandite-type 2x2 tunnels,\n"
                     "b-MnO2,Manganese dioxide (beta),cathode,MnO2,tetragonal,P42/mnm,136,Rutile/pyrolusite 1x1 tunnels,\n")
    return crystal_table


@pytest.mark.parametrize("comp", [
    {"name": "MnO2", "as_stated": "δ-MnO2", "phase": "δ"},   # 10.1039/d0sc06734b
    {"name": "MnO2", "as_stated": "δ-MnO2"},
    {"name": "δ-MnO₂"}, {"name": "delta-MnO2", "composition": "MnO2"},
    {"name": "MnO2", "phase": "ε"}, {"name": "MnO2", "as_stated": "γ-MnO2 cathode"},
    {"name": "MnO2", "phase": "birnessite-type δ-MnO2"}, {"name": "MnO2", "phase": "Ⅱ′"},
])
def test_unlisted_polymorph_never_takes_another_polymorphs_structure(mno2_table, comp):
    comp = normalize_electrode(dict(comp), "cathode", mno2_table)
    assert comp["composition"] == "MnO2"
    assert comp["crystal_system"] is None and comp["space_group"] is None
    assert "electrode_lookup" not in comp


@pytest.mark.parametrize("comp, group", [
    ({"name": "MnO2", "as_stated": "α-MnO2"}, "I4/m"),
    ({"name": "MnO2", "as_stated": "β-MnO₂"}, "P42/mnm"),
    ({"name": "MnO2", "phase": "α"}, "I4/m"),
    ({"name": "MnO2", "phase": "beta"}, "P42/mnm"),
    ({"name": "a-MnO2"}, "I4/m"),
])
def test_stated_polymorph_selects_its_own_row(mno2_table, comp, group):
    comp = normalize_electrode(dict(comp), "cathode", mno2_table)
    assert comp["crystal_system"] == "tetragonal" and comp["space_group"] == group


def test_shipped_table_does_not_assume_a_polymorph_of_mno2():
    comp = normalize_electrode({"name": "MnO2"}, "cathode")
    assert comp["composition"] == "MnO2"
    assert comp["crystal_system"] is None and comp["space_group"] is None
    assert lookup_composition("d-MnO2", "cathode") == "MnO2"


def test_polymorph_prefix_is_not_an_oxygen_deficiency():
    assert formula("δ-MnO₂") == formula("α-MnO2") == "MnO2"
    assert formula("La0.6Sr0.4CoO3-δ") == "La0.6Sr0.4CoO3-δ"
