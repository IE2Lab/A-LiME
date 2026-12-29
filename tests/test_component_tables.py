"""Curated separator / binder / current-collector / carbon names and their review list."""

import csv
import json
import os
import re
import shutil

import pytest

import corpus_stats as cs
import update_component_names as script
from libs.components import names, review
from libs.components.names import ROLES, build_index, read_table, resolve
from libs.figure.component_names import normalize_component
from libs.supplementary.manifest import checksum


@pytest.mark.parametrize("role", ROLES)
def test_tables_are_consistent(role):
    assert build_index(read_table(role))[1] == []


@pytest.mark.parametrize("role,text,name,product", [
    ("separator", "Whatman GF/A", "glass-fiber", "Whatman GF/A"),       # "A" is not an article
    ("separator", "GF/D 1823", "glass-fiber", "Whatman GF/D"),
    ("separator", "glass microfiber filter (Whatman)", "glass-fiber", None),
    ("separator", "glass fiber (Whatman GF/D, 675 μm)", "glass-fiber", "Whatman GF/D"),
    ("separator", "Celgard", "Celgard", None),
    ("separator", "microporous polypropylene membrane (Celgard 2400)", "Celgard", "Celgard 2400"),
    ("binder", "PVDF-HFP", "PVDF-HFP", None),
    ("binder", "poly(vinylidene fluoride)", "PVDF", None),
    ("binder", "polyvinylidene fluoride (PVDF, Mw = 180,000, Sigma-Aldrich)", "PVDF", None),
    ("binder", "polyvinylidene difluoride (PVDF, 5130, Solef)", "PVDF", "Solef 5130"),
    ("binder", "CMC and SBR", "CMC/SBR", None),
    ("current_collector", "carbon-coated aluminum foil", "Al", "carbon-coated Al"),
    ("current_collector", "316L stainless steel", "stainless-steel", "SS316L"),
    ("current_collector", "Cu/Al", "Al/Cu", None),
    ("conductive_additive", "carbon black (Super C65, Timcal)", "Super-C65", None),
    ("conductive_additive", "Super P conductive carbon", "Super-P", None),
])
def test_spellings_meet_in_one_name(role, text, name, product):
    match = resolve(role, text)
    assert (match.name, match.product, match.new_grades) == (name, product, ())


@pytest.mark.parametrize("role,text,base", [
    ("separator", "Al2O3-coated PP", "PP"), ("separator", "glass fiber (Al2O3 coated)", "glass-fiber"),
    ("separator", "PE/LATP", "PE"), ("separator", "Celgard 2400/glass fiber", "Celgard"),
    ("separator", "PNT-SPE", "SPE"), ("separator", "HONLC", None),
    ("current_collector", "m-Cu", "Cu"), ("binder", "bitumen/starch", None),
])
def test_other_materials_are_not_folded_into_known_ones(role, text, base):
    match = resolve(role, text)
    assert (match.status, match.name, match.base) == ("unknown", None, base)


def test_a_new_grade_keeps_its_family():
    match = resolve("separator", "Celgard 2730")
    assert (match.name, match.product, match.new_grades) == ("Celgard", "Celgard 2730", (("Celgard", "Celgard 2730"),))


def test_form_helps_only_as_part_of_a_name():
    assert resolve("current_collector", "carbon", "paper").name == "carbon-paper"
    assert resolve("current_collector", "Cu", "foil").name == "Cu"


@pytest.mark.parametrize("role", names.ROLES)
def test_properties_are_numbers_or_ranges_with_a_reference(role):
    with (names.TABLES / names.TABLE_FILES[role]).open(newline="", encoding="utf-8") as stream:
        assert tuple(next(csv.reader(stream))) == names.columns(role)
    number = r"-?\d+(?:\.\d+)?(?:e\+\d+)?"
    text_fields = {"material", "structure", "coating", "cas", "solvent", "crystal_structure"}
    for row in names.read_table(role):
        where = row["product"] or row["name"]
        cited = [f.strip() for part in row["references"].split(" | ") if part
                 for f in part.split(": http")[0].split(",")]
        filled = {f for f in names.PROPERTIES[role] if row[f]}
        assert sorted(cited) == sorted(filled - names.UNREFERENCED), where
        for field in filled - names.UNREFERENCED - text_fields:
            assert re.fullmatch(f"{number}(?: to {number})?", row[field]), (where, field, row[field])
            low, *high = map(float, row[field].split(" to "))
            assert not high or low < high[0], (where, field)


def test_a_grade_that_was_not_stated_has_no_grade_properties():
    rows = {(r["name"], r["product"]): r for r in names.read_table("separator")}
    for family in ("Celgard", "glass-fiber"):
        assert not any(rows[family, ""][f] for f in names.PROPERTIES["separator"])


