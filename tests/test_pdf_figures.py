"""Figure/caption pairing in PDFs and recovery of symbol glyphs from PDF text."""

import io
import random
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from libs.crawling.wiley_download import (
    _CAPTION_START_RE, _find_captions, _page_text_blocks, extract_captions_from_pdf, extract_figures_from_pdf, locate_figures,
)
from libs.reader.pdf_glyphs import clean_pdf_text, glyph_overrides

RSC_PAPER = Path("openalex_LMB_pdf/10.1039_d6cc01108j/10.1039_d6cc01108j.pdf")


def _png(width=200, height=120, seed=0):
    """A colourful noise image, so nothing mistakes it for a flat logo."""
    rng = random.Random(seed)
    img = Image.new("RGB", (width, height))
    img.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256))
                 for _ in range(width * height)])
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _image(page, rect, seed, size=(200, 120)):
    page.insert_image(pymupdf.Rect(rect), stream=_png(*size, seed=seed), keep_proportion=False)


def _text(page, rect, text, size=8):
    assert page.insert_textbox(pymupdf.Rect(rect), text, fontsize=size) >= 0


BODY = ("This is body text that runs across the column and discusses results at "
        "length, as a paragraph of prose does, well past one hundred and fifty "
        "characters so that it reads as a paragraph.")


@pytest.fixture
def journal_pdf(tmp_path):
    """RSC-like layout: Fig. 1 on the title page, Fig. 2 mentioned before it appears."""
    doc = pymupdf.open()
    title = doc.new_page(width=595, height=780)
    _image(title, (40, 40, 140, 58), seed=9, size=(100, 18))   # logo
    _text(title, (40, 100, 290, 200), "As Fig. 2a shows, conductivity drops. " + BODY)
    _image(title, (300, 500, 540, 580), seed=1)
    _text(title, (300, 590, 540, 630), "Fig. 1 Molecular structures of the solvents.")

    page = doc.new_page(width=595, height=780)
    _image(page, (60, 50, 280, 300), seed=2)
    _text(page, (60, 310, 280, 350), "Fig. 2 Physicochemical properties. (a) Ionic conductivity.")
    _text(page, (60, 380, 280, 480), BODY)

    page = doc.new_page(width=595, height=780)
    _text(page, (60, 60, 280, 160), "Fig. 3a shows the leakage current. " + BODY)

    page = doc.new_page(width=595, height=780)
    _image(page, (60, 50, 280, 200), seed=3)
    _text(page, (60, 210, 280, 240), "Fig. 3 Oxidative stability.")
    _image(page, (60, 300, 280, 450), seed=4)
    _text(page, (60, 460, 280, 490), "Fig. 4 Battery cycling performance.")

    path = tmp_path / "paper.pdf"
    doc.save(path)
    return path


class TestFigureCaptionPairing:
    def test_each_figure_sits_on_its_own_captions_page(self, journal_pdf):
        figures = locate_figures(journal_pdf)
        assert [(f["num"], f["page"]) for f in figures] == [(1, 0), (2, 1), (3, 3), (4, 3)]
        assert all(f["region"] is not None for f in figures)

    def test_title_page_figure_is_kept_and_logo_is_not(self, journal_pdf):
        first = locate_figures(journal_pdf)[0]
        assert first["region"].contains(pymupdf.Rect(300, 500, 540, 580))
        assert not first["region"].intersects(pymupdf.Rect(40, 40, 140, 58))

    def test_two_figures_on_one_page_stay_apart(self, journal_pdf):
        third, fourth = locate_figures(journal_pdf)[2:]
        assert third["region"].y1 <= 210
        assert fourth["region"].y0 >= 240

    def test_images_are_named_by_caption_number(self, journal_pdf, tmp_path):
        out = tmp_path / "figs"
        paths = extract_figures_from_pdf(journal_pdf, out)
        assert [p.name for p in paths] == ["Figure1.png", "Figure2.png", "Figure3.png", "Figure4.png"]
        with Image.open(out / "Figure2.png") as img:     # the 220 x 250 pt figure, not a neighbour
            assert img.height > img.width

    def test_captions_match_figures(self, journal_pdf):
        captions = extract_captions_from_pdf(journal_pdf)
        assert [c["label"] for c in captions] == ["Figure 1", "Figure 2", "Figure 3", "Figure 4"]
        assert captions[1]["caption"].startswith("Physicochemical properties. (a) Ionic")

    def test_margin_caption_finds_the_figure_beside_it(self, tmp_path):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=780)
        _text(page, (51, 56, 150, 100), "Fig. 5 Ionic conductivity of various ions")
        _image(page, (312, 58, 544, 225), seed=5)
        path = tmp_path / "springer.pdf"
        doc.save(path)
        (figure,) = locate_figures(path)
        assert figure["region"].contains(pymupdf.Rect(312, 58, 544, 225))
        assert figure["region"].x0 >= 150


