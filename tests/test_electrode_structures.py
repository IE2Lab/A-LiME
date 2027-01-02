"""Offline structure parsing, provenance and paper/lookup separation."""

import json
from pathlib import Path
import zipfile

import pytest

from libs.figure.electrodes import normalize_electrode
from libs.structures.__main__ import main
from libs.structures.parse import parse
from libs.structures.registry import Registry
from libs.supplementary import collect
from libs.supplementary.extraction import extract_documents

DOI = "10.1234/example"
CIF = b"""data_mix
_cell_length_a 3.5
_cell_length_b 3.5
_cell_length_c 3.5
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_space_group_IT_number 229
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
_atom_site_occupancy
Li1 0 0 0 0.8(1)
Na1 0 0 0 0.2
"""
POSCAR = b"""Li
1.0
3.5 0 0
0 3.5 0
0 0 3.5
Li
2
Cartesian
0 0 0
1.75 1.75 1.75
"""


def models(root):
    return json.loads((root / "registry.json").read_text())["structures"]


def extract(summary):
    return extract_documents(DOI, summary, prepare_pdf=None, extract_pdf=None, options={})


def test_symmetry_expansion_mixed_occupancies_and_multiple_blocks(tmp_path):
    registry = Registry(tmp_path)
    data = b"data_info\n_title 'metadata'\n" + CIF + CIF.replace(b"data_mix", b"data_two")
    results = registry.ingest(data, "cif", {"doi": DOI})
    assert [r["block"] for r in results] == ["mix", "two"]
    assert len(models(tmp_path)) == 2
    assert len(list((tmp_path / "raw").iterdir())) == 1
    for row in models(tmp_path).values():
        assert (tmp_path / row["original"]).read_bytes() == data
        model = json.loads((tmp_path / row["model"]).read_text())
        assert model["computed_symmetry"]["number"] == model["reported_symmetry"]["number"] == 229
        assert model["cell_composition"] == {"Li": 1.6, "Na": 0.4}
        assert model["sites"][1]["fractional"] == [0.5] * 3
        assert all(s["occupancies"] == {"Li": 0.8, "Na": 0.2} for s in model["sites"])


@pytest.mark.parametrize("bad", [
    CIF.replace(b"0.2", b"0.4"), CIF.replace(b"0.2", b"?"),
    CIF.replace(b"Li1 0", b"Li1 ?"), CIF.replace(b"_cell_length_a", b"_missing"),
    CIF.replace(b"229", b"166"),  # missing axis setting
])
def test_invalid_block_does_not_hide_valid_sibling(tmp_path, bad):
    result = Registry(tmp_path).ingest(bad + CIF.replace(b"data_mix", b"data_valid"), "cif", {"doi": DOI})
    assert "error" in result[0] and result[1]["block"] == "valid"
    assert len(models(tmp_path)) == 1


def test_candidate_only_and_distinct_sources(tmp_path):
    registry = Registry(tmp_path)
    for doi in (DOI, DOI, "10.1234/another"):
        registry.ingest(POSCAR, "poscar", {"doi": doi})
    row, = models(tmp_path).values()
    assert row["computed_symmetry"]["number"] == 229 and row["reported_symmetry"] is None
    assert row["site_count"] == 2
    assert {"Li"} <= {r["abbr"] for r in row["candidates"]}
    assert row["reviewed_links"] == []
    assert len(row["sources"]) == 2
    assert json.loads((tmp_path / row["model"]).read_text())["sites"][1]["fractional"] == [0.5] * 3


@pytest.mark.parametrize("bad", [POSCAR.replace(b"Li\n2", b"2"), POSCAR.replace(b"\n2\n", b"\n999999999\n"),
                                 POSCAR.replace(b"1.75 1.75 1.75", b"1.75")])
def test_vasp_requires_explicit_species_and_bounded_positions(bad):
    with pytest.raises(ValueError):
        list(parse(bad, "vasp"))


