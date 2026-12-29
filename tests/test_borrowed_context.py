"""Paper-level facts stay with the results they describe (10.1039/d5cp02052b)."""
import json
import os
from copy import deepcopy

import pytest

from libs.figure.cell_design import scan_cell_design
from libs.figure.vlm_digitizer import finalize_block
from libs.formulations import apply_formulations
from libs.records import paper_meta
from libs.records.corrections import Busy, correct_paper, correct_supplementary
from libs.records.finalize import is_bulk_row
from libs.supplementary.manifest import checksum, locked

RAMAN = ("The Li–S battery was assembled in an electrochemical cell ECC-\nOpto-Std (EL-cells GmbH) "
         "in a sandwich configuration similar\nto a coin cell assembly.")
CYCLING = "The coin cells (CR2032) were assembled inside the Ar-filled glovebox."
LOADING = "The sulfur loading was approximately 1.36 mg cm−2."


# ── Cell format ────────────────────────────────────────────────────────────

def test_a_cell_only_compared_to_a_coin_cell_states_no_format():
    assert "cell_format" not in scan_cell_design([RAMAN])["fields"]


def test_the_cycling_cell_is_the_evidence_not_the_raman_cell():
    found = scan_cell_design([RAMAN, CYCLING])["fields"]["cell_format"]
    assert found["value"] == "coin" and found["evidence"] == CYCLING


@pytest.mark.parametrize("text", [
    "Pouch cells were assembled with electrodes similar to the coin cells.",
    "Coin cells were assembled in a procedure similar to that of the pouch cells.",
])
def test_only_the_compared_housing_is_ignored(text):
    assert scan_cell_design([text])["fields"]["cell_format"]["value"] == text.split()[0].lower()


# ── Bulk properties ────────────────────────────────────────────────────────

def _series(**components):
    return {"cell_components": {"cathode": None, "anode": None, **components},
            "conditions": {}, "cell_design": {}}


SCAN = scan_cell_design([CYCLING, LOADING])


@pytest.mark.parametrize("prop", ["viscosity", ["ionic_conductivity"], ["density", "viscosity"]])
def test_a_bulk_property_takes_no_battery_build(prop):
    series = _series()
    finalize_block(series, prop, "temperature", SCAN)
    assert not any(series["cell_design"].values())


def test_values_filled_by_an_earlier_version_are_removed_and_stated_ones_kept():
    series = _series()
    series["cell_design"] = {"cathode_loading": {"value": 1.36, "unit": "mg/cm2", "source": "paper_text"},
                             "cell_format": {"value": "coin", "as_stated": "CR2032"}}
    finalize_block(series, "viscosity", "temperature", SCAN)
    assert series["cell_design"]["cathode_loading"] is None
    assert series["cell_design"]["cell_format"] == {"value": "coin", "as_stated": "CR2032"}


@pytest.mark.parametrize("prop, components", [
    ("discharge_capacity", {}),
    ("diffusion_coefficient", {"cathode": {"name": "NCM811"}}),
    (["ionic_conductivity", "discharge_capacity"], {}),
])
def test_battery_results_still_take_the_paper_build(prop, components):
    series = _series(**components)
    finalize_block(series, prop, None, SCAN)
    assert series["cell_design"]["cell_format"]["source"] == "paper_text"
    assert series["cell_design"]["cathode_loading"]["value"] == 1.36


# ── Solubility of an electrolyte's own salt ────────────────────────────────

SOLVENTS = [{"name": "DOL", "amount": 1.0, "unit": "v:v", "SMILES": "C1COCO1"},
            {"name": "DME", "amount": 1.0, "unit": "v:v", "SMILES": "COCCOC"}]
SALT = {"name": "LiTFSI", "SMILES": "[Li+].O=S(=O)([N-]S(=O)(=O)C(F)(F)F)C(F)(F)F"}


