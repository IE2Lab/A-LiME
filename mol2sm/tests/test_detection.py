import numpy as np
import pytest
from PIL import Image

from csr2 import extract
from csr2.backends import Prediction
from csr2.detection import (
    MolDetDetector,
    decode,
    letterbox,
    model_path,
    suppress_duplicates,
    tile_boxes,
)


def test_letterbox_coordinate_roundtrip_and_color():
    image = Image.new("RGB", (800, 400), (255, 0, 0))
    tensor, ratio, left, top = letterbox(image)
    assert tensor.shape == (1, 3, 640, 640)
    assert tensor.dtype == np.float32
    assert tensor[0, :, 320, 320].tolist() == [1, 0, 0]
    # Known source box [100, 50, 300, 150] -> letterboxed cx,cy,w,h.
    output = np.array([[[200 * ratio + left], [100 * ratio + top],
                        [200 * ratio], [100 * ratio], [.9]]])
    records = decode(output, image.size, (ratio, left, top), offset=(20, 30))
    assert records[0]["box"] == pytest.approx([120, 80, 320, 180])


def test_tiles_cover_small_and_large_images():
    assert tile_boxes((300, 200)) == [(0, 0, 300, 200)]
    boxes = tile_boxes((1486, 1222))
    assert len(boxes) == 6
    covered = np.zeros((1222, 1486), dtype=bool)
    for x0, y0, x1, y1 in boxes:
        covered[y0:y1, x0:x1] = True
    assert covered.all()
    with pytest.raises(ValueError):
        tile_boxes((100, 100), 0)


def test_global_nms_retains_distinct_molecules():
    records = [{"box": [10, 10, 100, 100], "score": .9},
               {"box": [12, 12, 101, 101], "score": .8},
               {"box": [150, 10, 200, 100], "score": .85}]
    assert suppress_duplicates(records) == [records[0], records[2]]
    assert suppress_duplicates([]) == []


def test_model_checksum_and_missing_explicit_path(tmp_path):
    bad = tmp_path / "model.onnx"
    with pytest.raises(ValueError, match="does not exist"):
        model_path(bad)
    bad.write_bytes(b"not a valid model")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        model_path(bad)


def test_auto_roi_provenance_and_recognition(tmp_path):
    class Detector:
        name = "test-detector"

        def __init__(self):
            self.metadata = {"threshold": .5}

        def detect(self, image):
            assert image.size == (100, 100)
            return [{"box": [0., 10.5, 40.2, 50.], "score": .93,
                     "tile": [0, 0, 100, 100], "touches_source_edge": True}]

    class Recognizer:
        name = "test-recognizer"

        def predict(self, image):
            assert Image.open(image).size == (75, 76)
            return Prediction("CO", .99, [("C", .99)] * 301)

    source = tmp_path / "figure.png"
    Image.new("RGB", (200, 100), "white").save(source)
    result = extract(source, tmp_path / "out", mode="auto", region=[.5, 0, 1, 1],
                     detector=Detector(), recognizer=Recognizer(), crop_margin=2)
    r = result["results"][0]
    assert r["box_pixels"] == [100, 8, 143, 52]
    assert r["detection"]["box"] == [100., 10.5, 140.2, 50.]
    assert r["detection"]["tile"] == [100, 0, 200, 100]
    assert r["detector_confidence"] == .93
    assert r["confidence"] == .99
    assert r["canonical_smiles"] == "CO"
    assert "detection_touches_source_or_roi_edge" in r["warnings"]
    assert "possible_decoder_length_limit" in r["warnings"]
    assert result["detector"]["crop_margin"] == 2


def test_empty_detection_skips_recognizer_initialization(tmp_path, monkeypatch):
    class Detector:
        name = "test-detector"

        def __init__(self):
            self.metadata = {}

        def detect(self, image):
            return []

    def fail():
        pytest.fail("empty detection should not initialize DECIMER")

    monkeypatch.setattr("csr2.pipeline.DecimerRecognizer", fail)
    source = tmp_path / "blank.png"
    Image.new("RGB", (100, 100), "white").save(source)
    result = extract(source, tmp_path / "out", mode="auto", detector=Detector())
    assert result["results"] == []
    assert result["backend"] == "none"


def test_internal_tile_seam_rejected_but_source_edge_retained():
    class Session:
        def run(self, names, inputs):
            # Both tiles have size 768x200. A box against each tile's left edge.
            _, ratio, left, top = letterbox(Image.new("RGB", (768, 200)))
            return [np.array([[[20 * ratio + left], [30 * ratio + top],
                               [40 * ratio], [40 * ratio], [.9]]])]

    detector = MolDetDetector.__new__(MolDetDetector)
    detector.session = Session()
    detector.threshold, detector.tile_size, detector.tiled = .5, 768, True
    detector.metadata = {}
    records = detector.detect(Image.new("RGB", (1000, 200)))
    assert len(records) == 1
    assert records[0]["box"] == pytest.approx([0, 10, 40, 50])
    assert records[0]["touches_source_edge"]
    assert detector.metadata["tiles_run"] == 2


def test_failed_download_not_cached(tmp_path, monkeypatch):
    import io

    monkeypatch.setenv("CSR2_MODEL_CACHE", str(tmp_path))
    monkeypatch.setattr("csr2.detection.urlopen", lambda *args, **kwargs: io.BytesIO(b"bad weights"))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        model_path()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("threshold", [0, 1, float("nan")])
def test_invalid_threshold_before_model_load(threshold):
    with pytest.raises(ValueError, match="threshold"):
        MolDetDetector(threshold=threshold)
