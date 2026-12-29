from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_structure_worker(monkeypatch):
    """Keep pipeline tests from starting the real mol2sm worker (TensorFlow, DECIMER).

    Tests of the structure step turn it back on and inject a fake worker.
    """
    monkeypatch.setenv("A_LIME_STRUCTURE_SMILES", "0")
    # Pipeline tests must never mutate the real chemical registry.
    monkeypatch.setenv("A_LIME_UPDATE_CHEMICAL_REGISTRY", "0")
    # Nor the real list of material names to review.
    monkeypatch.setenv("A_LIME_UPDATE_COMPONENT_REVIEW", "0")


@pytest.fixture(autouse=True)
def _offline_metadata(monkeypatch, tmp_path):
    """No publication-date lookups over the network, and no writes to data/alime.db."""
    monkeypatch.setenv("A_LIME_FETCH_METADATA", "0")
    monkeypatch.setenv("A_LIME_DB", str(tmp_path / "alime.db"))
    # Nor to the tracked data/paper_registry.csv.
    monkeypatch.setenv("A_LIME_PAPER_REGISTRY", str(tmp_path / "paper_registry.csv"))


@pytest.fixture(autouse=True)
def _no_smiles_repair(monkeypatch):
    """The SMILES repair step stays off unless a test turns it on (a .env may enable it)."""
    monkeypatch.setenv("A_LIME_REPAIR", "off")
    monkeypatch.setenv("A_LIME_NAME_RESOLUTIONS", str(Path(__file__).parent / ".no-such-resolutions.json"))


@pytest.fixture(autouse=True)
def _no_europepmc_fallback(monkeypatch):
    """Supplementary discovery's Europe PMC last resort finds nothing, so fake transports need no PMC routes.

    Tests of that adapter patch the real ``discover`` back in.
    """
    from libs.supplementary.adapters import europepmc
    monkeypatch.setattr(europepmc, "discover", lambda doi, transport: {
        "status": "unavailable", "assets": [], "observations": [], "truncated": False})


@pytest.fixture(autouse=True)
def _offline_manuscript_locations(monkeypatch):
    """Never query live OpenAlex from extraction tests; fallback tests override this."""
    monkeypatch.setattr("libs.crawling.manuscript.openalex_pdf_urls", lambda doi: [])
    monkeypatch.setattr("libs.crawling.manuscript.landing_page_pdf_urls", lambda doi: [])
