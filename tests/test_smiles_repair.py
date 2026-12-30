"""Tests for the PubChem name gate (SMILES.name_class) and the SMILES repair agent (libs.repair).

No network: PubChem, OPSIN and the model are replaced by fakes.
"""

from __future__ import annotations

import csv
import json
from types import SimpleNamespace

import pytest

from libs.SMILES import name_class as nc
from libs.SMILES.local_lookup import lookup_local_smiles


@pytest.fixture(autouse=True)
def _isolated_resolutions(monkeypatch, tmp_path):
    monkeypatch.setenv("A_LIME_NAME_RESOLUTIONS", str(tmp_path / "resolutions.json"))
    monkeypatch.setenv("A_LIME_MONITOR", "off")
    # These tests intentionally repair an unknown G2. Keep that premise stable
    # as real extraction runs learn new names in the persistent registry.
    # Likewise SO4, or CuSO4 is joined from its ions and never reaches PubChem.
    from libs.SMILES.registry import DEFAULT_TABLE
    with DEFAULT_TABLE.open(newline="") as stream:
        reader = csv.DictReader(stream)
        headers, rows = reader.fieldnames, list(reader)
    table = tmp_path / "chemicals.csv"
    with table.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerows(r for r in rows if r.get("abbr") not in ("G2", "SO4"))
    monkeypatch.setenv("A_LIME_CHEMICAL_TABLE", str(table))


class FakePubChem:
    """Stands in for pubchempy; records every name query."""

    def __init__(self, hits=None):
        self.hits = hits or {}   # query -> [(cid, formula, smiles)]
        self.queries = []

    def get_compounds(self, query, namespace="name"):
        self.queries.append(query)
        return [SimpleNamespace(cid=cid, molecular_formula=f, smiles=s) for cid, f, s in self.hits.get(query, [])]

    def compound(self, cid):
        for rows in self.hits.values():
            for c, f, s in rows:
                if c == cid:
                    return SimpleNamespace(cid=c, molecular_formula=f, connectivity_smiles=s, record={})
        raise LookupError(cid)


@pytest.fixture
def pubchem(monkeypatch):
    fake = FakePubChem()
    import libs.SMILES.get_smiles as gs
    monkeypatch.setattr(gs.pcp, "get_compounds", fake.get_compounds)
    monkeypatch.setattr(gs.pcp.Compound, "from_cid", staticmethod(fake.compound))
    return fake


# ── Name classes ─────────────────────────────────────────────────────────

class TestClassifyName:
    @pytest.mark.parametrize("name", ["diglyme", "fluoroethylene carbonate (FEC)", "Li salt",
                                      "1-propyl-3-methylpyrrolidinium bis(trifluoromethylsulfonyl)imide"])
    def test_full_names(self, name):
        assert nc.classify_name(name) == nc.FULL_NAME

    @pytest.mark.parametrize("name", ["LiPF6", "1 M LiPF6", "Fe2(SO4)3", "MnSO4·H2O", "Na4P2O7·10H2O",
                                      "HCOONa", "Li6PS5Cl", "Y₂O₃"])
    def test_formulas(self, name):
        assert nc.classify_name(name) == nc.FORMULA

    @pytest.mark.parametrize("name", ["FEC", "G2", "TFETHF", "LiTFSI", "Zn(OTf)2", "[EMIM]OAc", "MeOH",
                                      # one-letter symbols, no digits: read as acronyms
                                      "PC", "VC", "PS", "BPY", "KOH"])
    def test_abbreviations(self, name):
        assert nc.classify_name(name) == nc.ABBREVIATION

    def test_hydrate_and_parentheses_counts(self):
        assert nc.formula_counts("Fe2(SO4)3") == {"Fe": 2, "S": 3, "O": 12}
        assert nc.formula_counts("Na4P2O7·10H2O") == {"Na": 4, "P": 2, "O": 17, "H": 20}

    def test_composition_must_match_exactly(self):
        assert nc.composition_matches("MnSO4·H2O", "H2MnO5S")
        assert nc.composition_matches("LiPF6", "F6LiP")
        assert not nc.composition_matches("Fe2(SO4)3", "Fe2H2O13S3")   # the hydrate
        assert not nc.composition_matches("LiFSI", "F2LiNO4S2")        # an acronym that parses

    def test_query_drops_concentration_and_trailing_acronym(self):
        assert nc.pubchem_query("fluoroethylene carbonate (FEC)") == "fluoroethylene carbonate"
        assert nc.pubchem_query("1 M LiPF6") == "LiPF6"
        assert nc.pubchem_query("fluoroethylene carbonate(FEC)") == "fluoroethylene carbonate"
        assert nc.pubchem_query("Li1.4Al0.4Ti1.6(PO4)3 (LATP)") == "Li1.4Al0.4Ti1.6(PO4)3"

    @pytest.mark.parametrize("name", ["Li(BETI-FSI)", "Li(BNTI-TFSI)", "Li(BETI-BETI)", "Li(TFSI)"])
    def test_anion_in_parentheses_is_not_dropped(self, name):
        # Dropping it left "Li", which PubChem answers with lithium metal.
        assert nc.pubchem_query(name) == name
        assert nc.classify_name(name) == nc.ABBREVIATION

    def test_attached_formula_group_counts_toward_the_composition(self):
        assert nc.pubchem_query("Mg(BH4)") == "Mg(BH4)"
        assert not nc.composition_matches("Mg(BH4)", "Mg")