def test_repeat_units_are_valid_smiles():
    Chem = pytest.importorskip("rdkit.Chem")
    for row in names.read_table("binder"):
        if row["repeat_unit_smiles"]:
            molecule = Chem.MolFromSmiles(row["repeat_unit_smiles"])
            assert molecule and sum(a.GetAtomicNum() == 0 for a in molecule.GetAtoms()) == 2, row["name"]
            assert (row["fluorinated"] == "yes") == ("F" in row["repeat_unit_smiles"])


def test_normalize_component_uses_the_tables_and_can_be_repeated():
    component = normalize_component("Whatman GF/A membrane", role="separator")
    assert component == {"name": "glass-fiber", "form": "membrane", "as_stated": "Whatman GF/A membrane",
                         "product": "Whatman GF/A"}
    assert normalize_component(component, role="separator") == component
    assert normalize_component("LPSC", role="separator")["category"] == "solid-electrolyte"
    assert "product" not in normalize_component("Celgard 2400")     # no role, no table


def test_chart_labels():
    label = cs._material_labels
    assert label("separator", {"name": "Whatman GF", "as_stated": "Whatman GF/A"}) == ["glass-fiber"]
    assert label("separator", "PNT-SPE") == label("separator", "LPSC") == ["solid electrolyte"]
    assert label("binder", "CMC2200 + SBR 307") == ["CMC", "SBR"]
    assert label("binder", "polymer binder") == label("separator", "porous separator") == []
    assert label("separator", "HONLC") == ["HONLC"]


# ── Review list ────────────────────────────────────────────────────────────

def _paper(doi="10.1/a", separator="HONLC film", binder="PVDF 9999"):
    return {"doi": doi, "title": "T", "table_extraction": [{"source": {"label": "Table 1"}, "rows": [
        {"cell_components": {"separator": {"name": separator, "form": None, "as_stated": separator},
                             "cathode": {"name": "LFP", "binder": binder}}}]}]}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """The real tables, copied, and an empty review list."""
    tables = tmp_path / "tables"
    tables.mkdir()
    for name in names.TABLE_FILES.values():
        shutil.copy(names.TABLES / name, tables)
    monkeypatch.setattr(names, "TABLES", tables)
    monkeypatch.setattr(review, "TABLES", tables)
    monkeypatch.setenv("A_LIME_COMPONENT_REVIEW", str(tmp_path / "review.csv"))
    names.clear_cache()
    yield tmp_path
    names.clear_cache()


def test_extraction_lists_unknown_names_with_their_sentence(workspace, monkeypatch):
    monkeypatch.setenv("A_LIME_UPDATE_COMPONENT_REVIEW", "1")
    before = {p.name: p.read_bytes() for p in names.TABLES.iterdir()}
    added = review.register_extracted(_paper(), ["We cast it. A HONLC film was used as the separator. Done."])
    assert added == ["separator: HONLC film", "binder: PVDF 9999"]
    rows = review.read_list()
    row = rows["separator", "honlcfilm"]
    assert row["dois"] == ["10.1/a"] and row["where"] == ["Table 1"]
    assert row["quote"] == "A HONLC film was used as the separator."
    assert (rows["binder", "pvdf9999"]["table_name"], rows["binder", "pvdf9999"]["table_product"]) == ("PVDF", "PVDF 9999")
    assert before == {p.name: p.read_bytes() for p in names.TABLES.iterdir()}

    review.register_extracted(_paper("10.1/b", binder="PVDF"))
    assert review.read_list()["separator", "honlcfilm"]["dois"] == ["10.1/a", "10.1/b"]
    review.register_extracted(_paper("10.1/a", separator="PP", binder="PVDF"))    # extracted again
    rows = review.read_list()
    assert list(rows) == [("separator", "honlcfilm")] and rows["separator", "honlcfilm"]["dois"] == ["10.1/b"]


def test_decisions_edit_the_tables(workspace):
    review.update_list({"10.1/a": review.collect(_paper(), "10.1/a")})
    rows = review.read_list()
    rows["separator", "honlcfilm"].update(decision="paper_only")
    rows["binder", "pvdf9999"].update(decision="add")
    assert review.apply_decisions(rows)[0] and resolve("binder", "PVDF 9999").new_grades      # preview
    actions, problems = review.apply_decisions(rows, write=True)
    assert len(actions) == 1 and problems == []
    assert resolve("binder", "PVDF 9999").status == "known"
    solef = next(r for r in names.read_table("binder") if r["product"] == "Solef 5130")
    assert solef["density_g_cm3"] and solef["references"]            # properties survive the edit
    assert review.apply_decisions(rows, write=True) == ([], [])      # applied once
    kept = review.merge(rows, {"10.1/a": review.collect(_paper(), "10.1/a")})
    assert kept["separator", "honlcfilm"]["decision"] == "paper_only"