def _output(prop, **measurement):
    recipe = {"salts": [{**SALT, "concentration": 2.0, "unit": "M"}], "solvents": SOLVENTS,
              "additives": [], "fillers": []}
    row = {"label": "LiTFSI", "is_this_work": True,
           "electrolyte": {**deepcopy(recipe), "salts": [{**SALT, "concentration": None, "unit": None}]},
           "measurements": [{"property_fom": prop, "value": 3.0, "unit": "M", **measurement}]}
    context = {"doi": "10.1/x", "definitions": [
        {"label": None, "aliases": [], "electrolyte": recipe, "evidence": {"quote": "2.0 M LiTFSI"}}]}
    output = {"doi": "10.1/x", "text_measurements": {"rows": [row]}}
    apply_formulations(output, context, validate_roles=False)
    return output["text_measurements"]["rows"][0]


def test_a_salts_own_solubility_does_not_borrow_another_solutions_molarity():
    row = _output("solubility", solute="LiTFSI")
    assert row["electrolyte"]["salts"][0]["concentration"] is None
    assert "electrolyte_resolution" not in row


@pytest.mark.parametrize("prop, extra", [("coulombic_efficiency", {}), ("solubility", {"solute": "Li2S8"})])
def test_other_records_still_take_the_paper_recipe(prop, extra):
    assert _output(prop, **extra)["electrolyte"]["salts"][0]["concentration"] == 2.0


# ── Title ──────────────────────────────────────────────────────────────────

class _Response:
    def __init__(self, body, ok=True):
        self.body, self.ok = body, ok

    def json(self):
        return self.body


def test_title_comes_from_crossref_without_markup(monkeypatch):
    monkeypatch.setenv("A_LIME_FETCH_METADATA", "1")
    monkeypatch.setattr("requests.get", lambda url, **_: _Response(
        {"message": {"title": ["Hückel  anions &amp; Li<sub>2</sub>S\n batteries"]}}))
    assert paper_meta.fetch_title("https://doi.org/10.1/x") == "Hückel anions & Li2S batteries"


def test_escaped_markup_is_removed_too(monkeypatch):
    monkeypatch.setenv("A_LIME_FETCH_METADATA", "1")
    monkeypatch.setattr("requests.get", lambda url, **_: _Response(
        {"message": {"title": ["LiNi&lt;sub&gt;0.5&lt;/sub&gt;O at >4 V &amp; T < 5 °C"]}}))
    assert paper_meta.fetch_title("10.1/x") == "LiNi0.5O at >4 V & T < 5 °C"


def test_a_free_text_subject_is_left_alone():
    assert not is_bulk_row({"subject": "Modeled pouch cell", "measurements": [{"property_fom": "density"}]})


def test_title_falls_back_to_openalex_and_then_to_nothing(monkeypatch):
    monkeypatch.setenv("A_LIME_FETCH_METADATA", "1")
    monkeypatch.setattr("requests.get", lambda url, **_: _Response({"title": "T"}, ok="openalex" in url))
    assert paper_meta.fetch_title("10.1/x") == "T"
    monkeypatch.setattr("requests.get", lambda url, **_: _Response({}, ok=False))
    assert paper_meta.fetch_title("10.1/x") is None


def test_title_lookup_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("A_LIME_FETCH_METADATA", "0")
    monkeypatch.setattr("requests.get", lambda *_, **__: pytest.fail("network used"))
    assert paper_meta.fetch_title("10.1/x") is None


def test_diffusion_measured_in_a_cycling_cell_keeps_its_build():
    for axis, kept in (("voltage", True), ("concentration", False)):
        series = _series()
        finalize_block(series, "diffusion_coefficient", axis, SCAN)
        assert bool(series["cell_design"]["cathode_loading"]) is kept


# ── Correcting stored papers ───────────────────────────────────────────────

BORROWED = {"cell_format": {"value": "coin", "as_stated": "coin", "source": "paper_text"},
            "n_p_ratio": {"value": 2.0, "unit": None}}