class TestCaptionStart:
    @pytest.mark.parametrize("text", [
        "Fig. 1 Molecular structure design",
        "Figure 2. Physicochemical properties",
        "FIGURE 3 | Oxidative stability",
        "Fig. 3   a Working mechanisms schematic",   # Springer
        "Fig. 2 a, b are the XRD patterns",
        "Fig. 4 (a) Coulombic efficiency",
        "Figure 5",
        "Fig. S14 SEM images",
        "Supplementary Fig. 1. Cycling performance",
    ])
    def test_captions(self, text):
        assert _CAPTION_START_RE.match(text)

    @pytest.mark.parametrize("text", [
        "Fig. 2a shows that increased fluorine content",
        "Fig. 2 shows the conductivity",
        "Fig. S14 shows the cycling results",
        "Figures 2 and 3 compare",
    ])
    def test_in_text_references(self, text):
        assert not _CAPTION_START_RE.match(text)


class TestPdfGlyphs:
    def test_symbol_font_differences_are_decoded(self):
        # 10.1039/d6cc01108j: /Differences [2 /C2 /C0 48 /zero]
        overrides = glyph_overrides("GKOMEB+AdvP4C4E74", None, [2, "C2", "C0", 48, "zero"])
        assert overrides == {2: "×", 3: "−", 48: "′"}

    def test_entity_fonts_use_their_base_encoding(self):
        assert glyph_overrides("GKOOBJ+AdvEls-ent4", "WinAnsiEncoding") == {111: "<"}
        assert glyph_overrides("GKOOBK+AdvEls-ent5", "WinAnsiEncoding")[49] == "°"

    def test_ordinary_fonts_are_left_alone(self):
        assert glyph_overrides("ABCDEF+Times-Roman", "WinAnsiEncoding") == {}

    def test_ligatures_and_line_break_hyphens(self):
        assert clean_pdf_text("Cou-\nlombic eﬃciencies") == "Coulombic efficiencies"
        assert clean_pdf_text("Li-\nNMC and 0.5-\n1.0 V") == "Li-\nNMC and 0.5-\n1.0 V"

    @pytest.mark.skipif(not RSC_PAPER.is_file(), reason="corpus PDF not available")
    def test_rsc_paper_text_keeps_its_units(self):
        from libs.reader.pdf import CDEPdfReader

        text = " ".join(p.text for p in CDEPdfReader.parsing(str(RSC_PAPER)))
        assert "0.053 mS cm−1" in text
        assert "(<0 °C)" in text
        assert "(cid:" not in text


def test_supplementary_figure_labels_do_not_collide(tmp_path):
    doc = pymupdf.open()
    for label in ['Figure 1', 'Figure S1', 'Supplementary Fig. 2']:
        page = doc.new_page(width=595, height=780)
        _image(page, (60, 50, 280, 200), seed=1)
        _text(page, (60, 210, 280, 240), label + '. Cycling capacity and efficiency.')
    pdf = tmp_path / 'si.pdf'
    doc.save(pdf)
    doc.close()
    output = tmp_path / 'images'
    figures = extract_figures_from_pdf(pdf, output)
    assert {p.name for p in figures} == {'Figure1.png', 'FigureS1.png', 'Figure2.png'}
    captions = extract_captions_from_pdf(pdf)
    assert {c['label'] for c in captions} == {'Figure 1', 'Figure S1', 'Figure 2'}
    assert any(c['original_label'] == 'Supplementary Fig. 2' for c in captions)