@pytest.mark.parametrize("change", [
    {"decision": "alias", "table_name": "nonsense"}, {"decision": "alias", "table_name": ""},
    {"decision": "maybe", "table_name": "PP"}, {"decision": "add", "table_name": "PP"},
])
def test_a_bad_decision_changes_no_table(workspace, change):
    review.update_list({"10.1/a": review.collect(_paper(), "10.1/a")})
    rows = review.read_list()
    rows["binder", "pvdf9999"].update(decision="add")
    rows["separator", "honlcfilm"].update(change)
    before = {p.name: p.read_bytes() for p in names.TABLES.iterdir()}
    assert review.apply_decisions(rows, write=True)[1]
    assert before == {p.name: p.read_bytes() for p in names.TABLES.iterdir()}


# ── The script ─────────────────────────────────────────────────────────────

@pytest.fixture
def corpus(workspace, monkeypatch):
    import libs.monitor.extractions as extractions
    monkeypatch.setattr(script, "PROJECT_ROOT", workspace)
    monkeypatch.setattr(cs, "PROJECT_ROOT", workspace)
    monkeypatch.setattr(extractions, "sync_paper", lambda doi, files, store=None: synced.append(doi))
    synced = []
    paper = workspace / "demo_LMB_image" / "10.1_a" / "extracted_data.json"
    paper.parent.mkdir(parents=True)
    paper.write_text(json.dumps(_paper(separator="GF/D 1823"), indent=4))
    directory = workspace / "data" / "supplementary" / "10.1_a--0"
    for run in ("now", "old"):
        output = directory / "extraction" / run / "extracted_data.json"
        output.parent.mkdir(parents=True)
        output.write_text(json.dumps(_paper(separator="Celgard 2500")))
    current = directory / "extraction" / "now" / "extracted_data.json"
    (directory / "manifest.json").write_text(json.dumps({"doi": "10.1/a", "assets": [
        {"id": "s", "extraction": {"output_path": "extraction/now/extracted_data.json",
                                   "output_sha256": checksum(current)}}]}))
    _age(workspace)
    return workspace, paper, directory, synced


def _age(root):
    """Files written in the last minutes are left alone, as an extraction may be running."""
    for path in root.rglob("extracted_data.json"):
        os.utime(path, (1e9, 1e9))


def _files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file() and "report" not in p.parts}


def test_dry_run_only_reports(corpus):
    root, *_ = corpus
    before = _files(root)
    assert script.main(["--report", str(root / "report"), "--jobs", "1"]) == 0
    assert _files(root) == before
    changes = list(csv.DictReader((root / "report" / "changes.csv").open()))
    assert {(c["as_stated"], c["new_name"], c["product"]) for c in changes} == {
        ("GF/D 1823", "glass-fiber", "Whatman GF/D"), ("Celgard 2500", "Celgard", "Celgard 2500")}
    listed = list(csv.DictReader((root / "report" / "review.csv").open()))
    assert [r["name"] for r in listed] == ["PVDF 9999"] and listed[0]["where"] == "Table 1; SI Table 1"


def test_write_updates_papers_and_si_and_keeps_the_originals(corpus, capsys):
    root, paper, directory, synced = corpus
    original = paper.read_bytes()
    arguments = ["--write", "--report", str(root / "report"), "--jobs", "1"]
    assert script.main(arguments) == 0
    components = json.loads(paper.read_text())["table_extraction"][0]["rows"][0]["cell_components"]
    assert components["separator"] == {"name": "glass-fiber", "form": None, "as_stated": "GF/D 1823",
                                       "product": "Whatman GF/D"}
    assert components["cathode"]["binder"] == "PVDF 9999"       # reported text stays
    assert paper.with_name("extracted_data.pre-components.json").read_bytes() == original
    for run in ("now", "old"):
        assert "Celgard 2500" == json.loads((directory / "extraction" / run / "extracted_data.json").read_text())[
            "table_extraction"][0]["rows"][0]["cell_components"]["separator"]["product"]
    # The manifest still vouches for the file, so no model extracts it again.
    extraction = json.loads((directory / "manifest.json").read_text())["assets"][0]["extraction"]
    assert extraction["output_sha256"] == checksum(directory / "extraction" / "now" / "extracted_data.json")
    assert synced == ["10.1/a"] and ("binder", "pvdf9999") in review.read_list()

    # Not newer extractions: which one the database and charts use stays the same.
    assert {p.stat().st_mtime for p in root.rglob("extracted_data.json")} == {1e9}

    after = _files(root)
    capsys.readouterr()
    assert script.main(arguments) == 0
    printed = capsys.readouterr().out
    assert "0 file(s) to change" in printed and "SKIPPED" not in printed
    changed = {p for p, content in _files(root).items() if after.get(p) != content}
    assert changed == set()
