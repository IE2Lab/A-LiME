import pytest


@pytest.fixture(autouse=True)
def _no_structure_worker(monkeypatch):
    """Keep pipeline tests from starting the real mol2sm worker (TensorFlow, DECIMER).

    Tests of the structure step turn it back on and inject a fake worker.
    """
    monkeypatch.setenv("A_LIME_STRUCTURE_SMILES", "0")