def _two_column_caption(tmp_path, second, *, body=10, second_rect=(306, 400, 562, 440)):
    """A full-width figure whose caption is set over two columns (Nature family)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=780)
    _image(page, (60, 50, 540, 380), seed=1)
    _text(page, (40, 400, 296, 440),
          "Fig. 6 | Cycling of pouch cells. a Photograph and table of the cells, based on "
          "the total mass and volume of the complete pouch cell, respectively.", size=7)
    _text(page, second_rect, second, size=7)
    _text(page, (40, 500, 296, 700), BODY * 2, size=body)
    _text(page, (306, 500, 562, 700), BODY * 2, size=body)
    path = tmp_path / "two_column.pdf"
    doc.save(path)
    return path


SECOND_COLUMN = ("The nominal capacity was 1.29 Ah. b Cycling performance of the stacked "
                 "cells at 25 C. Source data are provided.")


def test_caption_continues_in_the_next_column(tmp_path):
    path = _two_column_caption(tmp_path, SECOND_COLUMN)
    (caption,) = extract_captions_from_pdf(path)
    assert "respectively. The nominal capacity" in caption["caption"]
    assert caption["caption"].endswith("Source data are provided")
    (figure,) = locate_figures(path)
    assert figure["region"].width > 400 and figure["region"].y1 <= 401


@pytest.mark.parametrize("second, kwargs", [
    ("Fig. 7 | Another figure with a caption of its own beside the first one, also long.", {}),
    (SECOND_COLUMN, {"body": 7}),                              # prose in the caption's font
    (SECOND_COLUMN, {"second_rect": (306, 450, 562, 490)}),    # not level with the caption
    (SECOND_COLUMN, {"second_rect": (306, 400, 420, 470)}),    # not a column of equal width
])
def test_neighbouring_text_is_not_a_caption_continuation(tmp_path, second, kwargs):
    captions = extract_captions_from_pdf(_two_column_caption(tmp_path, second, **kwargs))
    caption = next(c for c in captions if c["label"] == "Figure 6")
    assert caption["caption"].endswith("respectively")


def _double_spaced(tmp_path, lines, *, pitch=27.6):
    """An SI page as Word prints it: every 12 pt line is a block of its own."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _image(page, (100, 60, 480, 240), seed=1)
    for i, line in enumerate(lines):
        if line:
            page.insert_text((54, 270 + i * pitch), line, fontsize=12)
    path = tmp_path / "si.pdf"
    doc.save(path)
    return extract_captions_from_pdf(path)[0]["caption"]


SI_LINES = ["Supplementary Figure 24. Electrochemical evaluation of HC||NVPOF full cells with NDPP",
            "electrolyte. (a) The initial GCD profile. (b) Cycling performance."]
SI_PROSE = ["The electrochemical stability of the full cells with the electrolyte was investigated at",
            "room temperature, and stable cycling performance was found."]


def test_double_spaced_caption_is_read_to_its_last_line(tmp_path):
    caption = _double_spaced(tmp_path, SI_LINES)
    assert caption.endswith("(b) Cycling performance")


@pytest.mark.parametrize("blank", [[], [""]])
def test_double_spaced_prose_stays_out_of_the_caption(tmp_path, blank):
    caption = _double_spaced(tmp_path, SI_LINES + blank + SI_PROSE)
    assert caption.endswith("(b) Cycling performance")


def test_short_double_spaced_caption_does_not_take_the_prose_below(tmp_path):
    caption = _double_spaced(tmp_path, ["Supplementary Figure 6. The FTIR spectra."] + SI_PROSE)
    assert caption == "The FTIR spectra"


def test_blank_line_in_the_caption_block_does_not_hide_its_next_line():
    """Word can put an empty line above the caption in the caption's own block."""
    def block(text, y0, x1, top=None):
        ink = pymupdf.Rect(54, y0, x1, y0 + 13)
        return {"text": text, "ink": ink, "size": 12.0,
                "rect": pymupdf.Rect(54, y0 if top is None else top, x1, y0 + 13)}

    first, second = SI_LINES
    captions = _find_captions(0, [block(" \n" + first, 249, 544, top=232), block(second, 272, 370)])
    assert captions[0]["text"].endswith("(b) Cycling performance")


# ── Small-capital M (Wiley's molar unit) ───────────────────────────────────