def test_si_and_standalone_backfill_agree(tmp_path):
    root = tmp_path / "supplementary"
    cif = tmp_path / "model.CIF"
    cif.write_bytes(CIF)
    archive = tmp_path / "si.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("sample/CONTCAR", POSCAR)
        z.writestr("copy.cif", CIF)
        z.writestr("ignored.txt", "not a structure")
    summary = collect(DOI, root=root, local_files=[cif, archive])
    report, documents = extract(summary)
    assert report["status"] == "complete" and not documents
    a, b = report["assets"]
    assert a["status"] == b["status"] == "structures_indexed"
    assert a["structure_ids"][0] in b["structure_ids"]
    out = tmp_path / "structures"
    before = models(out)
    assert len(before) == 2
    assert before[a["structure_ids"][0]]["sources"][1]["member"] == "copy.cif"
    assert main(["--scan", str(root), "--root", str(out)]) == 0
    assert models(out) == before
    manifest = Path(summary["manifest_path"])
    (manifest.parent / json.loads(manifest.read_text())["assets"][0]["path"]).write_bytes(b"changed")
    assert extract(summary)[0]["assets"][0]["status"] == "failed"
    assert models(out) == before


def test_partial_archive_isolated(tmp_path):
    archive = tmp_path / "si.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("invalid.cif", b"bad")
        z.writestr("POSCAR", POSCAR)
    summary = collect(DOI, root=tmp_path / "si", local_files=[archive])
    report, _ = extract(summary)
    assert report["status"] == "partial"
    result, = report["assets"]
    assert len(result["structure_ids"]) == 1
    assert result["diagnostics"][0]["member"] == "invalid.cif"


def test_explicit_policy_excludes_archived_formats(tmp_path):
    archive = tmp_path / "si.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("inside.cif", CIF)
        z.writestr("POSCAR", POSCAR)
    summary = collect(DOI, root=tmp_path / "si", local_files=[archive], policy={"formats": ["zip", "cif"]})
    report, _ = extract(summary)
    assert len(report["assets"][0]["structure_ids"]) == 1
    row, = models(tmp_path / "structures").values()
    assert row["block"] == "mix"


def test_reviewed_aliases_conflicts_and_no_carbon_guess():
    def references(comp, role="cathode"):
        return normalize_electrode(comp, role).get("electrode_lookup", {}).get("structure_references", [])
    original = {"name": "NMC811"}
    refs = references(original)
    assert refs == references({"name": "NCM811"})
    assert refs[0]["material_id"] == "nmc811-o3"
    original["phase"] = "P2"
    assert not references(original)
    assert not references({"name": "LNMO"})
    assert references({"name": "Gr"}, "anode")[0]["material_id"] == "graphite-2h"
    for comp in ({"name": "HC"}, {"name": "C"}, {"name": "Gr", "composition": "Li"}):
        assert not references(comp, "anode")


def test_database_only_import_and_no_anonymous_files(tmp_path):
    path = tmp_path / "sample.vasp"
    path.write_bytes(POSCAR)
    args = [str(path), "--root", str(tmp_path)]
    with pytest.raises(SystemExit):
        main(args)
    assert main([*args, "--accession", "example:42", "--kind", "computational_reference"]) == 0
    row, = models(tmp_path).values()
    assert row["sources"] == [{"kind": "computational_reference", "accession": "example:42",
                               "filename": "sample.vasp"}]
    model = json.loads((tmp_path / row["model"]).read_text())
    assert model["cell_lengths_angstrom"] == [3.5] * 3
    assert model["cell_angles_degrees"] == [90.0] * 3


def test_symmetry_disagreement_retained_without_candidates(tmp_path):
    # The two fully occupied Li positions have higher symmetry than the CIF declares.
    data = CIF.replace(b"229", b"1").replace(b"0.8(1)", b"1").replace(
        b"Na1 0 0 0 0.2", b"Li2 0.5 0.5 0.5 1")
    Registry(tmp_path).ingest(data, "cif", {"doi": DOI})
    row, = models(tmp_path).values()
    assert row["symmetry_disagreement"] and not row["candidates"]
    assert row["reported_symmetry"]["number"] == 1
    assert row["computed_symmetry"]["number"] == 229
