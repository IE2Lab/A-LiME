import hashlib
import json

import pytest
from PIL import Image

from libs.structure import backfill as backfill_mod
from libs.structure import matching
from libs.structure.backfill import backfill_structure_smiles, unresolved_names
from libs.structure.classifier import caption_mentions_structures
from libs.structure.worker import StructureWorker, worker_available


def result(smiles, *, confidence=0.9, formula="C2H6O", charge=0, fragments=(0,),
           warnings=(), valid=True, box=(10, 10, 60, 60)):
    return {"id": "molecule-001", "box_pixels": list(box), "canonical_smiles": smiles,
            "valid": valid, "status": "predicted" if valid else "invalid",
            "confidence": confidence, "detector_confidence": 0.8, "formula": formula,
            "formal_charge": charge, "fragment_charges": list(fragments),
            "warnings": list(warnings), "crop": "crops/molecule-001.png"}


# ── classifier ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("caption,expected", [
    ("Chemical structure of (a) P4444IM14, (b) LiTFSI and (c) PAN.", True),
    ("Molecular structures of [C4C1Im]+, [BF4]−, and [AOT]−", True),
    ("b Structural formula of PEO.", True),
    ("Structures of the solvents used in this work", True),
    ("Cycling performance of Li||NMC811 cells at 0.5C.", False),
    ("Crystal structure refinement of the cathode", False),
])
def test_caption_keywords(caption, expected):
    assert caption_mentions_structures(caption) is expected


# ── matching: recognition-side filters ───────────────────────────────────

def test_usable_structures_filters_unreliable_recognitions():
    report = {"results": [
        result("CCO"),
        result("CCO", confidence=0.3),
        result("*CC", warnings=["wildcard_or_unresolved_group"]),
        result("[CH3]", warnings=["radical_atoms"]),
        result("CC.COCCOC", fragments=(0, 0)),
        result("[Li+].O=S(=O)([N-]S(=O)(=O)F)F", formula="F2LiNO4S2", fragments=(1, -1)),
        result(None, valid=False),
    ]}
    usable, rejected = matching.usable_structures(report)
    assert [u["number"] for u in usable] == [1, 6]
    reasons = {r["number"]: r["reason"] for r in rejected}
    assert "confidence" in reasons[2]
    assert "wildcard" in reasons[3]
    assert "radical" in reasons[4]
    assert "neutral fragment" in reasons[5]
    assert "no valid SMILES" in reasons[7]


# ── matching: name-side checks ───────────────────────────────────────────

@pytest.mark.parametrize("name,expected", [
    ("LiNO3", {"Li", "N", "O"}), ("Zn(ClO4)2", {"Zn", "Cl", "O"}),
    ("PC", None), ("HFE", None), ("LiFSI", None), ("LiCl", None), ("Pip13FSI", None),
    ("P4444IM14", None), ("FDMB", None),
])
def test_explicit_formula_elements(name, expected):
    assert matching.explicit_formula_elements(name) == expected


def structure(smiles="CCO", formula="C2H6O", charge=0):
    return {"number": 1, "smiles": smiles, "formula": formula, "formal_charge": charge,
            "box": [0, 0, 5, 5], "recognition_confidence": 0.9,
            "detector_confidence": 0.8, "crop": "crops/molecule-001.png"}


def test_check_pair_accepts_plausible_pairs():
    assert matching.check_pair("FDMB", structure("COc1ccc(F)cc1OC", "C8H9FO2")) is None
    assert matching.check_pair("LiFSI", structure("[Li+].O=S(=O)([N-]S(=O)(=O)F)F",
                                                  "F2LiNO4S2")) is None
    assert matching.check_pair("TFSI anion", structure("x", "C2F6NO4S2-", -1)) is None
    assert matching.check_pair("lithium nitrate", structure("x", "LiNO3")) is None


def test_check_pair_rejects_implausible_pairs():
    # Only the cation of an ionic liquid was drawn.
    assert "net charge" in matching.check_pair("P4444IM14", structure("x", "C16H36P+", 1))
    # "0.999" next to a drawing read as antimony.
    assert "Sb" in matching.check_pair("TTE", structure("x", "C5H4F8OSb"))
    assert "formula" in matching.check_pair("LiNO3", structure("x", "LiClO4"))


def test_match_answer_normalizes_names():
    names = ["Pyr14FSI", "FDMB", "[EMIM][BF4]"]
    assert matching.match_answer({"name": "FDMB"}, names) == "FDMB"
    assert matching.match_answer({"name": None, "compound": "Pyr₁₄ FSI"}, names) == "Pyr14FSI"
    assert matching.match_answer({"label": "EMIM BF4"}, names) == "[EMIM][BF4]"
    assert matching.match_answer({"name": "LiPF6", "label": "b"}, names) is None


