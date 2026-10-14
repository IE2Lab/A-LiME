from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_structure_worker(monkeypatch):
    """Keep pipeline tests from starting the real mol2sm worker (TensorFlow, DECIMER).

    Tests of the structure step turn it back on and inject a fake worker.
    """
    monkeypatch.setenv("A_LIME_STRUCTURE_SMILES", "0")


@pytest.fixture(autouse=True)
def _offline_metadata(monkeypatch, tmp_path):
    """No publication-date lookups over the network, and no writes to data/alime.db."""
    monkeypatch.setenv("A_LIME_FETCH_METADATA", "0")
    monkeypatch.setenv("A_LIME_DB", str(tmp_path / "alime.db"))


@pytest.fixture(autouse=True)
def _no_smiles_repair(monkeypatch):
    """The SMILES repair step stays off unless a test turns it on (a .env may enable it)."""
    monkeypatch.setenv("A_LIME_REPAIR", "off")
    monkeypatch.setenv("A_LIME_NAME_RESOLUTIONS", str(Path(__file__).parent / ".no-such-resolutions.json"))
