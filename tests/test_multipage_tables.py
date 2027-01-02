"""Tables printed over several PDF pages are located, stitched and read whole.

Supplementary tables of solvent data run for pages: a caption and header on
the first page, then page after page of rows with no new caption. The
locator used to stop at the bottom of the first page, so a 150-row table
produced its first 32 rows. These tests build such a PDF and pin both the
location (which pages, which header) and the reading (one model call per
page, rows merged in page order).
"""

import json

import pytest

from libs.table import miner
from libs.table.extract import TableSource, _caption_match, _number_from_label, _sort_key, tables_from_pdf

pymupdf = pytest.importorskip("pymupdf")

A4 = (595, 842)
ROW_PITCH = 18


def _row(page, y, name, values):
    page.insert_text((150, y), name, fontsize=9)
    for x, value in zip((280, 370, 455), values):
        page.insert_text((x, y), value, fontsize=9)


def _page_number(page, n):
    page.insert_text((290, 790), str(n), fontsize=9)


def _build(path, rows_per_page=(36, 40, 10), opens_with=None):
    """Table 1 over ``len(rows_per_page)`` pages, prose, then a one-page Table 2."""
    doc = pymupdf.open()
    n = 0
    for index, count in enumerate(rows_per_page):
        page = doc.new_page(width=A4[0], height=A4[1])
        _page_number(page, index + 1)
        y = 80
        if index == 0:
            page.insert_text((90, y), "Supplementary Table 1. Raw data of solvent indexes.",
                             fontsize=11)
            page.insert_text((150, y + 40), "Solvents", fontsize=9)
            for x, head in zip((282, 372, 457), ("Ia", "Id", "CN")):
                page.insert_text((x, y + 40), head, fontsize=9)
            y += 70
        elif opens_with:
            page.insert_text((90, y), opens_with, fontsize=12)
            y += 40
        for _ in range(count):
            n += 1
            _row(page, y, f"S{n:03d}", (f"0.{n % 90 + 10}", f"1.{n % 90 + 10}", f"2.{n % 90 + 10}"))
            y += ROW_PITCH
        if index == len(rows_per_page) - 1:
            text = ("The parameters above were computed for every solvent with the same "
                    "settings, and the trends are discussed in the main text of the article "
                    "together with the electrolyte measurements that motivated the study.")
            page.insert_textbox(pymupdf.Rect(90, y + 40, 505, y + 140), text, fontsize=10)
    page = doc.new_page(width=A4[0], height=A4[1])
    _page_number(page, len(rows_per_page) + 1)
    page.insert_text((90, 80), "Supplementary Table 2. Physical properties.", fontsize=11)
    page.insert_text((150, 120), "Electrolyte", fontsize=9)
    page.insert_text((282, 120), "Conductivity", fontsize=9)
    for k in range(4):
        _row(page, 150 + k * ROW_PITCH, f"E{k}", (f"{k + 1}.5", "", ""))
    text = ("These electrolytes were prepared in an argon-filled glove box and stirred "
            "overnight before every measurement reported in the main text of the article.")
    page.insert_textbox(pymupdf.Rect(90, 260, 505, 360), text, fontsize=10)
    doc.save(str(path))
    doc.close()
    return n


@pytest.fixture
def multipage(tmp_path):
    pdf = tmp_path / "si.pdf"
    n_rows = _build(pdf)
    tables = {t.number: t for t in tables_from_pdf(pdf, tmp_path / "tables", dpi=72)}
    return tables, n_rows