def _stored(tmp_path, title="N/A"):
    def figure():
        return {"schema_version": 8, "series": [
            {**_series(), "property_fom": ["viscosity"], "x_quantity": "temperature",
             "cell_design": deepcopy(BORROWED), "data_points": [{"x": 1, "y": 2}]},
            {**_series(), "property_fom": ["discharge_capacity"], "x_quantity": "cycle_number",
             "cell_design": deepcopy(BORROWED), "data_points": []}]}
    rows = [{"subject": {"type": kind}, "cell_design": deepcopy(BORROWED),
             "measurements": [{"property_fom": "ionic_conductivity", "value": 1}]} for kind in (None, "cell")]
    si = {"doi": "10.1/x", "graph_digitization": {"FigureS1": figure()}}
    main = {"doi": "10.1/x", "title": title, "graph_digitization": {"Figure1": figure()},
            "text_measurements": {"rows": rows}, "supplementary_extraction": [deepcopy(si)]}
    path = tmp_path / "local_LMB_image" / "10.1_x" / "extracted_data.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(main, indent=4))
    os.utime(path, (1, 1))
    directory = tmp_path / "10.1_x--abc"
    output = directory / "extraction" / "slot" / "extracted_data.json"
    output.parent.mkdir(parents=True)
    output.write_text(json.dumps(si, indent=2))
    (directory / "manifest.json").write_text(json.dumps({"doi": "10.1/x", "assets": [
        {"extraction": {"output_path": "extraction/slot/extracted_data.json", "output_sha256": checksum(output)}}]}))
    return path, main, directory, output


def test_correction_changes_only_the_title_and_borrowed_details(tmp_path):
    path, before, directory, _ = _stored(tmp_path)
    assert correct_paper(path, "A title", [directory])["changed"]
    assert json.loads(path.read_text()) == before                      # dry run
    report = correct_paper(path, "A title", [directory], write=True)
    assert report["dropped"] == {"cell_format": 3} and report["triples"]
    expected = deepcopy(before)
    expected["title"] = "A title"
    for block in (expected["graph_digitization"]["Figure1"]["series"][0], expected["text_measurements"]["rows"][0],
                  expected["supplementary_extraction"][0]["graph_digitization"]["FigureS1"]["series"][0]):
        block["cell_design"]["cell_format"] = None
    assert json.loads(path.read_text()) == expected
    assert json.loads(path.with_name("extracted_data.pre-corrections.json").read_text()) == before
    assert path.stat().st_mtime == 1        # still the same extraction, not a newer one
    assert not correct_paper(path, "Another", [directory], write=True)["changed"]


def test_corrected_si_stays_cached_so_no_model_runs_again(tmp_path):
    *_, directory, output = _stored(tmp_path)
    assert len(correct_supplementary(directory / "manifest.json", write=True)) == 1
    extraction = json.loads((directory / "manifest.json").read_text())["assets"][0]["extraction"]
    assert extraction["output_sha256"] == checksum(output)
    assert output.with_name("extracted_data.pre-corrections.json").is_file()
    assert (directory / "manifest.pre-corrections.json").is_file()
    assert correct_supplementary(directory / "manifest.json", write=True) == []


def test_an_si_file_edited_since_is_corrected_without_vouching_for_it(tmp_path):
    *_, directory, output = _stored(tmp_path)
    output.write_text(output.read_text() + "\n")
    manifest = (directory / "manifest.json").read_text()
    assert len(correct_supplementary(directory / "manifest.json", write=True)) == 1
    assert (directory / "manifest.json").read_text() == manifest
    assert correct_supplementary(directory / "manifest.json") == []


def test_a_paper_being_extracted_is_skipped(tmp_path):
    path, before, directory, _ = _stored(tmp_path)
    with locked(directory / ".lock"), pytest.raises(Busy):
        correct_paper(path, "A title", [directory], write=True)
    os.utime(path)
    with pytest.raises(Busy):
        correct_paper(path, "A title", [directory], write=True)
    assert json.loads(path.read_text()) == before
