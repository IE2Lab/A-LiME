"""Locating the panels of a composite figure and reading them one by one."""

from unittest.mock import patch

import pytest
from PIL import Image, ImageDraw

from libs.figure import panels as P
from libs.figure import vlm_digitizer as V

np = pytest.importorskip("numpy")


@pytest.mark.parametrize("caption, expected", [
    ("Cycling. a Voltage profiles. b Cycle stability. c, d CV (c) and Tafel (d) curves. e Profiles.", "abcde"),
    ("Results. (A) Rate. (B) Cycling.", "ab"),
    ("Cells. a Photograph. b Cycling. 1 C corresponds to 204 mA g-1.", "ab"),
    ("Results of RH. a) Solvation energies. b) LUMO levels.", "ab"),
    ("Cycling of a cell.", "a"),
    ("", ""), (None, ""),
])
def test_caption_letters(caption, expected):
    assert "".join(P.caption_letters(caption)) == expected


def composite(width=1000, height=800):
    """2 x 2 panels of framed axes with a y-title left and an x-title below."""
    img = Image.new("L", (width, height), 255)
    d = ImageDraw.Draw(img)
    labels = {}
    for letter, (x, y) in {"a": (0, 0), "b": (500, 0), "c": (0, 400), "d": (500, 400)}.items():
        labels[letter] = (x + 6, y + 10, x + 22, y + 30)
        d.rectangle(labels[letter], fill=0)
        d.rectangle((x + 30, y + 80, x + 44, y + 260), fill=90)      # y-axis title
        d.rectangle((x + 80, y + 20, x + 460, y + 330), outline=0, width=2)
        d.line((x + 82, y + 300, x + 458, y + 40), fill=0, width=2)
        d.rectangle((x + 200, y + 350, x + 330, y + 372), fill=90)   # x-axis title
    return img, labels


def inside(box, region):
    return region[0] <= box[0] and region[1] <= box[1] and region[2] >= box[2] and region[3] >= box[3]


def test_split_keeps_each_panel_whole():
    img, labels = composite()
    regions = P.split_panels(np.array(img), labels)
    assert len(set(regions.values())) == 4
    for letter, (x, y) in {"a": (0, 0), "b": (500, 0), "c": (0, 400), "d": (500, 400)}.items():
        assert inside((x + 6, y + 10, x + 462, y + 372), regions[letter])
        x0, y0, x1, y1 = regions[letter]
        assert (x1 - x0) * (y1 - y0) < 0.4 * 1000 * 800


def test_x_title_level_with_the_next_label_is_kept():
    img, labels = composite()
    d = ImageDraw.Draw(img)
    d.rectangle((200, 350, 330, 372), fill=255)
    d.rectangle((200, 402, 330, 424), fill=90)     # a's title, beside label c
    d.rectangle((80, 420, 460, 730), fill=255)
    d.rectangle((80, 440, 460, 730), outline=0, width=2)
    regions = P.split_panels(np.array(img), {k: labels[k] for k in "abcd"})
    assert inside((200, 402, 330, 424), regions["a"])


def test_missed_label_enlarges_the_region_and_never_splits_a_panel():
    img, labels = composite()
    del labels["c"]
    regions = P.split_panels(np.array(img), labels)
    assert any(inside((30, 420, 460, 772), r) for r in regions.values())   # c, whole
    assert inside((6, 10, 462, 372), regions["a"])
    assert inside((506, 410, 962, 772), regions["d"])


def test_no_empty_strip_means_no_cut():
    img, labels = composite()
    ImageDraw.Draw(img).line((0, 0, 999, 799), fill=0, width=3)
    ImageDraw.Draw(img).line((999, 0, 0, 799), fill=0, width=3)
    regions = P.split_panels(np.array(img), labels)
    assert set(regions.values()) == {(0, 0, 1000, 800)}


def test_labels_must_share_a_style_and_read_in_order():
    a, b = (0, 0, 20, 20), (500, 0, 520, 28)
    assert P._consistent({"a": [a], "b": [b]}, ["a", "b"]) == {"a": a, "b": b}
    # A "b" before the "a", or a much larger one, is a word of the plot.
    assert P._consistent({"a": [b], "b": [a]}, ["a", "b"]) != {"a": b, "b": a}
    assert "b" not in P._consistent({"a": [a], "b": [(500, 0, 560, 80)]}, ["a", "b"])
    # Two marks that fit equally well are ambiguous.
    assert P._consistent({"a": [a], "b": [b, (700, 0, 720, 28)]}, ["a", "b"]) == {"a": a}