class TestContinuationPages:
    def test_rows_running_onto_later_pages_belong_to_the_table(self, multipage):
        tables, _ = multipage
        assert tables["1"].pages == [1, 2, 3]
        assert [p.name for p in tables["1"].images] == [
            "Table1_p1.png", "Table1_p2.png", "Table1_p3.png"]
        assert all(p.exists() for p in tables["1"].images)

    def test_a_table_that_ends_on_its_page_has_no_continuation(self, multipage):
        tables, _ = multipage
        assert tables["2"].continuation_images == []
        assert tables["2"].images == [tables["2"].image_path]
        assert "pages" not in tables["2"].provenance()

    def test_continuation_pages_carry_the_first_pages_header(self, multipage):
        from PIL import Image
        tables, _ = multipage
        # Page 2 holds 40 rows (from y=80); with the caption and header band
        # stitched on top its image is taller than the rows alone.
        with Image.open(tables["1"].images[1]) as img:
            rows_alone = 40 * ROW_PITCH
            assert img.height > rows_alone + 40         # dpi=72: 1 px per point
            # ...but the band stops above the first data row: it is not the
            # whole first page.
            assert img.height < rows_alone + 120

    def test_provenance_lists_every_page(self, multipage):
        tables, _ = multipage
        provenance = tables["1"].provenance()
        assert provenance["page"] == 1
        assert provenance["pages"] == [1, 2, 3]
        assert provenance["images"][-1] == "Table1_p3.png"

    def test_the_page_number_is_not_table_content(self, multipage):
        tables, _ = multipage
        assert tables["1"].warnings == []
        assert tables["1"].footnotes == ""

    @pytest.mark.parametrize("opening", ["3 Results of the second study", "References",
                                         "Supplementary Note 2: Solvent screening"])
    def test_a_page_opening_a_new_section_is_not_a_continuation(self, tmp_path, opening):
        pdf = tmp_path / "si.pdf"
        _build(pdf, opens_with=opening)
        tables = {t.number: t for t in tables_from_pdf(pdf, tmp_path / "tables", dpi=72)}
        assert tables["1"].continuation_images == []


# ── Reading a multi-page table ─────────────────────────────────────────────

def _answer(names):
    return json.dumps({"shared": {}, "warnings": [], "rows": [
        {"label": name, "subject": {"type": "chemical_substance", "name": name},
         "measurements": [{"property_fom": "other", "property_as_stated": "CN",
                           "value": 1.0, "unit": None, "value_as_stated": "1.00"}]}
        for name in names]})


@pytest.fixture
def three_pages(tmp_path):
    images = []
    for k in range(3):
        path = tmp_path / f"Table1_p{k + 10}.png"
        pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), 0).save(str(path))
        images.append(path)
    return TableSource(number="1", label="Supplementary Table 1", caption="c",
                       image_path=images[0], page=10, kind="pdf",
                       continuation_images=images[1:], pages=[10, 11, 12])


class TestReadingPageByPage:
    def test_one_call_per_page_and_rows_merged_in_order(self, three_pages, monkeypatch):
        prompts = []
        answers = iter([_answer(["A", "B"]), _answer(["C"]), _answer(["D", "E"])])

        def fake_vlm(model, prompt, b64, mime_type=None, label=""):
            prompts.append(prompt)
            return next(answers)

        monkeypatch.setattr(miner, "call_vlm", fake_vlm)
        monkeypatch.setattr(miner, "annotate_smiles", lambda *a, **k: None)
        result = miner.mine_table(three_pages, vlm_model="openai/gpt-4o")
        assert [r["label"] for r in result["rows"]] == ["A", "B", "C", "D", "E"]
        assert [r["row_index"] for r in result["rows"]] == [0, 1, 2, 3, 4]
        assert [r["page"] for r in result["rows"]] == [10, 10, 11, 12, 12]
        assert len(prompts) == 3
        assert "page 1 of 3" in prompts[0]
        assert "page 3 of 3" in prompts[2] and "grey rule" in prompts[2]
        assert result["source"]["pages"] == [10, 11, 12]

    def test_no_records_on_the_first_page_skips_the_rest(self, three_pages, monkeypatch):
        calls = []

        def fake_vlm(model, prompt, b64, mime_type=None, label=""):
            calls.append(label)
            return json.dumps({"shared": {}, "rows": [],
                               "warnings": ["No measured quantities in this table"]})

        monkeypatch.setattr(miner, "call_vlm", fake_vlm)
        result = miner.mine_table(three_pages, vlm_model="openai/gpt-4o")
        assert result["rows"] == [] and len(calls) == 1

    def test_an_unreadable_later_page_keeps_the_others(self, three_pages, monkeypatch):
        answers = iter([_answer(["A"]), None, None, _answer(["D"])])
        monkeypatch.setattr(miner, "call_vlm", lambda *a, **k: next(answers))
        monkeypatch.setattr(miner, "annotate_smiles", lambda *a, **k: None)
        monkeypatch.setattr(miner, "report_issue", lambda *a, **k: None)
        result = miner.mine_table(three_pages, vlm_model="openai/gpt-4o", retries=1)
        assert [r["label"] for r in result["rows"]] == ["A", "D"]
        assert any("Page 11" in w for w in result["warnings"])

    def test_a_single_page_table_is_still_one_complete_table(self, tmp_path, monkeypatch):
        path = tmp_path / "Table2_p4.png"
        pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), 0).save(str(path))
        prompts = []
        monkeypatch.setattr(miner, "call_vlm",
                            lambda m, p, *a, **k: prompts.append(p) or _answer(["X"]))
        monkeypatch.setattr(miner, "annotate_smiles", lambda *a, **k: None)
        table = TableSource(number="2", label="Table 2", image_path=path, page=4, kind="pdf")
        result = miner.mine_table(table, vlm_model="openai/gpt-4o")
        assert "page" not in result["rows"][0]
        assert "one complete table" in prompts[0]