# ── Get_smiles gate ──────────────────────────────────────────────────────

class TestPubChemGate:
    def test_abbreviation_is_never_sent_to_pubchem(self, pubchem):
        from libs.SMILES.get_smiles import Get_smiles
        helper = Get_smiles(["TFETHF"], report=False, doi="")
        assert helper.smiles_dict["TFETHF"] is None
        assert pubchem.queries == []
        assert helper.failures[0]["name_class"] == nc.ABBREVIATION

    def test_full_name_is_searched_without_trailing_acronym(self, pubchem):
        from libs.SMILES.get_smiles import Get_smiles
        pubchem.hits["2-methoxyethyl ether"] = [(8150, "C6H14O3", "COCCOCCOC")]
        helper = Get_smiles(["2-methoxyethyl ether (G2)"], report=False, doi="")
        assert helper.smiles_dict["2-methoxyethyl ether (G2)"] == "COCCOCCOC"
        assert helper.cid_dict["2-methoxyethyl ether (G2)"] == 8150
        assert pubchem.queries == ["2-methoxyethyl ether"]

    def test_formula_skips_a_hydrate_and_takes_the_exact_match(self, pubchem):
        from libs.SMILES.get_smiles import Get_smiles
        pubchem.hits["CuSO4"] = [(1, "CuH10O9S", "x"), (2, "CuO4S", "[Cu+2].[O-]S(=O)(=O)[O-]")]
        helper = Get_smiles(["CuSO4"], report=False, doi="")
        assert helper.smiles_dict["CuSO4"] == "[Cu+2].[O-]S(=O)(=O)[O-]"

    def test_formula_with_no_exact_match_fails(self, pubchem):
        from libs.SMILES.get_smiles import Get_smiles
        pubchem.hits["Fe2(SO4)3"] = [(167265, "Fe2H2O13S3", "O.x")]
        helper = Get_smiles(["Fe2(SO4)3"], report=False, doi="")
        assert helper.smiles_dict["Fe2(SO4)3"] is None
        assert "composition differs" in helper.failures[0]["reason"]

    def test_paper_resolution_applies_only_to_its_paper(self, pubchem):
        from libs.SMILES import paper_resolutions
        from libs.SMILES.get_smiles import Get_smiles
        paper_resolutions.save({"10.1/A": {"G2": {"status": "resolved", "smiles": "COCCOCCOC"},
                                           "PVDF": {"status": "non_molecular", "kind": "polymer"}}})
        here = Get_smiles(["G2", "PVDF"], report=False, doi="10.1/a")
        assert here.smiles_dict == {"G2": "COCCOCCOC", "PVDF": None}
        assert here.failures == []          # a known non-molecule is not a failure
        elsewhere = Get_smiles(["G2"], report=False, doi="10.1/b")
        assert elsewhere.smiles_dict["G2"] is None

    def test_density_name_search_skips_abbreviations(self, monkeypatch):
        import pubchempy as pcp
        from libs.unit.density import DensityLookup
        seen = []
        monkeypatch.setattr(pcp, "get_cids", lambda ident, ns: seen.append((ident, ns)) or [])
        lookup = DensityLookup.__new__(DensityLookup)
        lookup._last_request = 0.0
        monkeypatch.setattr(lookup, "_throttle", lambda: None, raising=False)
        assert lookup._cid("TFETHF", None) is None
        assert seen == []
        lookup._cid("dimethyl carbonate", None)
        assert seen == [("dimethyl carbonate", "name")]


# ── Local table salts ────────────────────────────────────────────────────