def test_missing_tesseract_locates_nothing(tmp_path, monkeypatch):
    img, _ = composite()
    img.save(tmp_path / "Figure1.png")

    def broken(*args):
        raise RuntimeError("tesseract is not installed")

    monkeypatch.setattr(P, "_read_letter", broken)
    assert P.locate_panels(tmp_path / "Figure1.png", "a One. b Two.", ["a"]) == {}


def reply(panel, salt="LiPF6", n=1):
    return {"shared": {"electrolyte": {"salts": [{"name": salt, "concentration": 1, "unit": "M"}]},
                       "conditions": {"temperature": {"value": 25, "unit": "\u00b0C"}}},
            "panels": {panel: {"y_label": "Capacity", "y_unit": "mAh/g", "x_label": "Cycle"}},
            "series": [{"label": f"s{i}", "panel": panel, "data_points": [{"x": 1, "y": 5}]} for i in range(n)],
            "warnings": []}


def digitize(tmp_path, replies, regions, wanted):
    image = tmp_path / "Figure5.png"
    Image.new("RGB", (400, 400), "white").save(image)
    calls, sizes = [], []
    encode = V.encode_image_b64

    def fake_call(model, prompt, b64, mime_type="", label="", ollama_options=None):
        calls.append(prompt)
        out = replies[len(calls) - 1]
        return out if out is None else V.json.dumps(out)

    def spy(*args, **kwargs):
        sizes.append(kwargs.get("region"))
        return encode(*args, **kwargs)

    with patch.object(V, "call_vlm", side_effect=fake_call), patch.object(V, "_annotate_smiles"), \
         patch.object(V, "encode_image_b64", side_effect=spy), \
         patch.object(P, "locate_panels", return_value=regions):
        result = V.digitize_figure_vlm(image, tmp_path / "out", vlm_model="ollama/x:1", caption_text="a x. b y.",
                                       target_panels=wanted, recover_right_axis=False)
    return result, calls, sizes


def test_each_located_panel_gets_its_own_call(tmp_path):
    box_b, box_d = (0, 0, 200, 200), (200, 0, 400, 200)
    result, calls, sizes = digitize(tmp_path, [reply("main"), reply("d", "LiBF4"), reply("f")],
                                    {"b": box_b, "d": box_d}, ["b", "d", "f"])
    assert sizes == [box_b, box_d, None]
    assert "crop of the figure" in calls[0] and "ONLY panel(s) b." in calls[0]
    assert "crop of the figure" not in calls[2] and "ONLY panel(s) f." in calls[2]
    assert [s["panel"] for s in result["series"]] == ["b", "d", "f"]
    assert set(result["panels"]) == {"b", "d", "f"}
    assert result["panel_regions"] == {"b": list(box_b), "d": list(box_d)}
    # Crops disagree on the salt: each series keeps its own, shared has none.
    assert [s["electrolyte"]["salts"][0]["name"] for s in result["series"]] == ["LiPF6", "LiBF4", "LiPF6"]
    assert result["shared"]["electrolyte"]["salts"] == []
    assert all("salts" not in s["inherited"] for s in result["series"])
    assert result["shared"]["conditions"]["temperature"]["value"] == 25
    assert all("temperature" in s["inherited"] for s in result["series"])


def test_panels_in_one_region_share_a_call(tmp_path):
    box = (0, 0, 200, 400)
    result, calls, _ = digitize(tmp_path, [reply("a")], {"a": box, "b": box}, ["a", "b"])
    assert len(calls) == 1 and "ONLY panel(s) a, b." in calls[0]


def test_failed_panel_does_not_lose_the_others(tmp_path):
    result, _, _ = digitize(tmp_path, [None, reply("d")], {"b": (0, 0, 9, 9), "d": (9, 0, 18, 9)}, ["b", "d"])
    assert [s["panel"] for s in result["series"]] == ["d"]
    assert any("Panel(s) b could not be read" in w for w in result["warnings"])


def test_cropping_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("A_LIME_PANEL_CROP", "off")
    _, calls, sizes = digitize(tmp_path, [reply("b")], {"b": (0, 0, 9, 9)}, ["b"])
    assert sizes == [None] and len(calls) == 1


def test_small_crops_are_enlarged_and_whole_figures_are_not(tmp_path):
    import base64
    import io

    image = tmp_path / "f.png"
    Image.new("RGB", (900, 700), "white").save(image)

    def size(**kwargs):
        data, _ = V.encode_image_b64(image, **kwargs)
        return Image.open(io.BytesIO(base64.b64decode(data))).size

    assert size() == (900, 700)
    assert size(region=(0, 0, 300, 200)) == (600, 400)
    assert size(region=(0, 0, 900, 100)) == (1600, 177)