def _small_cap_pdf(path, glyph="/m.sc", extra=""):
    """"1.6 <small-cap M> Mg m": code 16 draws ``glyph``, which ToUnicode calls "m"."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((20, 50), "x", fontname="helv")
    font = page.get_fonts(full=True)[0][0]
    cmap = doc.get_new_xref()
    doc.update_object(cmap, "<<>>")
    codes = [(0x10, 0x6D)] + [(c, c) for c in b"1.6 Mgmx"]
    doc.update_stream(cmap, (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(codes)} beginbfchar\n" + "\n".join(f"<{a:02X}> <{b:04X}>" for a, b in codes)
        + "\nendbfchar endcmap CMapName currentdict /CMap defineresource pop end end").encode())
    doc.xref_set_key(font, "Encoding",
                     f"<</Type/Encoding/BaseEncoding/WinAnsiEncoding/Differences[16 {glyph}{extra}]>>")
    doc.xref_set_key(font, "ToUnicode", f"{cmap} 0 R")
    doc.update_stream(page.get_contents()[0], b"BT /helv 12 Tf 20 100 Td (1.6 \x10 Mg m) Tj ET")
    doc.save(path)
    doc.close()
    return path


class TestSmallCapMolar:
    def test_glyph_name_decides(self):
        assert glyph_overrides("ABCDEF+ScalaPro", "WinAnsiEncoding", [16, "m.sc", "nine.lf"]) == {16: "M"}
        assert glyph_overrides("ABCDEF+ScalaPro", "WinAnsiEncoding", [16, "m", "nine.lf"]) == {}

    def test_words_in_small_capitals_are_left_alone(self):
        assert glyph_overrides("ABCDEF+ScalaPro", None, [16, "m.sc", "e.sc", "t.sc"]) == {}

    def test_pymupdf_text(self, tmp_path):
        from libs.reader.pdf_glyphs import repair_molar_glyphs
        with pymupdf.open(_small_cap_pdf(tmp_path / "a.pdf")) as doc:
            assert repair_molar_glyphs(doc) == 1
            assert doc[0].get_text().strip() == "1.6 M Mg m"

    def test_pymupdf_leaves_a_real_small_m(self, tmp_path):
        from libs.reader.pdf_glyphs import repair_molar_glyphs
        with pymupdf.open(_small_cap_pdf(tmp_path / "a.pdf", glyph="/m")) as doc:
            assert repair_molar_glyphs(doc) == 0
            assert doc[0].get_text().strip() == "1.6 m Mg m"

    def test_pdfminer_text(self, tmp_path):
        from pdfminer.high_level import extract_text
        from libs.reader.pdf_glyphs import install_pdfminer_hook
        install_pdfminer_hook()
        assert extract_text(str(_small_cap_pdf(tmp_path / "a.pdf"))).strip() == "1.6 M Mg m"


# Lines as PyMuPDF reports them for paragraphs Word sets in Cambria Math: the
# box of a 9.5 pt line is 53 pt tall (NRE 10.26599/NRE.2027.9120310, page 7).
def _tall_line(text, baseline, x0=60, x1=557, size=9.5):
    return {"bbox": (x0, baseline - 29.6, x1, baseline + 23.4), "dir": (1.0, 0.0),
            "spans": [{"text": text, "size": size, "font": "CambriaMath", "origin": (x0, baseline),
                       "bbox": (x0, baseline - 29.6, x1, baseline + 23.4)}]}


class _FakePage:
    def __init__(self, *blocks):
        self.blocks = [{"type": 0, "lines": lines, "bbox": (
            min(l["bbox"][0] for l in lines), min(l["bbox"][1] for l in lines),
            max(l["bbox"][2] for l in lines), max(l["bbox"][3] for l in lines))} for lines in blocks]

    def get_text(self, kind):
        return {"blocks": self.blocks}


class TestTallMathFontLines:
    def test_the_caption_box_starts_at_its_letters(self):
        # The image above ends at 459; a caption box from 446 cut its axis labels.
        page = _FakePage([_tall_line("Fig. 1. Electrolyte properties.", 475, x1=300)])
        block = _page_text_blocks(page, {})[0]
        assert 463 < block["rect"].y0 < 467 and block["rect"].y1 < 480

    def test_a_caption_split_into_overlapping_blocks_is_joined(self):
        page = _FakePage([_tall_line("Fig 3. Composition of the SEI. Na was deposited at 0.5 mA", 700)],
                         [_tall_line("to a capacity of 4.0 mAh. XPS spectra of deposited Na.", 712, x1=300)])
        caption, = _find_captions(0, _page_text_blocks(page, {}))
        assert caption["text"].endswith("0.5 mA to a capacity of 4.0 mAh. XPS spectra of deposited Na")

    def test_column_text_merged_into_the_caption_block_is_cut_off(self):
        page = _FakePage([_tall_line("Fig. 1. Solvation structure. (a) Energy levels of", 475),
                          _tall_line("the solvents. (g) Raman spectra of the electrolytes and", 487),
                          _tall_line("their pure solvents.", 499, x1=265),
                          _tall_line("Raman spectra are consistent with the", 511, x1=298),
                          _tall_line("simulations. Free G4 shows two bands", 523, x1=299)])
        caption, = _find_captions(0, _page_text_blocks(page, {}))
        assert caption["text"].endswith("their pure solvents")

    def test_a_numbered_section_under_the_caption_is_not_joined(self):
        page = _FakePage([_tall_line("Fig 2. Compatibility with sodium metal.", 490)],
                         [_tall_line("3.3 Morphology of the SEI " + BODY, 502, x1=290)])
        caption, = _find_captions(0, _page_text_blocks(page, {}))
        assert caption["text"] == "Compatibility with sodium metal"

    def test_ordinary_lines_keep_their_boxes(self):
        line = {**_tall_line("Fig. 1. Text.", 475), "bbox": (60, 466, 300, 478)}
        assert _page_text_blocks(_FakePage([line]), {})[0]["rect"] == pymupdf.Rect(60, 466, 300, 478)


@pytest.mark.parametrize("pages, in_region", [(3, False), (1, True)])
def test_a_repeated_watermark_does_not_widen_the_figure(tmp_path, pages, in_region):
    """Type at one place on every page is a watermark; on one page it is a label."""
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((120, 250), "Just Accepted", fontsize=60)
        _image(page, (200, 260, 400, 400), seed=n)
        _text(page, (200, 410, 520, 440), f"Figure {n + 1}. Voltage curves of the cells.")
    doc.save(tmp_path / "w.pdf")
    region = locate_figures(tmp_path / "w.pdf")[0]["region"]
    assert (region.x0 < 150) is in_region


def _across_pages(tmp_path, first, following, *, following_rect=(60, 60, 540, 100), below=None, header=None):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _image(page, (60, 400, 540, 700), seed=1)
    _text(page, (60, 712, 542, 740), first, size=9)
    if below:
        _text(page, (60, 742, 300, 770), below, size=9)
    _text(doc.new_page(width=595, height=842), following_rect, following, size=9)
    if header:
        doc.new_page(width=595, height=842)
        for n in range(3):
            _text(doc[n], (60, 70, 540, 90), header, size=9)
    doc.save(tmp_path / "c.pdf")
    return locate_figures(tmp_path / "c.pdf")[0]["text"]


CUT = ("Fig 4. Electrochemical performance of the cells at high cut-off voltages. (a) Chronoamperometry "
       "and leakage curves of")
REST = ("sodium cells held at 4.5 V for 12 h. (b) Self-discharge in the ether electrolyte and in the fluorinated "
        "co-solvent electrolyte.")


class TestCaptionOverAPageBreak:
    def test_the_rest_is_read_from_the_next_page(self, tmp_path):
        assert _across_pages(tmp_path, CUT, REST).endswith("co-solvent electrolyte")

    def test_a_finished_caption_takes_nothing(self, tmp_path):
        text = _across_pages(tmp_path, CUT.replace(" curves of", " curves."), REST)
        assert "sodium cells" not in text

    def test_a_column_of_body_text_is_not_the_rest(self, tmp_path):
        text = _across_pages(tmp_path, CUT, "Body text. " + BODY, following_rect=(60, 60, 290, 200))
        assert "Body text" not in text

    def test_a_caption_with_text_below_it_has_ended(self, tmp_path):
        text = _across_pages(tmp_path, CUT, REST, below="Coin cells were cycled at 2 C.")
        assert "co-solvent electrolyte" not in text

    def test_the_next_figure_is_not_the_rest(self, tmp_path):
        text = _across_pages(tmp_path, CUT, "Fig. 5. " + REST)
        assert "co-solvent electrolyte" not in text

    def test_a_running_header_is_passed_over(self, tmp_path):
        text = _across_pages(tmp_path, CUT, REST, following_rect=(60, 110, 540, 150),
                             header="This is an accepted version, keep updated with the journal site for changes")
        assert "accepted version" not in text and text.endswith("co-solvent electrolyte")