class TestLocalSaltCharges:
    @pytest.fixture(autouse=True)
    def _ions_only(self, _isolated_resolutions, tmp_path, monkeypatch):
        # Complete salts in the evolving registry bypass ion assembly entirely.
        table = tmp_path / "ions.csv"
        table.write_text(
            "abbr,name,category,smiles\n"
            "Li,lithium ion,cation,[Li+]\n"
            "Zn,zinc ion,cation,[Zn+2]\n"
            "C2O4,oxalate,anion,O=C([O-])C(=O)[O-]\n"
            "NO3,nitrate,anion,O=[N+]([O-])[O-]\n"
            "TFSI,,anion,O=S(=O)([N-]S(=O)(=O)C(F)(F)F)C(F)(F)F\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("A_LIME_CHEMICAL_TABLE", str(table))

    def test_dianion_gets_two_lithium(self):
        assert lookup_local_smiles("lithium oxalate") == "[Li+].[Li+].O=C([O-])C(=O)[O-]"

    def test_nitrate_is_net_minus_one(self):
        assert lookup_local_smiles("LiNO3").count("[Li+]") == 1

    def test_written_count_is_kept(self):
        smiles = lookup_local_smiles("Zn(TFSI)2")
        assert smiles.startswith("[Zn+2].") and smiles.count("[N-]") == 2


# ── Definitions ──────────────────────────────────────────────────────────

def corpus_of(*texts, source="main"):
    from libs.repair.corpus import Passage, PaperCorpus
    corpus = PaperCorpus(doi="10.1/test", title="Test paper")
    corpus.passages = [Passage(source, t) for t in texts]
    return corpus


class TestDefinitions:
    def find(self, name, *texts):
        from libs.repair.definitions import find_definitions
        return [(d.full_name, d.shape) for d in find_definitions(name, corpus_of(*texts))]

    def test_long_form_before_parenthesis(self):
        assert self.find("FEC", "It contained fluoroethylene carbonate (FEC) as additive.") == [
            ("fluoroethylene carbonate", "long_paren")]

    def test_long_form_inside_parenthesis_keeps_locant_commas(self):
        assert self.find("TTE", "TTE (1,1,2,2-tetrafluoroethyl 2,2,3,3-tetrafluoropropyl ether, 99%, TCI)")[0][0] == \
            "1,1,2,2-tetrafluoroethyl 2,2,3,3-tetrafluoropropyl ether"

    def test_long_form_is_extended_over_name_parts(self):
        from libs.repair.definitions import find_definitions
        (d,) = find_definitions("TTEE", corpus_of(
            "as the sodium salt, hexafluoroisopropyl 2,2,2-trifluoroethyl ether (TTEE) as the diluent"))
        assert d.full_name == "hexafluoroisopropyl 2,2,2-trifluoroethyl ether"
        assert d.shorter == "2,2,2-trifluoroethyl ether"

    def test_name_phrase_for_acronyms_that_do_not_spell_the_name(self):
        assert self.find("G2", "The solvent was diethylene glycol dimethyl ether (G2).") == [
            ("diethylene glycol dimethyl ether", "name_phrase")]

    def test_alias_cue(self):
        assert self.find("LiFSA", "lithium bis(fluorosulfonyl)amide, hereafter denoted as LiFSA, was dried.")[0][0] == \
            "lithium bis(fluorosulfonyl)amide"

    def test_panel_labels_are_not_definitions(self):
        assert self.find("GA", "Zn anodes in ZSO (left) and ZSO/GA (right).") == []


# ── Repair agent ─────────────────────────────────────────────────────────

STRUCTURES = {"diglyme": "COCCOCCOC", "EC": "O=C1OCCO1", "DMC": "COC(=O)OC",
              "2,2,2-trifluoroethyl ether": "FC(F)(F)COCC(F)(F)F"}


@pytest.fixture
def resolver(monkeypatch, pubchem):
    from libs.repair import agent
    from libs.repair.resolve import Resolution

    def fake(name, use_opsin=True):
        smiles = STRUCTURES.get(name)
        return Resolution(smiles, "fake") if smiles else None
    monkeypatch.setattr(agent, "resolve_name", fake)
    return fake


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def predict(self, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.replies.pop(0))


class TestRepairAgent:
    TEXT = "The electrolyte was 1 M NaBPh4 in diglyme (G2), which exhibits a high transference number."

    def test_invented_quote_is_rejected_then_genuine_quote_accepted(self, resolver):
        from libs.repair.agent import repair_name
        llm = ScriptedLLM(
            {"action": "answer", "full_name": "diglyme", "quote": "G2 is diglyme, a common solvent."},
            {"action": "answer", "full_name": "diglyme", "quote": "1 M NaBPh4 in diglyme, (G2), which"})
        corpus = corpus_of("G2 was used throughout.", self.TEXT.replace("diglyme (G2)", "diglyme, (G2)"))
        result = repair_name("G2", corpus, llm=llm)
        assert result.outcome == "resolved" and result.method == "agent"
        assert result.smiles == "COCCOCCOC"
        assert "not appear verbatim" in result.steps[0]["observation"]
        assert "rejected" in llm.prompts[1]

    def test_full_name_must_be_in_the_quote(self, resolver):
        from libs.repair.agent import verify_answer
        corpus = corpus_of("G2 was used as the solvent for all cells.")
        structure, message = verify_answer({"full_name": "diglyme", "quote": "G2 was used as the solvent"},
                                           "G2", corpus)
        assert structure is None and "full name must come from the paper" in message

    def test_model_cannot_answer_with_another_abbreviation(self, resolver):
        from libs.repair.agent import verify_answer
        corpus = corpus_of("G2 (DEGDME) was used.")
        structure, message = verify_answer({"full_name": "DEGDME", "quote": "G2 (DEGDME) was used."}, "G2", corpus)
        assert structure is None and "abbreviation" in message

    def test_non_molecular_needs_a_cue_in_the_quote(self, resolver):
        from libs.repair.agent import verify_non_molecular
        corpus = corpus_of("PAN binder was mixed with carbon.", "PAN was used.")
        ok, _ = verify_non_molecular({"kind": "polymer", "quote": "PAN binder was mixed"}, "PAN", corpus)
        bad, message = verify_non_molecular({"kind": "polymer", "quote": "PAN was used."}, "PAN", corpus)
        assert ok and ok["kind"] == "polymer"
        assert bad is None and "nothing in the quote" in message

    def test_definition_stage_needs_no_model(self, resolver):
        from libs.repair.agent import repair_name
        result = repair_name("G2", corpus_of(self.TEXT), llm=None)
        assert result.outcome == "resolved" and result.method == "definition"
        assert result.evidence["quote"].startswith("The electrolyte was")

    def test_only_the_tail_of_the_name_resolving_goes_to_review(self, resolver):
        from libs.repair.agent import repair_name
        result = repair_name("TTEE", corpus_of(
            "the salt, hexafluoroisopropyl 2,2,2-trifluoroethyl ether (TTEE) as diluent"))
        assert result.outcome == "needs_review"

    def test_mixture_of_resolvable_parts(self, resolver):
        from libs.repair.agent import repair_name
        result = repair_name("EC/DMC", corpus_of("EC/DMC was the solvent."))
        assert result.outcome == "non_molecular" and result.kind == "mixture"
        assert [c["name"] for c in result.components] == ["EC", "DMC"]

    def test_material_and_fractional_formulas_by_rule(self, resolver):
        from libs.repair.agent import repair_name
        corpus = corpus_of("nothing")
        assert repair_name("Ta-doped LLZO", corpus).kind == "material"
        assert repair_name("Li5.4PS4.4Cl1.6", corpus).kind == "non_stoichiometric"

    def test_give_up_leaves_the_name_unresolved(self, resolver):
        from libs.repair.agent import repair_name
        llm = ScriptedLLM({"action": "give_up", "reason": "only drawn in Fig. 1"})
        result = repair_name("TFETHF", corpus_of("TFETHF was synthesized (Fig. 1)."), llm=llm)
        assert result.outcome == "unresolved" and not result.accepted

    def test_charge_check(self):
        from libs.repair.agent import charge_problem
        assert charge_problem("[Li+].O=C([O-])C(=O)[O-]", "lithium oxalate")
        assert charge_problem("C[N+](C)(C)CCO", "cholinium") is None
        assert charge_problem("CCC[NH+]1CCC(C)C1", "PYR") is not None

    def test_accepted_results_are_stored_per_paper(self, resolver):
        from libs.repair.agent import repair_name
        from libs.repair.runner import save_accepted
        from libs.SMILES import paper_resolutions
        result = repair_name("G2", corpus_of(self.TEXT))
        save_accepted([result])
        stored = paper_resolutions.lookup("10.1/TEST", "G2")
        assert stored["status"] == "resolved" and stored["smiles"] == "COCCOCCOC"
        assert stored["evidence"]["quote"]


class TestReviewFindings:
    """Cases found by hand-checking the first full run (2026-10-11)."""

    def test_backbone_name_in_the_same_sentence_is_not_a_definition(self, resolver):
        from libs.repair.agent import verify_answer
        quote = ("we synthesized asymmetric ethers based on 1-ethoxy-2-methoxyethane (EME) backbones by "
                 "incorporating terminal fluorinated moieties (-CF2H, -CF2CF2H, and -CF2CF3; denoted as "
                 "F2EME, F4MEP, and F5MEP, respectively)")
        STRUCTURES["1-ethoxy-2-methoxyethane"] = "CCOCCOC"
        structure, message = verify_answer({"full_name": "1-ethoxy-2-methoxyethane", "quote": quote},
                                           "F2EME", corpus_of(quote))
        assert structure is None and "not stated as the meaning" in message

    def test_anhydrous_structure_for_a_hydrate_goes_to_review(self):
        from libs.repair.agent import composition_problem
        anhydrous = "O=P([O-])([O-])OP(=O)([O-])[O-].[Na+].[Na+].[Na+].[Na+]"
        assert composition_problem("Na4P2O7·10H2O", anhydrous)
        assert composition_problem("Pb(ClO4)2·3H2O",
                                   "O.O.O.[O-][Cl+3]([O-])([O-])[O-].[O-][Cl+3]([O-])([O-])[O-].[Pb+2]") is None

    def test_non_molecular_is_refused_when_the_quote_defines_a_molecule(self, resolver):
        from libs.repair.agent import verify_non_molecular
        quote = "The resulting sodium tetraphenylborate (NaBPh4) diglyme (G2) electrolyte exhibits"
        verdict, message = verify_non_molecular({"kind": "mixture", "quote": quote}, "G2", corpus_of(quote))
        assert verdict is None and "one molecule" in message

    def test_phrase_stops_at_another_abbreviation(self):
        from libs.repair.definitions import find_definitions
        (d,) = find_definitions("G2", corpus_of("The resulting sodium tetraphenylborate (NaBPh4) diglyme (G2) electrolyte"))
        assert d.full_name == "diglyme"

    def test_fractional_formula_in_quote_supports_inorganic_solid(self, resolver):
        from libs.repair.agent import verify_non_molecular
        quote = "the cathode NFMO (P2-Na2/3Fe1/3Mn2/3O2) was prepared"
        verdict, _ = verify_non_molecular({"kind": "inorganic_solid", "quote": quote}, "NFMO", corpus_of(quote))
        assert verdict and verdict["kind"] == "inorganic_solid"


class TestResolverSources:
    @pytest.fixture
    def sources(self, monkeypatch):
        from libs.repair import resolve
        state = {"pubchem": (None, None, "not_found"), "opsin": None}
        monkeypatch.setattr(resolve, "_pubchem", lambda name: state["pubchem"])
        monkeypatch.setattr(resolve, "opsin", lambda name: state["opsin"])
        return state

    def test_opsin_is_not_used_when_pubchem_errored(self, sources):
        from libs.repair.resolve import resolve_name
        sources.update(pubchem=(None, None, "error"), opsin="CCOCC")
        assert resolve_name("diethyl ether thing") is None

    def test_opsin_is_used_when_pubchem_has_no_match(self, sources):
        from libs.repair.resolve import resolve_name
        sources.update(opsin="FC1CCOC1")
        assert resolve_name("3-fluorotetrahydrofuran").resolver == "opsin"

    def test_disagreeing_sources_are_flagged(self, sources):
        from libs.repair.resolve import resolve_name
        sources.update(pubchem=("FC(F)C(F)(F)OCC(F)(F)F", 164596, "found"),
                       opsin="FC(F)C(F)(F)C(OC(C(F)(F)F)C(F)(F)C(F)F)C(F)(F)F")
        res = resolve_name("1,1,2,2-tetrafluoroethyl-2,2,2-trifluoroethyl ether")
        assert res.resolver == "pubchem:164596" and res.conflict


def test_soft_hyphen_does_not_hide_a_definition(resolver):
    from libs.repair.definitions import find_definitions
    from libs.repair.corpus import normalize_text
    text = normalize_text("sodium diphosphate ­(Na4P2O7·10H2O, DAMAO, 99%)")
    assert [d.full_name for d in find_definitions("Na4P2O7·10H2O", corpus_of(text))] == ["sodium diphosphate"]


def test_apply_report_stores_only_accepted(tmp_path, monkeypatch):
    from libs.repair.__main__ import main
    from libs.SMILES import paper_resolutions
    report = tmp_path / "r.json"
    report.write_text(json.dumps({"results": [
        {"doi": "10.1/x", "name": "G2", "outcome": "resolved", "method": "definition", "smiles": "COCCOCCOC"},
        {"doi": "10.1/x", "name": "HFE", "outcome": "needs_review", "smiles": "C"},
        {"doi": "10.1/x", "name": "PAN", "outcome": "non_molecular", "kind": "polymer"}]}))
    assert main(["--apply-report", str(report)]) == 0
    stored = paper_resolutions.load_all()["10.1/x"]
    assert set(stored) == {"G2", "PAN"} and stored["G2"]["verified_at"]


# ── Pipeline step (libs.repair.pipeline) ─────────────────────────────────

def _output_with(*names):
    items = [{"name": n, "SMILES": None} for n in names]
    return {"doi": "10.1/pipe", "title": "T",
            "graph_digitization": {"Figure1.png": {"series": [{"electrolyte": {"solvents": items}}]}}}


@pytest.fixture
def paper_text(tmp_path):
    path = tmp_path / "paper.xml"
    path.write_text("<article><p>Cells used 1 M NaBPh4 in diglyme (G2) as electrolyte. "
                    "TFETHF was synthesized (Fig. 1).</p></article>")
    return path


class TestPipelineStep:
    def test_off_by_default_changes_nothing(self, monkeypatch, paper_text):
        from libs.repair.pipeline import repair_extracted_output
        monkeypatch.delenv("A_LIME_REPAIR", raising=False)
        output = _output_with("G2")
        assert repair_extracted_output(output, doi="10.1/pipe", content_path=paper_text) is None
        assert "smiles_repair" not in output

    def test_rules_mode_stamps_and_stores(self, resolver, paper_text):
        from libs.repair.pipeline import repair_extracted_output
        from libs.SMILES import paper_resolutions
        output = _output_with("G2", "TFETHF")
        counts = repair_extracted_output(output, doi="10.1/pipe", content_path=paper_text, mode="rules")
        assert counts == {"resolved": 1, "unresolved": 1}
        g2, tfethf = output["graph_digitization"]["Figure1.png"]["series"][0]["electrolyte"]["solvents"]
        assert g2["SMILES"] == "COCCOCCOC" and g2["smiles_source"] == "repair"
        assert g2["full_name"] == "diglyme" and "diglyme (G2)" in g2["smiles_evidence"]["quote"]
        assert tfethf["SMILES"] is None and "smiles_source" not in tfethf
        assert [r["outcome"] for r in output["smiles_repair"]["results"]] == ["resolved", "unresolved"]
        assert paper_resolutions.lookup("10.1/pipe", "G2")["smiles"] == "COCCOCCOC"

    def test_stored_resolution_is_reused_without_repairing(self, monkeypatch, resolver, paper_text):
        from libs.repair import agent
        from libs.repair.pipeline import repair_extracted_output
        repair_extracted_output(_output_with("G2"), doi="10.1/pipe", content_path=paper_text, mode="rules")
        monkeypatch.setattr(agent, "repair_name", lambda *a, **k: pytest.fail("repaired twice"))
        output = _output_with("G2")
        repair_extracted_output(output, doi="10.1/pipe", content_path=paper_text, mode="llm",
                                llm=ScriptedLLM())
        item = output["graph_digitization"]["Figure1.png"]["series"][0]["electrolyte"]["solvents"][0]
        assert item["SMILES"] == "COCCOCCOC"

    def test_llm_mode_uses_the_model_for_what_rules_leave(self, resolver, tmp_path):
        from libs.repair.pipeline import repair_extracted_output
        path = tmp_path / "p.xml"
        path.write_text("<p>The solvent, diglyme, abbreviated G2 here, was dried.</p>")
        llm = ScriptedLLM({"action": "answer", "full_name": "diglyme",
                           "quote": "diglyme, abbreviated G2 here"})
        output = _output_with("G2")
        counts = repair_extracted_output(output, doi="10.1/pipe2", content_path=path, mode="llm", llm=llm)
        assert counts == {"resolved": 1} and llm.prompts

    def test_needs_review_is_not_stamped(self, resolver, tmp_path):
        from libs.repair.pipeline import repair_extracted_output
        path = tmp_path / "p.xml"
        path.write_text("<p>the salt, hexafluoroisopropyl 2,2,2-trifluoroethyl ether (TTEE) as diluent</p>")
        output = _output_with("TTEE")
        assert repair_extracted_output(output, doi="10.1/pipe3", content_path=path, mode="rules") == {
            "needs_review": 1}
        item = output["graph_digitization"]["Figure1.png"]["series"][0]["electrolyte"]["solvents"][0]
        assert item["SMILES"] is None and "smiles_source" not in item

    def test_options(self, monkeypatch):
        import argparse
        from libs.repair.pipeline import add_arguments, apply_options, repair_mode
        # setenv (not delenv) so the values apply_options writes are undone afterwards.
        monkeypatch.setenv("A_LIME_REPAIR", "off")
        monkeypatch.setenv("A_LIME_REPAIR_MODEL", "")
        parser = argparse.ArgumentParser()
        add_arguments(parser)
        args = parser.parse_args(["--repair", "llm", "--repair-model", "qwen3.8:27b"])
        assert apply_options(args.repair, args.repair_model) == "llm"
        assert repair_mode() == "llm"
        assert apply_options(None) == "llm"            # no flag: environment kept
        with pytest.raises(ValueError):
            apply_options("sometimes")


def test_run_report_drops_names_repaired_later():
    from libs.monitor.agent import build_digest
    issues = [
        {"kind": "smiles_lookup_failed", "doi": "10.1/a", "message": "m", "details": {"name": "G2"}},
        {"kind": "smiles_lookup_failed", "doi": "10.1/a", "message": "m", "details": {"name": "TFETHF"}},
        {"kind": "smiles_repaired", "doi": "10.1/a", "message": "m", "details": {"name": "G2"}},
    ]
    text, _, failures = build_digest(issues)
    assert failures == {"TFETHF": 1}
    assert "1 of these were repaired later" in text


# ── Failures found in the 2026-11 runs ──────────────────────────────────

class TestNameCleanup:
    """Names the extraction wrote in a form the paper never uses."""

    def test_abbreviation_with_bracketed_expansion_is_repaired_through_the_abbreviation(self, resolver):
        from libs.repair.agent import repair_name
        result = repair_name("G2 (diglyme)", corpus_of(TestRepairAgent.TEXT))
        assert result.name == "G2 (diglyme)"
        assert result.outcome == "resolved" and result.smiles == "COCCOCCOC"

    def test_parts_that_disagree_go_to_review(self, resolver):
        from libs.repair.agent import repair_name
        text = TestRepairAgent.TEXT + " 2,2,2-trifluoroethyl ether was the diluent."
        result = repair_name("G2 (2,2,2-trifluoroethyl ether)", corpus_of(text))
        assert result.outcome == "needs_review"
        assert "different structures" in result.notes[-1]

    def test_expansion_the_paper_does_not_contain_is_not_accepted(self, resolver):
        from libs.repair.agent import repair_name
        result = repair_name("TFETHF (2,2,2-trifluoroethyl ether)", corpus_of("TFETHF was synthesized."))
        assert result.outcome == "needs_review" and not result.accepted
        assert "does not contain it" in " ".join(result.notes)

    def test_model_runs_once_on_the_bare_abbreviation(self, resolver):
        from libs.repair.agent import repair_name
        llm = ScriptedLLM({"action": "give_up", "reason": "not stated"})
        result = repair_name("TFETHF (fluorinated ether)", corpus_of("TFETHF was synthesized."), llm=llm)
        assert len(llm.prompts) == 1 and 'Name to resolve: "TFETHF"' in llm.prompts[0]
        assert result.name == "TFETHF (fluorinated ether)" and result.outcome == "unresolved"

    @pytest.mark.parametrize("name", ["unspecified", "carbonate-based (unspecified)", "N/A"])
    def test_placeholders_cost_no_lookup_and_no_model(self, resolver, pubchem, name):
        from libs.repair.agent import repair_name
        llm = ScriptedLLM()
        result = repair_name(name, corpus_of("some text"), llm=llm)
        assert result.method == "placeholder" and result.outcome == "unresolved"
        assert pubchem.queries == [] and llm.prompts == []

    def test_placeholder_note_in_brackets_is_dropped(self, resolver):
        from libs.repair.agent import repair_name
        name = "G2 (formulation shorthand; components not explicitly defined in provided text)"
        result = repair_name(name, corpus_of(TestRepairAgent.TEXT))
        assert result.outcome == "resolved" and result.smiles == "COCCOCCOC"

    @pytest.mark.parametrize("name, expected", [
        ("LiFSA (lithium bis(fluorosulfonyl) amide)", ("LiFSA", "lithium bis(fluorosulfonyl) amide")),
        ("poly(ethylene oxide)", None), ("Mg(I3)2", None), ("EC/DMC (1:1)", ("EC/DMC", "1:1"))])
    def test_split_annotation(self, name, expected):
        from libs.repair.agent import split_annotation
        assert split_annotation(name) == expected

    def test_hydrate_dot_variants_match(self):
        from libs.repair.corpus import name_pattern, normalize_text
        assert name_pattern("Li2ZnCl4·9H2O").search(normalize_text("The 31 Li2ZnCl4⋅9H2O electrolyte"))

    def test_line_break_hyphen_does_not_hide_a_definition(self):
        from libs.repair.definitions import find_definitions
        text = "diluents (dichloromethane (C1-2Cl), C2-2Cl, 1,3-dichloropropane (C3- 2Cl), 1,4-dichlorobutane"
        assert "1,3-dichloropropane" in [d.full_name for d in find_definitions("C3-2Cl", corpus_of(text))]

    def test_formulation_denoted_with_a_concentration(self, resolver):
        from libs.repair.agent import repair_name
        from libs.repair.definitions import find_definitions
        text = ("we developed an optimized electrolyte consisting of 1 M LiPF6 in EC/DMC (3:7 by volume), "
                "hereafter denoted as 1 M MFS. For comparison")
        (d,) = find_definitions("MFS", corpus_of(text))
        assert d.full_name == "1 M LiPF6 in EC/DMC (3:7 by volume)" and d.shape == "alias_cue"
        STRUCTURES["LiPF6"] = "F[P-](F)(F)(F)(F)F.[Li+]"
        result = repair_name("MFS", corpus_of(text))
        assert result.outcome == "non_molecular" and result.kind == "mixture"
        assert [c["name"] for c in result.components] == ["LiPF6", "EC", "DMC"]

    def test_mixing_ratio_is_not_a_component(self):
        from libs.repair.resolve import split_components
        assert split_components("1 M KFSI in TMP/TFTS (3:7 by volume)") == ["KFSI", "TMP", "TFTS"]
        assert split_components("LiFSI in AN-DCM (1:4, vol)") == ["LiFSI", "AN", "DCM"]

    def test_spelling_variants(self):
        from libs.repair.resolve import spelling_variants
        assert spelling_variants("1,1,2,2-tetrafuoro-1-(2,2,2-trifuoroethoxy)ethane") == [
            "1,1,2,2-tetrafluoro-1-(2,2,2-trifluoroethoxy)ethane"]
        assert spelling_variants("γ-valerolactone") == ["gamma-valerolactone"]
        assert spelling_variants("fluoroethylene carbonate") == []


def test_resolver_tries_the_repaired_spelling(monkeypatch):
    from libs.repair import resolve
    from libs.SMILES import local_lookup
    asked = []
    monkeypatch.setattr(local_lookup, "lookup_local_smiles", lambda name: None)
    monkeypatch.setattr(resolve, "_pubchem", lambda name: asked.append(name) or (
        ("CC1CCC(=O)O1", 7921, "found") if name == "gamma-valerolactone" else (None, None, "not_found")))
    monkeypatch.setattr(resolve, "opsin", lambda name: None)
    assert resolve.resolve_name("γ-valerolactone").smiles == "CC1CCC(=O)O1"
    assert asked == ["γ-valerolactone", "gamma-valerolactone"]


class TestLegacyLayout:
    """The experimental miner's parallel arrays in ``text_extraction``."""

    @staticmethod
    def output():
        entry = {"Li_salt": {"material": ["NaBPh4"], "concentration": [1], "unit": ["M"],
                             "SMILES": ["[Na+].c1ccc([B-](c2ccccc2)(c2ccccc2)c2ccccc2)cc1"]},
                 "solvent": {"material": ["G2"], "solvent_volume_ratio": None, "unit": None},
                 "electrolyte_validation": {"original_electrolyte": {
                     "Li_salt": {"material": ["G2"], "SMILES": [None]}}}}
        return {"doi": "10.1/pipe", "title": "T", "text_extraction": {"1_a": [{"electrolyte": entry}]}}

    def test_names_are_collected_only_when_asked(self):
        from libs.structure.backfill import unresolved_names
        assert unresolved_names(self.output()) == []
        assert unresolved_names(self.output(), legacy=True) == ["G2"]

    def test_repair_reaches_the_parallel_arrays_but_not_the_audit_copy(self, resolver, paper_text):
        from libs.repair.pipeline import repair_extracted_output
        output = self.output()
        counts = repair_extracted_output(output, doi="10.1/pipe", content_path=paper_text, mode="rules")
        assert counts == {"resolved": 1}
        entry = output["text_extraction"]["1_a"][0]["electrolyte"]
        assert entry["solvent"]["SMILES"] == ["COCCOCCOC"]
        assert entry["electrolyte_validation"]["original_electrolyte"]["Li_salt"]["SMILES"] == [None]

    def test_role_check_no_longer_quarantines_a_repaired_name(self, resolver, paper_text):
        from libs.formulations import apply_formulations
        from libs.repair.pipeline import repair_extracted_output
        before, after = self.output(), self.output()
        for output in (before, after):
            output["text_extraction"]["1_a"][0]["electrolyte"].pop("electrolyte_validation")
        apply_formulations(before)
        repair_extracted_output(after, doi="10.1/pipe", content_path=paper_text, mode="rules")
        apply_formulations(after)
        assert before["text_extraction"]["1_a"][0]["electrolyte"].get("electrolyte_validation")
        assert not after["text_extraction"]["1_a"][0]["electrolyte"].get("electrolyte_validation")