# ── Tables of phrases, journal footers and "Continued." captions ──────────

PHRASES = ("Soak Mg electrodes in the solution", "No evidence of solvent reduction at the surface")


def _phrase_table(path, rows=(30, 4), continued="Table 1. Continued."):
    """A table whose rows read like prose, continued under a caption of its own."""
    doc = pymupdf.open()
    n = 0
    for index, count in enumerate((*rows, 0)):
        page = doc.new_page(width=A4[0], height=A4[1])
        page.insert_text((50, 40), "www.example-journal.com", fontsize=8)
        page.insert_text((50, 800), f"Journal of Examples 2022, 9 ({index + 1} of 3)", fontsize=8)
        y = 70
        if count:
            page.insert_text((50, y), "Table 1. Decomposition products of the electrolytes." if index == 0
                             else continued, fontsize=9)
            y += 22
            for x, head in zip((50, 90, 200, 380), ("Entry", "Electrolyte", "Conditions", "Products")):
                page.insert_text((x, y), head, fontsize=8)
        for _ in range(count):
            n += 1
            y += 22
            for x, cell in zip((50, 90, 200, 380), (str(n), "Pure PC solvent", *PHRASES)):
                page.insert_text((x, y), cell, fontsize=8)
        text = ("These results show that the surface of the electrode was covered by the products "
                "of the solvent, which is discussed further in the following section of the text. ") * 4
        if index:
            page.insert_textbox(pymupdf.Rect(50, y + 60, 540, y + 200), text, fontsize=10)
    doc.save(str(path))
    doc.close()


class TestPhraseTables:
    @pytest.fixture
    def table(self, tmp_path):
        _phrase_table(tmp_path / "a.pdf")
        (table,) = tables_from_pdf(tmp_path / "a.pdf", tmp_path / "tables", dpi=72)
        return table

    def test_rows_of_phrases_are_not_taken_for_prose(self, table):
        from PIL import Image
        with Image.open(table.image_path) as img:
            assert img.height > 30 * 22

    def test_the_journal_footer_is_not_a_row(self, table):
        from PIL import Image
        with Image.open(table.image_path) as img:
            assert 66 + img.height < 790          # the footer is printed at y=800

    def test_a_continued_caption_adds_a_page_to_the_same_table(self, table):
        assert table.caption == "Decomposition products of the electrolytes."
        assert table.pages == [1, 2]
        assert [p.name for p in table.images] == ["Table1_p1.png", "Table1_p2.png"]
        assert table.warnings == []

    def test_a_repeated_label_that_is_not_a_continuation_is_ignored(self, tmp_path):
        _phrase_table(tmp_path / "a.pdf", continued="Table 1. Another table of the supplement.")
        (table,) = tables_from_pdf(tmp_path / "a.pdf", tmp_path / "tables", dpi=72)
        assert table.continuation_images == []

    def test_a_bare_lower_case_continued_caption_is_a_continuation(self, tmp_path):
        """"Table S1 continued", without punctuation (ACS SI documents)."""
        _phrase_table(tmp_path / "a.pdf", continued="Table 1 continued")
        (table,) = tables_from_pdf(tmp_path / "a.pdf", tmp_path / "tables", dpi=72)
        assert table.pages == [1, 2]