def test_assign_combines_answers_and_checks():
    structures = [structure("COc1ccc(F)cc1OC", "C8H9FO2"),
                  {**structure("CCCC[P+](CCCC)(CCCC)CCCC", "C16H36P+", 1), "number": 2},
                  {**structure(), "number": 3}]
    answers = {1: {"label": "a", "compound": "FDMB", "name": "FDMB"},
               2: {"label": "b", "compound": "P4444IM14", "name": "P4444IM14"}}
    assignments, rejections = matching.assign(
        structures, answers, ["FDMB", "P4444IM14"],
        caption="Chemical structures of (a) FDMB and (b) P4444IM14.")
    assert [(a["name"], a["number"]) for a in assignments] == [("FDMB", 1)]
    reasons = {r["number"]: r["reason"] for r in rejections}
    assert "net charge" in reasons[2]
    assert "no answer" in reasons[3]


def test_a_name_nothing_in_the_figure_supports_is_rejected():
    # 10.1039/d6cc01108j Fig. 2b: four unlabelled fluoroethers; the model's
    # "label" was just the red box tag and its names were shuffled.
    structures = [structure("FC(F)(F)C(F)(F)COC1CCOC1", "C7H9F5O2")]
    answers = {1: {"label": "1", "compound": "TFETHF", "name": "TFETHF"}}
    assignments, rejections = matching.assign(structures, answers, ["TFETHF"],
                                              caption="Trend of solvation properties.")
    assert assignments == []
    assert "guess" in rejections[0]["reason"]


def test_a_printed_label_outranks_a_caption_and_is_ranked():
    s = structure("FC(F)(F)COC1CCOC1", "C6H9F3O2")
    assert matching.evidence_rank({"label": "TFETHF"}, s, "TFETHF") == 2
    assert matching.evidence_rank({"label": "c"}, s, "TFETHF", "(c) TFETHF") == 1
    assert matching.evidence_rank({"label": "c"}, s, "TFETHF", "(c) a solvent") == 0
    assert matching.evidence_rank({"label": None}, s, "TFETHF", "TFETHF") == 0


def test_two_names_never_share_one_molecule():
    pfp = "FC(F)(F)C(F)(F)COC1CCOC1"
    candidates = {
        "PFPTHF": [{"smiles": pfp, "evidence_rank": 2, "recognition_confidence": 0.97}],
        "TFETHF": [{"smiles": "C1COCC1OCC(F)(F)C(F)(F)F", "evidence_rank": 1,   # PFP again, other spelling
                    "recognition_confidence": 0.99},
                   {"smiles": "FC(F)(F)COC1CCOC1", "evidence_rank": 1,
                    "recognition_confidence": 0.90}],
        "OTHER": [{"smiles": pfp, "evidence_rank": 1, "recognition_confidence": 0.95}],
    }
    chosen, conflicts = matching.resolve(candidates)
    assert chosen["PFPTHF"]["smiles"] == pfp
    assert chosen["TFETHF"]["smiles"] == "FC(F)(F)COC1CCOC1"
    assert "OTHER" not in chosen and "PFPTHF" in conflicts["OTHER"]


# ── backfill orchestration ───────────────────────────────────────────────

class FakeWorker:
    def __init__(self, results):
        self.results, self.calls = results, []

    def extract(self, source, output, **options):
        self.calls.append(source)
        output.mkdir(parents=True)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        report = {"source_sha256": digest, "results": self.results}
        (output / "results.json").write_text(json.dumps(report))
        return report


def paper(tmp_path):
    for n in (1, 2):
        Image.new("RGB", (120, 80), "white").save(tmp_path / f"Figure{n}.png")
    (tmp_path / "captions.json").write_text(json.dumps([
        {"label": "Figure 1", "caption": "Chemical structures of (a) FDMB and (b) LiFSI."},
        {"label": "Figure 2", "caption": "Cycling of Li||Cu cells."},
    ]))
    series_item = {"name": "FDMB", "amount": None, "unit": None, "SMILES": None}
    return {
        "graph_digitization": {"Figure2": {
            "shared": {"electrolyte": {"solvents": [dict(series_item)], "salts": [
                {"name": "LiFSI", "SMILES": "[Li+].O=S(=O)([N-]S(=O)(=O)F)F"}]}},
            "series": [{"electrolyte": {"solvents": [dict(series_item)],
                                        "additives": [{"name": "<not specified>",
                                                       "SMILES": None}]}}],
        }},
        "table_extraction": [{"shared": {"electrolyte": {"solvents": []}}, "rows": [
            {"electrolyte": {"solvents": [dict(series_item)]}}]}],
    }


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("A_LIME_STRUCTURE_SMILES", "1")


