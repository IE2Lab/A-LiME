import json
import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

from csr2.backends import Prediction
from csr2.worker import Worker


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "figure.png"
    image = Image.new("RGB", (200, 120), "white")
    ImageDraw.Draw(image).line([(20, 80), (60, 40), (100, 80)], fill="black", width=3)
    image.save(path)
    return path


class FixedRecognizer:
    name = "test-double"

    def predict(self, image):
        return Prediction("CCO", 0.9)


def test_worker_reuses_recognizer_across_requests(source, tmp_path):
    worker = Worker()
    worker.recognizer = FixedRecognizer()
    for n in range(2):
        response = worker.handle({"op": "extract", "source": str(source),
                                  "output": str(tmp_path / f"run{n}"), "mode": "single"})
        [result] = response["report"]["results"]
        assert result["canonical_smiles"] == "CCO"
        assert response["report"]["backend"] == "test-double"


def test_worker_rejects_unknown_options(source, tmp_path):
    with pytest.raises(ValueError, match="unknown extract option"):
        Worker().handle({"op": "extract", "source": str(source), "output": str(tmp_path / "o"),
                         "mode": "single", "labels": ["x"]})


def test_worker_protocol_keeps_stdout_clean(source, tmp_path):
    requests = [
        {"id": 1, "op": "ping"},
        {"id": 2, "op": "extract", "source": str(source), "output": str(tmp_path / "run"),
         "mode": "single", "backend": "none"},
        {"id": 3, "op": "nonsense"},
        {"id": 4, "op": "shutdown"},
    ]
    completed = subprocess.run(
        [sys.executable, "-m", "csr2.worker"],
        input="".join(json.dumps(r) + "\n" for r in requests),
        capture_output=True, text=True, timeout=120, check=True,
    )
    responses = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [r["id"] for r in responses] == [1, 2, 3, 4]
    assert responses[0]["ok"] and "rdkit" in responses[0]["versions"]
    assert responses[1]["ok"] and responses[1]["report"]["results"][0]["status"] == "not_run"
    assert not responses[2]["ok"] and "unknown op" in responses[2]["error"]
    assert responses[3] == {"id": 4, "ok": True}
