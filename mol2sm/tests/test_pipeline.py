import json

import pytest
from PIL import Image, ImageDraw
from rdkit import Chem

from csr2 import extract
from csr2.backends import Prediction
from csr2.chemistry import validate
from csr2.cli import main
from csr2.imaging import candidate_boxes, load_image, pixel_box


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "test.png"
    image = Image.new("RGB", (400, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.line([(20, 80), (60, 60), (100, 80)], fill="black", width=3)
    draw.line([(260, 80), (300, 60), (340, 80)], fill="black", width=3)
    image.save(path)
    return path


class SequenceRecognizer:
    name = "test-double"

    def __init__(self, values):
        self.values = iter(values)

    def predict(self, image):
        assert image.is_file()
        value = next(self.values)
        if isinstance(value, Exception):
            raise value
        return Prediction(value, 0.7)


def manifest():
    return {
        "schema_version": 1,
        "units": "normalized",
        "regions": [
            {"label": "<script>bad</script>", "box": [0, 0, 0.5, 1]},
            {"label": "B", "box": [0.5, 0, 1, 1]},
        ],
    }


def test_outputs_and_stereochemistry(source, tmp_path):
    output = tmp_path / "out"
    result = extract(
        source,
        output,
        regions=manifest(),
        recognizer=SequenceRecognizer(["F/C=C/F", "C[C@H](O)Cl"]),
    )
    assert all(r["valid"] and r["needs_review"] for r in result["results"])
    assert result["results"][0]["canonical_smiles"] == "F/C=C/F"
    assert "@" in result["results"][1]["canonical_smiles"]
    assert result["results"][0]["warnings"] == ["low_token_confidence"]
    assert len(list(Chem.SDMolSupplier(str(output / "structures.sdf")))) == 2
    assert len(result["source_sha256"]) == 64
    assert json.loads((output / "results.json").read_text())["backend"] == "test-double"
    assert "<script>bad</script>" not in (output / "review.html").read_text()
    assert "&lt;script&gt;" in (output / "review.html").read_text()
    assert len(list((output / "crops").glob("*.png"))) == 2


def test_invalid_and_error_are_retained(source, tmp_path):
    result = extract(
        source,
        tmp_path / "out",
        regions=manifest(),
        recognizer=SequenceRecognizer(["C1CC", RuntimeError("failed")]),
    )
    assert [r["status"] for r in result["results"]] == ["invalid", "error"]
    assert result["results"][0]["raw_smiles"] == "C1CC"
    assert result["results"][1]["error"] == "RuntimeError: failed"


@pytest.mark.parametrize(
    "smiles,warning",
    [
        ("*CC", "wildcard_or_unresolved_group"),
        ("[Na+].[Cl-]", "multiple_fragments"),
        ("[CH3]", "radical_atoms"),
    ],
)
def test_validation_warnings(smiles, warning):
    mol, result = validate(smiles)
    assert mol is not None and result["valid"]
    assert warning in result["warnings"]


@pytest.mark.parametrize(
    "smiles,total,fragments",
    [("CCO", 0, [0]), ("[Li+].[N-](S(=O)(=O)F)S(=O)(=O)F", 0, [1, -1]),
     ("CC[n+]1ccn(C)c1", 1, [1]), ("[Zn+2].[Cl-].[Cl-]", 0, [2, -1, -1])],
)
def test_validation_reports_charges(smiles, total, fragments):
    _, result = validate(smiles)
    assert result["formal_charge"] == total
    assert sorted(result["fragment_charges"]) == sorted(fragments)


@pytest.mark.parametrize("smiles", ["", "   ", "C1CC", "not smiles"])
def test_bad_smiles(smiles):
    assert validate(smiles)[0] is None


@pytest.mark.parametrize(
    "box", [[-0.1, 0, 1, 1], [0, 0, 2, 1], [1, 0, 0, 1], [0, 0, float("nan"), 1], [0, 0, 0, 1]]
)
def test_bad_box(box):
    with pytest.raises(ValueError):
        pixel_box(box, (100, 100))


def test_box_scaling():
    assert pixel_box([0.1, 0.2, 0.9, 0.8], (100, 200)) == (10, 40, 90, 160)
    assert pixel_box([1, 2, 9, 8], (100, 200), "pixels") == (1, 2, 9, 8)


def test_auto_and_blank(source):
    assert len(candidate_boxes(load_image(source))) == 2
    assert candidate_boxes(Image.new("RGB", (100, 100), "white")) == []


def test_no_backend_and_overwrite_protection(source, tmp_path):
    out = tmp_path / "out"
    result = extract(source, out, backend="none")
    assert result["results"][0]["status"] == "not_run"
    assert result["results"][0]["valid"] is None
    with pytest.raises(ValueError, match="not empty"):
        extract(source, out, backend="none")


def test_roi_coordinates(source, tmp_path):
    result = extract(source, tmp_path / "out", region=[0.5, 0, 1, 1], mode="heuristic", backend="none")
    assert len(result["results"]) == 1
    assert result["results"][0]["box_pixels"][0] > 200


def test_transparency(tmp_path):
    path = tmp_path / "transparent.png"
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(path)
    assert load_image(path).getpixel((0, 0)) == (255, 255, 255)


def test_cli(source, tmp_path):
    assert main([str(source), "--backend", "none", "--output", str(tmp_path / "out")]) == 0


def test_pdf_page_selection(tmp_path):
    pdf = tmp_path / "test.pdf"
    Image.new("RGB", (100, 150), "white").save(
        pdf, save_all=True, append_images=[Image.new("RGB", (100, 150), "black")], resolution=72
    )
    assert load_image(pdf, page=2, dpi=144).size == (200, 300)
    assert load_image(pdf, page=2, dpi=144).getpixel((50, 50)) == (0, 0, 0)
    with pytest.raises(ValueError, match="page"):
        load_image(pdf, page=3)


def test_manifest_invalid(source, tmp_path):
    with pytest.raises(ValueError, match="schema_version"):
        extract(source, tmp_path / "out", regions={"regions": []}, backend="none")
    with pytest.raises(ValueError, match="cannot be combined"):
        extract(source, tmp_path / "out", regions=manifest(), mode="auto", backend="none")


def test_annotation_masks_preserve_original(source, tmp_path):
    regions = manifest()
    regions["regions"][0]["exclude_polygons"] = [[[0, 0], [0.5, 0], [0.5, 1], [0, 1]]]
    output = tmp_path / "out"
    report = extract(source, output, regions=regions, backend="none")
    record = report["results"][0]
    assert (output / record["original_crop"]).is_file()
    assert Image.open(output / record["crop"]).convert("L").getextrema() == (255, 255)
    assert Image.open(output / record["original_crop"]).convert("L").getextrema()[0] == 0
    assert "Inspect unmodified crop" in (output / "review.html").read_text()


@pytest.mark.parametrize("regions", [[], "bad", {"schema_version": 1, "regions": ["bad"]}])
def test_manifest_wrong_types(source, tmp_path, regions):
    with pytest.raises(ValueError, match="manifest"):
        extract(source, tmp_path / "out", regions=regions, backend="none")


@pytest.mark.parametrize("page", [0, 1.5, True])
def test_page_type(source, page):
    with pytest.raises(ValueError, match="page"):
        load_image(source, page=page)


def test_prepare_crop_editor(source, tmp_path):
    from csr2.prepare import prepare

    output = tmp_path / "editor"
    path = prepare(source, output)
    assert path.is_file()
    assert (output / "source.png").is_file()
    assert "/* CONFIG */" not in path.read_text()
    assert '"width": 400' in path.read_text()
    with pytest.raises(ValueError, match="empty"):
        prepare(source, output)


def test_black_ink_cleanup_is_opt_in(source, tmp_path):
    from csr2.imaging import black_ink_only

    image = Image.new("RGB", (2, 1), "black")
    image.putpixel((1, 0), (255, 0, 0))
    cleaned = black_ink_only(image)
    assert cleaned.getpixel((0, 0)) == (0, 0, 0)
    assert cleaned.getpixel((1, 0)) == (255, 255, 255)
    result = extract(source, tmp_path / "out", backend="none")
    assert "remove_colored_ink" not in result["results"][0]