class TestRomanNumerals:
    """ECS journals print "Table I.", which was once not seen as a table at all."""

    @pytest.mark.parametrize("line, number", (
        ("Table I. Empirical fitting equations", "I"), ("TABLE II Cell parameters", "II"),
        ("Table IV", "IV"), ("Table XII: Densities", "XII"), ("Table II. (Continued).", "II")))
    def test_a_roman_caption_matches(self, line, number):
        assert _caption_match(line).group(2) == number

    @pytest.mark.parametrize("line", (
        "Table I shows the fitting parameters", "Table Values", "Table IIII. Not a numeral",
        "Table C. Lettered", "Table "))
    def test_prose_and_other_words_do_not(self, line):
        assert _caption_match(line) is None

    def test_numbers_and_order(self):
        assert _number_from_label("Table IV") == "IV"
        assert _number_from_label("Table 3") == "3"
        assert sorted(["X", "V", "IX", "I", "IV", "II"], key=_sort_key) == ["I", "II", "IV", "V", "IX", "X"]
        assert sorted(["S1", "10", "2"], key=_sort_key) == ["2", "10", "S1"]

    def test_the_table_is_found_in_a_pdf(self, tmp_path):
        with pymupdf.open() as doc:
            page = doc.new_page(width=A4[0], height=A4[1])
            page.insert_text((90, 80), "Table I. Conductivity of the electrolytes.", fontsize=9)
            for i in range(6):
                for x, cell in ((90, f"Solvent {i}"), (250, f"1.{i}"), (400, f"2.{i}")):
                    page.insert_text((x, 105 + 14 * i), cell, fontsize=9)
            doc.save(str(tmp_path / "a.pdf"))
        (table,) = tables_from_pdf(tmp_path / "a.pdf", tmp_path / "tables", dpi=72)
        assert (table.number, table.label) == ("I", "Table I")
        assert table.image_path.name == "TableI_p1.png"


class TestContentsLines:
    """A table of contents names the tables pages before they are printed."""

    @pytest.mark.parametrize("line", (
        "Table S1-3 (page 52-59)", "Table S1–S3 (pages 52–59)", "Table S1 (p. 52)",
        "Table S1 page 52", "Table 1 ........ 12", "Table S1....... S12"))
    def test_a_contents_line_is_not_a_caption(self, line):
        assert _caption_match(line) is None

    @pytest.mark.parametrize("line", (
        "Table S1. Solvation configurations", "Table 2-1. Composition of the cells",
        "Table 2 – 1 M LiPF6 electrolytes", "Table 1-Properties", "Table 1", "Table S1 continued",
        "Table 1. Continued.", "TABLE 1 Page-wise overview"))
    def test_captions_still_match(self, line):
        assert _caption_match(line)

    def test_prose_about_a_table_is_still_rejected(self):
        assert _caption_match("Table 1 continued to be used in the next section.") is None
        assert _caption_match("Table 1 provides an overview") is None

    def test_the_table_is_found_behind_the_contents_page(self, tmp_path):
        _phrase_table(tmp_path / "a.pdf", continued="Table 1 continued")
        with pymupdf.open(str(tmp_path / "a.pdf")) as doc:
            page = doc.new_page(0, width=A4[0], height=A4[1])
            for y, line in ((80, "Figures 1-49 (page 3-51)"), (110, "Table 1-3 (page 52-59)"),
                            (140, "Supplementary Notes 1-3 (page 60-64)"), (170, "References")):
                page.insert_text((90, y), line, fontsize=11)
            doc.save(str(tmp_path / "b.pdf"))
        (table,) = tables_from_pdf(tmp_path / "b.pdf", tmp_path / "tables", dpi=72)
        assert table.caption == "Decomposition products of the electrolytes."
        assert table.pages == [2, 3]