def test_unresolved_names_skips_resolved_and_placeholders(tmp_path):
    assert unresolved_names(paper(tmp_path)) == ["FDMB"]


def test_backfill_stamps_smiles_and_caches_recognition(tmp_path, monkeypatch, enabled):
    output = paper(tmp_path)
    worker = FakeWorker([result("COc1ccc(F)cc1OC", formula="C8H9FO2")])
    seen_names = []

    def fake_label(annotated, caption, names, vlm_model, label=""):
        assert annotated.is_file() and "FDMB" in caption
        seen_names.append(names)
        return {1: {"label": "a", "compound": "FDMB", "name": "FDMB"}}

    monkeypatch.setattr(matching, "label_structures", fake_label)
    screen = lambda path, caption: (caption_mentions_structures(caption), "test")
    summary = backfill_structure_smiles(output, tmp_path, "openai/test", worker=worker,
                                        screen=screen)

    assert seen_names == [["FDMB"]]
    assert [p.name for p in worker.calls] == ["Figure1.png"]  # Figure2 screened out
    assert summary["resolved"]["FDMB"]["SMILES"] == "COc1ccc(F)cc1OC"
    fig = output["graph_digitization"]["Figure2"]
    for item in (fig["shared"]["electrolyte"]["solvents"][0],
                 fig["series"][0]["electrolyte"]["solvents"][0],
                 output["table_extraction"][0]["rows"][0]["electrolyte"]["solvents"][0]):
        assert item["SMILES"] == "COc1ccc(F)cc1OC"
        assert item["smiles_source"] == "figure_structure"
        assert item["structure_evidence"]["figure"] == "Figure1.png"
    # Looked-up SMILES are never overwritten.
    assert "smiles_source" not in fig["shared"]["electrolyte"]["salts"][0]
    assert (tmp_path / "structures" / "structures.json").is_file()

    # A rerun reuses the cached recognition instead of calling the worker.
    rerun = paper(tmp_path)
    backfill_structure_smiles(rerun, tmp_path, "openai/test", worker=worker, screen=screen)
    assert len(worker.calls) == 1
    assert rerun["table_extraction"][0]["rows"][0]["electrolyte"]["solvents"][0]["SMILES"]

    # A re-extracted (changed) figure is recognized again.
    third = paper(tmp_path)
    Image.new("RGB", (120, 80), "gray").save(tmp_path / "Figure1.png")
    backfill_structure_smiles(third, tmp_path, "openai/test", worker=worker, screen=screen)
    assert len(worker.calls) == 2


def test_backfill_does_nothing_without_unresolved_names(tmp_path, enabled):
    output = {"graph_digitization": {"Figure1": {"shared": {"electrolyte": {
        "solvents": [{"name": "EC", "SMILES": "C1COC(=O)O1"}]}}}}}
    worker = FakeWorker([])
    assert backfill_structure_smiles(output, tmp_path, "openai/test", worker=worker) is None
    assert worker.calls == []


def test_backfill_disabled_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("A_LIME_STRUCTURE_SMILES", "0")
    worker = FakeWorker([])
    assert backfill_structure_smiles(paper(tmp_path), tmp_path, "openai/test",
                                     worker=worker) is None
    assert worker.calls == []


def test_backfill_rejects_ion_only_drawing(tmp_path, monkeypatch, enabled):
    output = paper(tmp_path)
    worker = FakeWorker([result("C[N+]1(C)CCCC1", formula="C6H14N+", charge=1,
                                fragments=(1,))])
    monkeypatch.setattr(matching, "label_structures",
                        lambda *a, **k: {1: {"label": "a", "compound": "FDMB",
                                             "name": "FDMB"}})
    summary = backfill_structure_smiles(output, tmp_path, "openai/test", worker=worker,
                                        screen=lambda p, c: (True, "test"))
    assert summary["resolved"] == {}
    entry = next(f for f in summary["figures"] if f["figure"] == "Figure1.png")
    assert "net charge" in entry["unassigned"][0]["reason"]
    assert unresolved_names(output) == ["FDMB"]


# ── the real worker, across environments (no model weights needed) ───────

@pytest.mark.skipif(not worker_available(), reason="mol2sm/.venv not installed")
def test_real_worker_round_trip(tmp_path):
    image = tmp_path / "figure.png"
    Image.new("RGB", (100, 60), "white").save(image)
    worker = StructureWorker(log_path=tmp_path / "worker.log")
    try:
        assert "rdkit" in worker.request({"op": "ping"}, timeout=120)["versions"]
        report = worker.extract(image, tmp_path / "out", mode="single", backend="none")
        assert report["results"][0]["status"] == "not_run"
    finally:
        worker.close()
