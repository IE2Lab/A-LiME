"""Tables, in-text statements, and the measurement records they produce."""

import json

import pytest
from rdflib.namespace import RDF

from libs.figure.component_names import parse_quantity, parse_scientific
from libs.figure.property_units import canonical_measurement, normalize_property_unit
from libs.kg.builder import build_paper_graph
from libs.kg.ontology import ALIME
from libs.records import normalize_records, validate_measurement
from libs.records.schema import normalize_measurement
from libs.table.extract import (
    TableSource, extract_tables, tables_from_elsevier_xml, tables_from_jats_xml,
    tables_from_pdf, _caption_lines, _walk_region,
)
from libs.table.miner import _choose_method
from libs.reader.pdf_glyphs import clean_pdf_text
from libs.text.statements import harvest, mine_statements, split_sentences, statement_score


# ── Scientific notation ────────────────────────────────────────────────────
# Every conductivity in the literature is written this way; without it the
# mantissa becomes the value and the exponent is mistaken for a unit.

class TestScientificNotation:
    @pytest.mark.parametrize("text,expected", [
        ("1.12 × 10−4", 0.000112),      # unicode minus and multiplication sign
        ("1.12 x 10^-4", 0.000112),
        ("3.81e-4", 0.000381),
        ("1.2 × 10⁻⁴", 0.00012),        # superscript digits
        ("≈3 × 10−7", 3e-07),
        ("10−6", 1e-06),                # a bare power of ten
        ("5 × 10−4 @25 °C", 0.0005),
    ])
    def test_value_is_fully_resolved(self, text, expected):
        assert parse_quantity(text)[0] == pytest.approx(expected)

    def test_unit_is_read_from_what_follows(self):
        assert parse_quantity("1.2 × 10⁻⁴ S cm⁻¹") == (0.00012, "S cm-1")

    def test_plain_numbers_are_untouched(self):
        assert parse_quantity("0.56") == (0.56, None)
        assert parse_quantity("1.2 S cm−1")[0] == 1.2

    def test_composition_units_still_work(self):
        assert parse_quantity("1 M") == (1.0, "M")
        assert parse_quantity("1:1 v/v") == ("1:1", "v:v")
        assert parse_quantity("2 wt%") == (2.0, "wt%")

    def test_a_spaced_pair_of_numbers_is_not_an_exponent(self):
        # "10 20" must not become 1e20: the bare form requires a signed exponent.
        assert parse_scientific("10 20") is None


# ── Property units ─────────────────────────────────────────────────────────

class TestPropertyUnits:
    @pytest.mark.parametrize("unit,expected", [
        ("S cm−1", "S/cm"), ("S cm-1", "S/cm"), ("S·cm⁻¹", "S/cm"), ("S/cm", "S/cm"),
        ("mS cm-1", "mS/cm"), ("mAh g−1", "mAh/g"), ("cP", "mPa.s"), ("Ω", "ohm"),
        ("F cm−3", "F/cm3"), ("-", ""), ("a.u.", ""),
    ])
    def test_one_spelling_per_unit(self, unit, expected):
        assert normalize_property_unit(unit) == expected

    def test_conversion_makes_values_comparable(self):
        assert canonical_measurement("ionic_conductivity", 1.9, "mS/cm") == (0.0019, "S/cm")
        assert canonical_measurement("ionic_conductivity", 1.9e-4, "S cm−1") == (0.00019, "S/cm")
        assert canonical_measurement("ionic_conductivity", 0.43, "S/m") == (0.0043, "S/cm")

    def test_dimensionless_properties_need_no_unit(self):
        assert canonical_measurement("transference_number", 0.33, None) == (0.33, "")

    def test_unconvertible_values_are_left_alone(self):
        assert canonical_measurement("ionic_conductivity", 3, "furlongs") == (None, None)
        assert canonical_measurement("other", 5, "S/cm") == (None, None)


# ── Table extraction from markup ───────────────────────────────────────────

JATS_TABLE = """<article><table-wrap>
  <label>Table 3</label>
  <caption><p>Composite polymer electrolytes with active fillers.</p></caption>
  <table>
    <thead><tr><th>Filler</th><th>System</th><th>Conductivity</th><th>Ref.</th></tr></thead>
    <tbody>
      <tr><td rowspan="2">3D LLZO</td><td>PEO/LiTFSI</td><td>1.2 × 10−4</td><td>[75a]</td></tr>
      <tr><td>PAN/LiClO4</td><td>2.4 × 10−4</td><td>[76]</td></tr>
      <tr><td colspan="2">Mg2B2O5 nanowires in PEO</td><td>1.53 × 10−4</td><td>[97]</td></tr>
    </tbody>
  </table>
  <table-wrap-foot><p>Measured at 30 °C.</p></table-wrap-foot>
</table-wrap></article>"""

ELSEVIER_TABLE = """<doc xmlns:ce="x"><ce:table id="t1">
  <ce:label>Table 1</ce:label>
  <ce:caption><ce:simple-para>Cation transference numbers.</ce:simple-para></ce:caption>
  <tgroup><tbody>
    <row><entry>Concentration</entry><entry>Transference number</entry></row>
    <row><entry>34.8</entry><entry>0.25</entry></row>
    <row><entry>23.2</entry><entry>0.20</entry></row>
  </tbody></tgroup>
  <ce:table-footnote><ce:note-para>At 70 °C.</ce:note-para></ce:table-footnote>
</ce:table></doc>"""


class TestTableExtractionFromXml:
    def test_jats_table_is_parsed(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(JATS_TABLE, encoding="utf-8")
        tables = tables_from_jats_xml(path)
        assert len(tables) == 1
        table = tables[0]
        assert table.number == "3"
        assert "active fillers" in table.caption
        assert "30" in table.footnotes
        assert table.rows[0] == ["Filler", "System", "Conductivity", "Ref."]

    def test_rowspan_is_filled_forward(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(JATS_TABLE, encoding="utf-8")
        rows = tables_from_jats_xml(path)[0].rows
        # The second data row inherits "3D LLZO" from the cell spanning it.
        assert rows[1][0] == "3D LLZO"
        assert rows[2][0] == "3D LLZO"
        assert rows[2][1] == "PAN/LiClO4"

    def test_colspan_is_repeated_across_columns(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(JATS_TABLE, encoding="utf-8")
        rows = tables_from_jats_xml(path)[0].rows
        assert rows[3][0] == rows[3][1] == "Mg2B2O5 nanowires in PEO"
        assert rows[3][2] == "1.53 × 10−4"

    def test_every_row_is_rectangular(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(JATS_TABLE, encoding="utf-8")
        rows = tables_from_jats_xml(path)[0].rows
        assert len({len(row) for row in rows}) == 1

    def test_elsevier_cals_table_is_parsed(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(ELSEVIER_TABLE, encoding="utf-8")
        tables = tables_from_elsevier_xml(path)
        assert len(tables) == 1
        assert tables[0].number == "1"
        assert tables[0].rows[1] == ["34.8", "0.25"]
        assert "70" in tables[0].footnotes

    def test_dispatcher_routes_by_provider(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(ELSEVIER_TABLE, encoding="utf-8")
        assert len(extract_tables(path, "elsevier", tmp_path)) == 1
        # An Elsevier response carrying JATS instead of ce: markup still works.
        jats = tmp_path / "jats.xml"
        jats.write_text(JATS_TABLE, encoding="utf-8")
        assert len(extract_tables(jats, "elsevier", tmp_path)) == 1

    def test_as_text_renders_a_pipe_table(self, tmp_path):
        path = tmp_path / "paper.xml"
        path.write_text(ELSEVIER_TABLE, encoding="utf-8")
        text = tables_from_elsevier_xml(path)[0].as_text()
        assert "Concentration | Transference number" in text

    def test_missing_file_is_reported_not_raised(self, tmp_path):
        assert extract_tables(tmp_path / "nope.xml", "springer", tmp_path) == []


# ── Table location in a PDF ────────────────────────────────────────────────

SAMPLE_PDF = "wiley_LMB_xml/10.1002-bte2.20240002.pdf"


class TestTableExtractionFromPdf:
    @pytest.fixture
    def tables(self, tmp_path):
        pytest.importorskip("pymupdf")
        import pathlib
        if not pathlib.Path(SAMPLE_PDF).is_file():
            pytest.skip(f"sample PDF not available: {SAMPLE_PDF}")
        return tables_from_pdf(SAMPLE_PDF, tmp_path)

    def test_the_real_table_is_found_and_rendered(self, tables):
        assert len(tables) == 1
        table = tables[0]
        assert table.number == "1"
        assert table.page == 4
        assert table.image_path.exists()
        assert table.image_path.stat().st_size > 1000

    def test_caption_and_footnotes_come_with_it(self, tables):
        assert "Physicochemical properties" in tables[0].caption
        assert "20°C" in tables[0].footnotes

    def test_an_in_text_mention_is_not_mistaken_for_a_table(self, tables):
        # Page 3 has "Table 1 provides an overview ..." in running prose; only
        # the real table on page 4 must be picked up.
        assert [t.page for t in tables] == [4]

    def test_footnotes_are_only_footnotes(self, tables):
        # Rows starting with two capitals ("GHS symbol") are not footnotes.
        assert tables[0].footnotes.startswith("Note:")
        assert "GHS" not in tables[0].footnotes


REVIEW_PDF = "openalex_LMB_pdf/10.1002_advs.202201718/10.1002_advs.202201718.pdf"


class TestTableLocationInTwoColumnLayout:
    """Adv. Sci. 2023, 10, 2201718: four tables, three of them one column wide.

    The first locator required a block wider than a column to follow the
    caption, which is true of a table spanning both columns and false of
    every table typeset inside one; it found one table of four and cut that
    one off at the first wrapped cell. These pin the geometry that matters:
    column membership and block height, not width.
    """

    @pytest.fixture(scope="class")
    def tables(self, tmp_path_factory):
        pytest.importorskip("pymupdf")
        import pathlib
        if not pathlib.Path(REVIEW_PDF).is_file():
            pytest.skip(f"sample PDF not available: {REVIEW_PDF}")
        return {t.number: t for t in tables_from_pdf(REVIEW_PDF, tmp_path_factory.mktemp("t"))}

    def test_every_table_is_found(self, tables):
        assert sorted(tables) == ["1", "2", "3", "4"]
        assert {t.page for t in tables.values()} == {6, 9, 11}

    def test_a_single_column_table_is_found(self, tables):
        # Table 1 sits at the top of the right column; nothing about it is wide.
        assert tables["1"].page == 6
        assert "transference numbers" in tables["1"].caption

    def test_side_by_side_tables_are_kept_apart(self, tables):
        from PIL import Image
        with Image.open(tables["3"].image_path) as left, Image.open(tables["4"].image_path) as right:
            # Each crop is one column wide, not the page: they cannot overlap.
            page_width_px = 595 * 200 / 72
            assert left.width < page_width_px * 0.55
            assert right.width < page_width_px * 0.55

    def test_a_wrapped_cell_does_not_end_the_table(self, tables):
        # Table 2's second filler name wraps onto a second line, which the
        # text layer emits as a separate narrow block. The crop must run on
        # to the last row, not stop there.
        from PIL import Image
        with Image.open(tables["2"].image_path) as img:
            rows_visible = img.height * 72 / 200          # back to points
        # Caption + header + nine rows (two of them wrapped) is well over 100 pt;
        # the truncated crop was ~50 pt.
        assert rows_visible > 140

    def test_a_group_of_sub_rows_does_not_end_the_table(self, tables):
        # Table 4 has "PEO/LLZO" entries heading four sub-rows each, which
        # arrive as one 4-line block taller than any single row.
        from PIL import Image
        with Image.open(tables["4"].image_path) as img:
            assert img.height * 72 / 200 > 280

    def test_the_rotated_sidebar_is_not_in_the_crop(self, tables):
        # The "Downloaded from ..." text runs down the right margin; a
        # full-page-width clip used to include it.
        from PIL import Image
        with Image.open(tables["2"].image_path) as img:
            assert img.width * 72 / 200 < 520


# Block layouts (x0, y0, x1, y1, text, block_no, type) of a double-spaced SI
# written in Word (ACS Energy Lett. 10.1021/acsenergylett.5c03848, SI pages 14
# and 25): every caption line is its own block, and the header sits 24-35 pt
# below the caption. The walk used to stop at the caption, so the rendered
# image held no table body and the VLM read nothing from it.
SI_COLUMNS = ((48.96, 306.0), (306.0, 563.04), 257.04)
SI_TABLE_S1 = [
    (72, 72, 530, 87, "Table S1. Na+/Na redox potentials (V vs. Me10Fc+/Me10Fc) for 0.1, 1, and 4 M NaFSI in DME\n", 0, 0),
    (72, 93, 541, 106, "electrolytes measured using fresh Na electrodes and Na electrodes cycled 10 times in 4 M NaFSI\n", 1, 0),
    (72, 114, 370, 127, "DME, 4 M NaFSI FEC, and 2 M NaFSI DMFSA electrolytes.\n", 2, 0),
    (265, 162, 500, 176, "Na+/Na redox potentials (V vs. Me10Fc+/Me10Fc)\n", 3, 0),
    (238, 190, 523, 202, "0.1 M NaFSI DME\n1 M NaFSI DME\n4 M NaFSI DME\n", 4, 0),
    (131, 217, 498, 229, "Fresh Na\n-2.85\n-2.69\n-2.41\n", 5, 0),
    (86, 245, 498, 256, "Na cycled in 4 M NaFSI DME\n-2.84\n-2.74\n-2.43\n", 6, 0),
    (88, 272, 498, 283, "Na cycled in 4 M NaFSI FEC\n-2.83\n-2.74\n-2.44\n", 7, 0),
    (79, 299, 498, 311, "Na cycled in 2 M NaFSI DMFSA\n-2.84\n-2.74\n-2.44\n", 8, 0),
]
SI_TABLE_S2 = [
    (72, 73, 523, 87, "Table S2. Sensitivity analysis of apparent Na+ self-diffusion coefficient D and the kinetic\n", 0, 0),
    (72, 94, 141, 108, "parameter j\n", 1, 0),
    (127, 95, 527, 110, "0 /FcD with respect to the transference number (t+) and ion-ion correlation factor\n", 2, 0),
    (72, 116, 494, 130, "(H). The values for t+ and H vary over physically realistic ranges in concentrated liquid\n", 3, 0),
    (72, 136, 312, 151, "which spans more than three orders of magnitude.\n", 4, 0),
    (106, 175, 458, 190, "t+\nCorrelation factor H\nChange in D\nChange in j\n", 5, 0),
    (106, 197, 452, 209, "0.2\n1.0\n1x (Baseline)\n1x (Baseline)\n", 6, 0),
    (106, 217, 404, 229, "0.2\n0.2\n0.2x\n5x\n", 7, 0),
]


class TestTableUnderAWrappedCaption:
    def test_a_double_spaced_gap_under_the_caption_does_not_end_the_table(self):
        accepted, _ = _walk_region(SI_TABLE_S1, 0, SI_COLUMNS)
        assert accepted == list(range(len(SI_TABLE_S1)))

    def test_a_prose_caption_line_is_not_read_as_a_row(self):
        # Line 4 of the caption is fourteen words with no number: prose. As a
        # caption line it must not end the walk before the table.
        accepted, _ = _walk_region(SI_TABLE_S2, 0, SI_COLUMNS)
        assert accepted == list(range(len(SI_TABLE_S2)))

    def test_the_caption_lines_are_the_caption_and_no_more(self):
        assert _caption_lines(SI_TABLE_S1, 0) == [1, 2]
        # Pieces of one visual line split by inline math are taken too.
        assert _caption_lines(SI_TABLE_S2, 0) == [1, 2, 3, 4]

    def test_a_wrapped_caption_with_nothing_under_it_is_not_a_table(self):
        prose = (72, 170, 540, 260, "The electrolytes were prepared in an argon glovebox "
                 "and stored over molecular sieves before every measurement was taken.\n", 3, 0)
        accepted, _ = _walk_region([*SI_TABLE_S1[:3], prose], 0, SI_COLUMNS)
        assert accepted == [0]

    def test_a_one_block_caption_keeps_the_row_gap(self):
        # A journal caption PyMuPDF reads as one block has no continuation
        # lines, so a block far below it is still not part of the table.
        caption = (72, 72, 530, 100, "Table 1. Properties of the electrolytes\nused in this work.\n", 0, 0)
        far = (72, 140, 300, 152, "0.1 M\n1.2\n", 1, 0)
        assert _caption_lines([caption, far], 0) == []
        assert _walk_region([caption, far], 0, SI_COLUMNS)[0] == [0]


# Page 33 of 10.26599/NRE.2027.9120310: the caption and table are centred on the
# page, so the header ("Content (at. %)") starts right of the page's middle and
# its first data row is too far below the caption for the row gap.
NRE_COLUMNS = ((49.0, 306.2), (306.2, 563.4), 257.2)
NRE_TABLE_S2 = [
    (91, 356, 523, 372, "Table S2. Elemental contents (at. %) of the samples determined from XPS survey spectra.\n", 0, 0),
    (319, 390, 399, 406, "Content (at. %)\n", 1, 0),
    (227, 415, 490, 431, "C\nO\nF\nNa\nP\nV\n", 2, 0),
    (139, 440, 497, 456, "Blank\n47.83\n36.65\n2.11\n8.32\n2.87\n2.22\n", 3, 0),
    (119, 465, 497, 481, "NPF-EC-DEC\n43.99\n39.35\n2.49\n10.60\n1.78\n1.78\n", 4, 0),
]


class TestCentredTable:
    def test_a_header_beyond_the_left_column_is_found(self):
        accepted, _ = _walk_region(NRE_TABLE_S2, 0, NRE_COLUMNS)
        assert accepted == list(range(len(NRE_TABLE_S2)))

    def test_tables_side_by_side_stay_apart(self):
        left = [(49, 100, 300, 112, "Table 1. Solvents.\n", 0, 0), (49, 120, 300, 132, "EC\n89.8\n", 2, 0)]
        right = [(312, 100, 560, 112, "Densities, 25 C\n", 1, 0), (312, 120, 560, 132, "DEC\n0.97\n", 3, 0)]
        blocks = [left[0], right[0], left[1], right[1]]
        assert _walk_region(blocks, 0, NRE_COLUMNS)[0] == [0, 2]

    def test_a_watermark_over_the_rows_does_not_end_the_table(self, tmp_path):
        import pymupdf
        doc = pymupdf.open()
        for n in range(3):
            page = doc.new_page(width=595, height=842)
            # A slanted watermark: one line of text, a box hundreds of points tall.
            page.insert_text((130, 420), "Just Accepted", fontsize=60,
                             morph=(pymupdf.Point(130, 420), pymupdf.Matrix(50)))
            page.insert_text((72, 100), f"Table S{n + 1}. Contents of the samples by XPS survey spectra in at. %.", fontsize=11)
            for row in range(12):
                for column, value in enumerate((f"Sample {row}", "47.8", "36.6", "2.1")):
                    page.insert_text((90 + 110 * column, 125 + 24 * row), value, fontsize=10)
        doc.save(tmp_path / "t.pdf")
        tables = tables_from_pdf(tmp_path / "t.pdf", tmp_path / "out")
        assert [t.number for t in tables] == ["S1", "S2", "S3"]
        from PIL import Image
        with Image.open(tables[0].image_path) as img:
            assert img.height * 72 / 200 > 280


# Page 16 of the Energy Environ. Sci. review 10.1039/d6ee03563a: PyMuPDF merges
# the last eight rows of the full-width Table 1 into one block 81 pt tall. The
# height ceiling used to end the walk there, cutting those rows from the crop.
EES_COLUMNS = ((42.5, 297.6), (297.6, 552.8), 508.9)
_MERGED_ROWS = "".join(
    f"{e}\n{t}\n{s}\n{cell}\n2–4\n1C\n{n} cycles, 8{i}%\n{143 + i}\n"
    for i, (e, t, s, cell, n) in enumerate([
        ("1 M NaFSI-DMSF", "0.47", "1.62", "Na8NaNi0.6Fe0.2Mn0.2O2", 100),
        ("1 M NaClO4-DMC/PC/EC", "—", "—", "MgLi8NaNi0.4Fe0.1Mn0.4Ti0.1O2", 200),
        ("2.5 M NaPF6-MP + 5%VC", "—", "6.53", "HC8P2-type layered oxide", 100),
        ("1 M NaBF4/NaPF6-G2/DOL", "—", "10", "Na8Na2/3Ni1/3Mn2/3O2", 300),
        ("1 M NaClO4-EC/DEC + 5%FEC", "—", "—", "Na8Na5/6Li1/4Mn3/4O2", 50),
        ("1 M NaPF6-TEP/TMP (1 : 1)", "—", "—", "HC8NaCu1/9Ni2/9Fe1/3Mn1/3O2", 700),
    ]))
EES_TABLE_1 = [
    (42.5, 100.0, 552.8, 110.0, "Table 1\nElectrolytes and electrochemical performance of LTMO-based SIBs\n", 0, 0),
    (42.5, 118.0, 551.5, 140.0, "Electrolyte\nt+\nσ\n(mS cm−1)\nAnode/cathode\nVoltage\n(V)\nRef.\n", 1, 0),
    (42.5, 142.0, 551.5, 151.0, "1.0 M NaPF6-G2\n—\n—\nGraphite8Na0.67MnO2\n2–4\n13C\n500 cycles, 72%\n127\n", 2, 0),
    (42.5, 152.0, 551.5, 233.0, _MERGED_ROWS, 3, 0),
    (42.5, 240.0, 552.8, 292.0, "Abbreviations: G2, diethylene glycol dimethyl ether; DTD, "
     "1,3,2-dioxathiolane-2,2-dioxide; TMP, trimethyl phosphate.\n", 4, 0),
    (42.5, 311.0, 291.9, 372.0, "solvation architecture markedly lowers the Na+ desolvation\n"
     "energy barrier and accelerates desolvation kinetics at the elec-\n"
     "trode–electrolyte interface. WSEs generally exhibit low viscosity,\n"
     "which originates from weakened intermolecular interactions\n"
     "among solvent molecules and ion–solvent pairs.151\n", 5, 0),
]


class TestRowsMergedIntoOneTallBlock:
    def test_merged_rows_do_not_end_the_table(self):
        accepted, _ = _walk_region(EES_TABLE_1, 0, EES_COLUMNS)
        assert accepted == [0, 1, 2, 3, 4]       # rows, merged rows, footnote; not the prose

    def test_a_tall_paragraph_still_ends_the_table(self):
        paragraph = (42.5, 152.0, 291.9, 233.0, EES_TABLE_1[5][4] * 2, 3, 0)
        accepted, _ = _walk_region([*EES_TABLE_1[:3], paragraph], 0, EES_COLUMNS)
        assert accepted == [0, 1, 2]


# ── Choosing a reader ──────────────────────────────────────────────────────

class TestReaderChoice:
    def test_auto_prefers_the_image_when_there_is_one(self, tmp_path):
        table = TableSource(number="1", label="Table 1", image_path=tmp_path / "t.png")
        assert _choose_method(table, "auto") == "vlm"

    def test_auto_uses_markup_when_there_is_no_image(self):
        table = TableSource(number="1", label="Table 1", rows=[["a", "b"]])
        assert _choose_method(table, "auto") == "text"

    def test_forcing_a_reader_falls_back_when_its_input_is_missing(self, tmp_path):
        assert _choose_method(TableSource(number="1", label="T", rows=[["a"]]), "vlm") == "text"
        image_only = TableSource(number="1", label="T", image_path=tmp_path / "t.png")
        assert _choose_method(image_only, "text") == "vlm"

    def test_a_table_with_neither_is_skipped(self):
        assert _choose_method(TableSource(number="1", label="T"), "auto") is None


# ── Record normalisation ───────────────────────────────────────────────────

def _records(rows, shared=None, warnings=None):
    provenance = {"kind": "table", "label": "Table 3", "number": "3",
                  "caption": "c", "page": 11, "source_kind": "pdf",
                  "image": "Table3_p11.png", "warnings": []}
    parsed = {"shared": shared or {}, "rows": rows, "warnings": warnings or []}
    return normalize_records(parsed, provenance, method="table-vlm", model="openai/gpt-4o")


class TestRecordNormalisation:
    def test_a_row_yields_one_record_per_measured_column(self):
        result = _records([{
            "label": "3D LLZO nanofibers",
            "measurements": [
                {"property_fom": "ionic_conductivity", "value": "3.2 × 10−4", "unit": "S cm−1"},
                {"property_fom": "transference_number", "value": 0.33},
            ]}])
        assert len(result["rows"]) == 1
        measurements = result["rows"][0]["measurements"]
        assert [m["property_fom"] for m in measurements] == [
            "ionic_conductivity", "transference_number"]
        assert measurements[0]["value"] == pytest.approx(0.00032)
        assert measurements[0]["canonical_unit"] == "S/cm"

    def test_rows_inherit_the_shared_electrolyte(self):
        result = _records(
            [{"label": "LLZO", "measurements": [
                {"property_fom": "ionic_conductivity", "value": 1e-4, "unit": "S/cm"}]}],
            shared={"electrolyte": {"solvents": [{"name": "PEO"}],
                                    "salts": [{"name": "LiTFSI"}], "additives": []}},
        )
        row = result["rows"][0]
        assert [s["name"] for s in row["electrolyte"]["solvents"]] == ["PEO"]
        assert "solvents" in row["inherited"]

    def test_a_row_with_no_readable_number_is_dropped(self):
        result = _records([
            {"label": "no data", "measurements": [{"property_fom": "ionic_conductivity",
                                                   "value": "—"}]},
            {"label": "real", "measurements": [{"property_fom": "ionic_conductivity",
                                                "value": 1e-4, "unit": "S/cm"}]},
        ])
        assert [row["label"] for row in result["rows"]] == ["real"]

    def test_a_number_left_only_in_the_as_stated_text_is_recovered(self):
        result = _records([{"label": "x", "measurements": [
            {"property_fom": "ionic_conductivity", "value": None,
             "unit": "S/cm", "value_as_stated": "1.07 × 10−5"}]}])
        assert result["rows"][0]["measurements"][0]["value"] == pytest.approx(1.07e-5)

    def test_bounds_become_qualifiers(self):
        result = _records([{"label": "x", "measurements": [
            {"property_fom": "voltage", "value": 250, "unit": "V", "value_as_stated": ">250"},
            {"property_fom": "voltage", "value": 0.01, "unit": "V", "value_as_stated": "<0.01"},
        ]}])
        assert [m["qualifier"] for m in result["rows"][0]["measurements"]] == [
            "minimum", "maximum"]

    def test_stated_qualifiers_are_kept(self):
        result = _records([{"label": "x", "measurements": [
            {"property_fom": "ionic_conductivity", "value": 1e-6, "unit": "S/cm",
             "qualifier": "initial"}]}])
        assert result["rows"][0]["measurements"][0]["qualifier"] == "initial"

    def test_measurements_inherit_the_rows_conditions(self):
        result = _records([{
            "label": "x", "conditions": {"temperature": {"value": 70, "unit": "°C"}},
            "measurements": [{"property_fom": "ionic_conductivity", "value": 2.1e-4,
                              "unit": "S/cm"}]}])
        conditions = result["rows"][0]["measurements"][0]["conditions"]
        assert conditions["temperature"] == {"value": 70.0, "unit": "°C"}


class TestCellIdentity:
    """Rows must not collapse into one cell when the model omits composition."""

    def test_a_bare_label_becomes_the_rows_material(self):
        result = _records([
            {"label": name, "measurements": [
                {"property_fom": "viscosity", "value": value, "unit": "mPa·s"}]}
            for name, value in [("DOL", 0.59), ("DME", 0.48), ("PEGDME", 5.49)]
        ])
        from libs.kg.ontology import cell_hash
        assert {cell_hash(row) for row in result["rows"]} .__len__() == 3
        assert all(row["cell_from_label"] for row in result["rows"])
        assert [row["cell_components"]["other"][0]["name"] for row in result["rows"]] == [
            "DOL", "DME", "PEGDME"]

    def test_a_stated_composition_is_left_alone(self):
        result = _records([{
            "label": "3D LLZO nanofibers",
            "electrolyte": {"solvents": [{"name": "PEO"}], "salts": [{"name": "LiTFSI"}],
                            "additives": []},
            "measurements": [{"property_fom": "ionic_conductivity", "value": 1e-4,
                              "unit": "S/cm"}]}])
        row = result["rows"][0]
        assert row["cell_from_label"] is False
        assert row["cell_components"]["other"] == []

    def test_unrelated_solvents_get_their_own_graph_nodes(self):
        doc = {"doi": "10.1/x", "provider": "wiley", "title": "T",
               "text_extraction": [], "graph_digitization": {},
               "table_extraction": [_records([
                   {"label": name, "measurements": [
                       {"property_fom": "boiling_point", "value": value, "unit": "°C"}]}
                   for name, value in [("DOL", 78), ("DME", 84), ("PEGDME", 250)]])]}
        g = build_paper_graph(doc)
        assert len(list(g.subjects(RDF.type, ALIME.Cell))) == 3
        assert len(list(g.subjects(RDF.type, ALIME.Measurement))) == 3


class TestValueGuard:
    """The printed cell outranks the model's arithmetic."""

    def test_a_slipped_exponent_is_corrected_from_the_cell_text(self):
        # Seen live: gpt-4o read "7.2 × 10⁻⁵" and reported 7.2e-06.
        result = _records([{"label": "x", "measurements": [
            {"property_fom": "ionic_conductivity", "value": 7.2e-6, "unit": "S/cm",
             "value_as_stated": "7.2 × 10⁻⁵"}]}])
        m = result["rows"][0]["measurements"][0]
        assert m["value"] == pytest.approx(7.2e-5)
        assert any("did not match the cell as printed" in w for w in m["warnings"])

    def test_a_header_multiplier_is_left_to_the_model(self):
        # "2.1" under a "[×10⁻⁴ S cm⁻¹]" header: the cell has no exponent, so
        # the model's 0.00021 is right and must not be "corrected" to 2.1.
        result = _records([{"label": "x", "measurements": [
            {"property_fom": "ionic_conductivity", "value": 2.1e-4, "unit": "S/cm",
             "value_as_stated": "2.1"}]}])
        m = result["rows"][0]["measurements"][0]
        assert m["value"] == pytest.approx(2.1e-4)
        assert m["warnings"] == []

    def test_agreement_is_silent(self):
        result = _records([{"label": "x", "measurements": [
            {"property_fom": "ionic_conductivity", "value": 3.2e-4, "unit": "S/cm",
             "value_as_stated": "3.2 × 10−4"}]}])
        assert result["rows"][0]["measurements"][0]["warnings"] == []


class TestFillers:
    """A composite polymer electrolyte's ceramic phase, with its content."""

    def test_fillers_are_an_electrolyte_category(self):
        result = _records([{"label": "PEO/LLZO, 20 wt% LLZO",
                            "electrolyte": {"solvents": [{"name": "PEO"}],
                                            "fillers": [{"name": "LLZO", "amount": 20, "unit": "wt%"}]},
                            "measurements": [{"property_fom": "ionic_conductivity",
                                              "value": 2e-4, "unit": "S/cm"}]}])
        electrolyte = result["rows"][0]["electrolyte"]
        assert electrolyte["fillers"] == [{"name": "LLZO", "amount": 20.0, "unit": "wt%"}]
        assert electrolyte["solvents"][0]["name"] == "PEO"

    def test_sub_rows_with_different_content_are_different_cells(self):
        from libs.kg.ontology import cell_hash
        rows = [{"label": f"PEO/LLZO, {content} wt% LLZO",
                 "electrolyte": {"solvents": [{"name": "PEO"}],
                                 "fillers": [{"name": "LLZO", "amount": content, "unit": "wt%"}]},
                 "measurements": [{"property_fom": "ionic_conductivity", "value": v, "unit": "S/cm"}]}
                for content, v in [(0, 3.5e-6), (20, 2e-4), (50, 4.5e-5), (80, 3.2e-4)]]
        result = _records(rows)
        assert len({cell_hash(row) for row in result["rows"]}) == 4

    def test_the_graph_links_a_filler_with_its_amount(self):
        doc = {"doi": "10.1/x", "provider": "wiley", "title": "T",
               "text_extraction": [], "graph_digitization": {},
               "table_extraction": [_records([{
                   "label": "PEO/LLZO, 20 wt% LLZO",
                   "electrolyte": {"solvents": [{"name": "PEO"}],
                                   "fillers": [{"name": "LLZO", "amount": 20, "unit": "wt%"}]},
                   "measurements": [{"property_fom": "ionic_conductivity",
                                     "value": 2e-4, "unit": "S/cm"}]}])]}
        g = build_paper_graph(doc)
        fillers = list(g.subjects(RDF.type, ALIME.Filler))
        assert len(fillers) == 1
        amount = g.value(fillers[0], ALIME.amount)
        assert g.value(amount, ALIME.value).toPython() == 20
        assert str(g.value(amount, ALIME.unitLabel)) == "wt%"

    def test_the_figure_path_accepts_fillers_too(self):
        from libs.figure.vlm_digitizer import normalize_vlm_result
        result = normalize_vlm_result({
            "shared": {"electrolyte": {"solvents": [{"name": "PEO"}],
                                       "fillers": [{"name": "LLZO", "amount": 12.6, "unit": "vol%"}]}},
            "series": [{"label": "a", "data_points": [{"x": 1, "y": 2}]}]})
        assert result["series"][0]["electrolyte"]["fillers"][0]["amount"] == 12.6
        assert "fillers" in result["series"][0]["inherited"]


class TestCitationAttribution:
    """A review's comparison table reports other groups' results."""

    def test_a_superscript_marker_on_one_value_is_that_values_citation(self):
        result = _records([{"label": "DOL", "measurements": [
            {"property_fom": "boiling_point", "value": 78, "unit": "°C",
             "value_as_stated": "78\u00b2\u00b9", "cited_reference": "21"},
            {"property_fom": "viscosity", "value": 0.59, "unit": "mPa·s",
             "value_as_stated": "0.59\u1d9c,26", "cited_reference": "26"},
        ]}])
        row = result["rows"][0]
        assert [m["cited_reference"] for m in row["measurements"]] == ["21", "26"]
        # The row is quoting even though the table has no reference column.
        assert row["is_this_work"] is False
        assert row["cited_reference"] == "21, 26"

    def test_a_citation_forces_is_this_work_false(self):
        result = _records([{"label": "x", "cited_reference": "[104]",
                            "measurements": [{"property_fom": "ionic_conductivity",
                                              "value": 1e-4, "unit": "S/cm"}]}])
        row = result["rows"][0]
        assert row["cited_reference"] == "[104]"
        assert row["is_this_work"] is False

    def test_a_missing_citation_is_recovered_from_the_row_text(self):
        result = _records([{"label": "3D LLZO [105a]", "is_this_work": False,
                            "measurements": [{"property_fom": "ionic_conductivity",
                                              "value": 1e-4, "unit": "S/cm"}]}])
        assert result["rows"][0]["cited_reference"] == "[105a]"

    def test_the_papers_own_result_stays_attributed_to_it(self):
        result = _records([{"label": "x", "is_this_work": True,
                            "measurements": [{"property_fom": "ionic_conductivity",
                                              "value": 1e-4, "unit": "S/cm"}]}])
        assert result["rows"][0]["is_this_work"] is True
        assert result["rows"][0]["cited_reference"] is None

    def test_quoted_rows_are_summarised_in_the_warnings(self):
        result = _records([
            {"label": "a", "cited_reference": "[1]",
             "measurements": [{"property_fom": "ionic_conductivity", "value": 1e-4,
                               "unit": "S/cm"}]},
            {"label": "b", "is_this_work": True,
             "measurements": [{"property_fom": "ionic_conductivity", "value": 2e-4,
                               "unit": "S/cm"}]},
        ])
        assert any("credited to other papers" in w for w in result["warnings"])


# ── Plausibility ───────────────────────────────────────────────────────────

class TestPlausibility:
    def test_a_dropped_exponent_is_flagged(self):
        # Table 3 of Adv. Sci. 2023, 10, 2201718 really does print 1.12 S/cm.
        warnings = validate_measurement({
            "property_fom": "ionic_conductivity", "value": 1.12, "unit": "S/cm",
            "canonical_value": 1.12, "canonical_unit": "S/cm", "value_as_stated": "1.12"})
        assert len(warnings) == 1
        assert "outside the plausible range" in warnings[0]

    def test_a_normal_value_passes(self):
        assert validate_measurement({
            "property_fom": "ionic_conductivity", "value": 3.2e-4, "unit": "S/cm",
            "canonical_value": 3.2e-4, "canonical_unit": "S/cm"}) == []

    def test_a_transference_number_above_one_is_flagged(self):
        warnings = validate_measurement({
            "property_fom": "transference_number", "value": 1.4, "unit": None,
            "canonical_value": 1.4, "canonical_unit": ""})
        assert warnings and "plausible range" in warnings[0]

    def test_a_missing_unit_is_flagged_for_a_dimensional_property(self):
        warnings = validate_measurement({
            "property_fom": "ionic_conductivity", "value": 3.2e-4, "unit": None,
            "canonical_value": None, "canonical_unit": None})
        assert any("without a unit" in w for w in warnings)

    def test_an_unknown_property_is_not_second_guessed(self):
        assert validate_measurement({
            "property_fom": "other", "value": 1e9, "unit": "blobs",
            "canonical_value": None, "canonical_unit": None}) == []


# ── In-text statements ─────────────────────────────────────────────────────

PARAGRAPH = (
    "Lin et al. developed a modified silyl-terminated polyether-based polymer "
    "electrolyte with a 3D network structure, and achieved an improved ionic "
    "conductivity of 3.6 × 10−4 S cm−1. Consequently, the composite exhibited an "
    "ionic conductivity of 1.07 × 10−5 S cm−1 at 30 °C and a high Li+ transference "
    "number of 0.56. The cells were assembled in an argon-filled glovebox at 25 °C "
    "using Celgard 2400 separators. Understanding the mechanisms for the fast ionic "
    "conduction is extremely important."
)


class TestStatementHarvest:
    def test_sentences_stating_a_value_are_kept(self):
        harvested = harvest([PARAGRAPH])
        assert any("3.6 × 10−4" in s for s in harvested)
        assert any("transference" in s for s in harvested)

    def test_assembly_and_prose_sentences_are_rejected(self):
        harvested = harvest([PARAGRAPH])
        assert not any("glovebox" in s for s in harvested)
        assert not any("Understanding the mechanisms" in s for s in harvested)

    def test_a_condition_unit_alone_does_not_qualify(self):
        assert statement_score("The cell was cycled at 25 °C for 100 h.") == 0

    def test_a_sentence_with_two_properties_scores_higher(self):
        two = ("the composite exhibited an ionic conductivity of 1.07 × 10−5 S cm−1 "
               "at 30 °C and a high Li+ transference number of 0.56")
        one = "the ionic conductivity reached 3.6 × 10−4 S cm−1"
        assert statement_score(two) > statement_score(one)

    def test_the_budget_keeps_the_richest_sentences(self):
        harvested = harvest([PARAGRAPH], max_statements=1)
        assert len(harvested) == 1
        assert "transference" in harvested[0]

    def test_no_candidates_gives_an_empty_list(self):
        assert harvest(["This paragraph states no measured value at all."]) == []

    # From 10.1039/d6cc01108j, as the PDF reader returns it once
    # ``clean_pdf_text`` has undone the ligature and the line-break hyphen.
    CE_PARAGRAPH = clean_pdf_text(
        "Herein, we found\nthat electrolytes functionalized at the 3′ position with a "
        "fluoroalkyl\nside chain exhibit high lithium compatibility, with Li||Cu Cou-\n"
        "lombic eﬃciencies (CE) exceeding 97% (Fig. 4a) and granular\nlithium deposition "
        "observed under scanning electron microscopy\n(SEM) (Fig. S14). Among these "
        "electrolytes, PFPTHF (99.53%) and\nSFBTHF (98.44%) achieve higher CE than "
        "DFETHF (97.61%) and\nTFETHF (97.00%). Their slightly higher cycling overpotentials."
    )

    def test_plural_coulombic_efficiencies_is_a_cue(self):
        harvested = harvest([self.CE_PARAGRAPH])
        assert any("Coulombic efficiencies (CE) exceeding 97%" in s for s in harvested)

    def test_the_ce_abbreviation_is_a_cue(self):
        harvested = harvest([self.CE_PARAGRAPH])
        assert any(s.startswith("Among these electrolytes, PFPTHF (99.53%)") for s in harvested)

    def test_ce_cue_is_case_sensitive(self):
        assert statement_score("The ice bath held 95% of the samples at 0 °C.") == 0

    def test_a_figure_reference_does_not_end_the_sentence(self):
        sentences = split_sentences("Cells retain 80% capacity (Note S3 and Fig. S17). Next one.")
        assert sentences == ["Cells retain 80% capacity (Note S3 and Fig. S17).", "Next one."]

    def test_a_citation_after_the_full_stop_ends_the_sentence(self):
        sentences = split_sentences("lower than DFETHF.13 The perfluoro groups differ.")
        assert sentences == ["lower than DFETHF.13", "The perfluoro groups differ."]

    # From 10.1002/advs.202201207: Wiley's bracketed citations follow the stop
    # with no space, so the next sentence was glued on and the pair, over the
    # length budget, was dropped with its 0.61 mS cm−1 reading.
    def test_a_bracketed_citation_after_the_full_stop_ends_the_sentence(self):
        sentences = split_sentences(
            "The prepared electrolyte exhibited an ionic conductivity of 0.61 mS cm−1 "
            "(at 30 °C).[103] Guo et al. used a high-concentration 4 m NaFSI/triglyme.")
        assert sentences == [
            "The prepared electrolyte exhibited an ionic conductivity of 0.61 mS cm−1 (at 30 °C).[103]",
            "Guo et al. used a high-concentration 4 m NaFSI/triglyme."]

    @pytest.mark.parametrize("citation", ["[3,4]", "[3–5]", "[44, 45]"])
    def test_a_bracketed_citation_range_ends_the_sentence(self, citation):
        assert split_sentences(f"values differ.{citation} Next one.") == [f"values differ.{citation}", "Next one."]

    def test_a_citation_after_et_al_does_not_end_the_sentence(self):
        assert split_sentences("As Zhou et al.[25] Showed here.") == ["As Zhou et al.[25] Showed here."]

    @pytest.mark.parametrize("sentence", [
        "For instance, EC solvent has a melting point of 36.4 °C, which is solid at room temperature.",
        "Both salts possess a thermal stability over 300 °C.",
        "The salt shows a voltage window over 4.5 V versus Na/Na+.",
        "It offers an electrochemical window stability of 4 V versus Na/Na+.",
        "The electrolyte is oxidatively stable up to 4.8 V.",
    ])
    def test_a_cued_temperature_or_voltage_qualifies(self, sentence):
        assert statement_score(sentence) == 1

    @pytest.mark.parametrize("sentence", [
        "Cells were cycled between 2.5 and 4.2 V at 60 °C.",
        "The flash point matters for safety, as discussed in the previous section of this review; "
        "cells were then aged at 60 °C.",
    ])
    def test_an_uncued_or_distant_temperature_or_voltage_does_not(self, sentence):
        assert statement_score(sentence) == 0

    def test_an_overlong_answer_is_retried_in_smaller_batches(self):
        """A batch whose answer is cut off is split until each part fits."""
        class CappedLLM:
            def __init__(self):
                self.batch_sizes = []

            def predict(self, prompt):
                listed = [line for line in prompt.splitlines()
                          if line[:2].rstrip(".").isdigit() and line[0] != "0"]
                self.batch_sizes.append(len(listed))
                self._truncated = len(listed) > 2
                if self._truncated:
                    return '{"rows": [{"label": "X", "measurements": [{"value'
                rows = [{"label": f"S{line.split('.')[0]}", "statement": line,
                         "measurements": [{"property_fom": "coulombic_efficiency",
                                           "value": 99.0, "unit": "%"}]}
                        for line in listed]
                return json.dumps({"rows": rows, "warnings": []})

        llm = CappedLLM()
        sentences = [f"Cell {i} reached a coulombic efficiency of 99%." for i in range(5)]
        result = mine_statements(sentences, llm=llm, batch_size=5)
        assert llm.batch_sizes[0] == 5
        assert len(result["rows"]) == 5
        assert all(size <= 5 for size in llm.batch_sizes)

    def test_the_context_sentence_is_not_mined_twice(self):
        class EagerLLM:
            def predict(self, prompt):
                listed = [line.split(") ", 1)[-1] if line.startswith("0.") else line[3:]
                          for line in prompt.splitlines()
                          if line[:2].rstrip(".").isdigit()]
                rows = [{"label": "X", "statement": text,
                         "measurements": [{"property_fom": "capacity_retention",
                                           "value": 80, "unit": "%"}]} for text in listed]
                return json.dumps({"rows": rows})

        sentences = [f"Cell {i} kept 80% capacity retention after 100 cycles." for i in range(4)]
        result = mine_statements(sentences, llm=EagerLLM(), batch_size=2)
        assert [row["statement"] for row in result["rows"]] == sentences

    def test_a_prefix_converted_without_its_unit_is_undone(self):
        m = normalize_measurement({"property_fom": "ionic_conductivity", "value": 5.3e-05,
                                   "unit": "mS/cm", "value_as_stated": "0.053 mS cm−1"})
        assert m["value"] == 0.053 and m["canonical_value"] == pytest.approx(5.3e-05)
        converted = normalize_measurement({"property_fom": "ionic_conductivity",
                                           "value": 5.3e-05, "unit": "S/cm",
                                           "value_as_stated": "0.053 mS cm−1"})
        assert converted["value"] == 5.3e-05

    def test_decimals_and_formulas_are_not_split(self):
        text = "It dissolves 1.2 M LiFSA. LiNi0.8Mn0.1Co0.1O2 cathodes."
        assert split_sentences(text) == ["It dissolves 1.2 M LiFSA.", "LiNi0.8Mn0.1Co0.1O2 cathodes."]


# ── Knowledge graph ────────────────────────────────────────────────────────

def _series(label="PEO/LiTFSI + LLZO"):
    return {
        "label": label, "panel": "main", "inherited": [],
        "battery_chemistry": ["lithium-metal"], "battery_chemistry_as_stated": ["Li metal"],
        "cell_components": {"cathode": None, "anode": None, "binder": None,
                            "separator": None, "current_collector": None,
                            "counter_or_reference_electrode": None,
                            "other": [{"name": "LLZO", "form": "nanofiber"}]},
        "electrolyte": {"solvents": [{"name": "PEO", "amount": 1.0, "unit": "v:v"}],
                        "salts": [{"name": "LiTFSI", "concentration": None, "unit": None}],
                        "additives": []},
        "conditions": {"C_rate": None, "current_density": None,
                       "voltage_range": None, "temperature": None},
        "data_points": [{"x": 1, "y": 150}, {"x": 100, "y": 120}],
        "property_fom": ["specific_capacity"], "x_quantity": "cycle_number",
    }


def _document(with_figure=True, with_table=True):
    doc = {"doi": "10.1002/advs.202201718", "provider": "wiley", "title": "Ionic Conduction",
           "text_extraction": [], "graph_digitization": {}}
    if with_figure:
        doc["graph_digitization"] = {"Figure8": {
            "schema_version": 5, "method": "vlm", "source": "Figure8.png",
            "target_panels": ["b"],
            "shared": {"battery_chemistry": [], "battery_chemistry_as_stated": [],
                       "cell_components": {"other": []},
                       "electrolyte": {"solvents": [], "salts": [], "additives": []},
                       "conditions": {}},
            "panels": {"main": {"y_label": "Capacity", "y_unit": "mAh/g", "x_label": "Cycle",
                                "x_unit": "", "property_fom": ["specific_capacity"],
                                "property_fom_as_stated": ["Capacity"],
                                "x_quantity": "cycle_number"}},
            "series": [_series()], "warnings": []}}
    if with_table:
        doc["table_extraction"] = [_records([{
            "label": "3D LLZO nanofibers",
            "cell_components": {"other": [{"name": "LLZO", "form": "nanofiber"}]},
            "cited_reference": "[104]", "is_this_work": False,
            "measurements": [
                {"property_fom": "ionic_conductivity", "value": "3.2 × 10−4",
                 "unit": "S cm−1", "value_as_stated": "3.2 × 10−4",
                 "conditions": {"temperature": {"value": 30, "unit": "°C"}}},
                {"property_fom": "transference_number", "value": 0.33}],
        }], shared={"battery_chemistry": ["lithium-metal"],
                    "electrolyte": {"solvents": [{"name": "PEO"}],
                                    "salts": [{"name": "LiTFSI"}], "additives": []}})]
    return doc


class TestKnowledgeGraph:
    def test_a_measurement_carries_its_value_directly(self):
        g = build_paper_graph(_document(with_figure=False))
        measurements = list(g.subjects(RDF.type, ALIME.Measurement))
        assert len(measurements) == 2
        conductivity = next(
            m for m in measurements
            if (m, ALIME.measuresProperty, None) in g
            and any("ionic_conductivity" in str(o)
                    for o in g.objects(m, ALIME.measuresProperty)))
        assert g.value(conductivity, ALIME.value).toPython() == pytest.approx(0.00032)
        assert str(g.value(conductivity, ALIME.unitLabel)) == "S/cm"
        assert g.value(conductivity, ALIME.canonicalValue).toPython() == pytest.approx(0.00032)
        assert str(g.value(conductivity, ALIME.canonicalUnit)) == "S/cm"

    def test_the_value_survives_without_an_x_axis(self):
        """The reason a row is not modelled as a one-point series."""
        g = build_paper_graph(_document(with_figure=False))
        values = [o.toPython() for _s, o in g.subject_objects(ALIME.value)]
        assert pytest.approx(0.00032) in values
        assert 0.33 in values

    def test_a_table_row_and_a_curve_of_the_same_cell_merge(self):
        g = build_paper_graph(_document())
        cells = list(g.subjects(RDF.type, ALIME.Cell))
        assert len(cells) == 1
        sources = {str(o) for o in g.objects(cells[0], ALIME.extractionSource)}
        assert sources == {"figure", "table"}
        assert len(list(g.objects(cells[0], ALIME.hasMeasurement))) == 2
        assert len(list(g.subjects(ALIME.testedCell, cells[0]))) == 1

    def test_the_table_node_records_its_provenance(self):
        g = build_paper_graph(_document(with_figure=False))
        tables = list(g.subjects(RDF.type, ALIME.Table))
        assert len(tables) == 1
        assert str(g.value(tables[0], ALIME.tableNumber)) == "3"
        assert str(g.value(tables[0], ALIME.imageFile)) == "Table3_p11.png"

    def test_a_quoted_row_is_not_attributed_to_this_paper(self):
        g = build_paper_graph(_document(with_figure=False))
        measurement = next(iter(g.subjects(RDF.type, ALIME.Measurement)))
        assert str(g.value(measurement, ALIME.citedReference)) == "[104]"
        assert g.value(measurement, ALIME.isThisWork).toPython() is False

    def test_measurement_conditions_become_a_protocol(self):
        g = build_paper_graph(_document(with_figure=False))
        protocols = list(g.subjects(RDF.type, ALIME.TestProtocol))
        assert protocols
        assert any((None, ALIME.underProtocol, p) in g for p in protocols)

    def test_a_document_without_records_is_unchanged(self):
        """The default --sources figures must produce exactly what it did before."""
        with_records = build_paper_graph(_document())
        without = build_paper_graph(_document(with_table=False))
        assert len(list(without.subjects(RDF.type, ALIME.Measurement))) == 0
        assert len(list(without.subjects(RDF.type, ALIME.Table))) == 0
        assert len(without) < len(with_records)

    def test_a_malformed_record_set_is_a_warning_not_a_crash(self):
        doc = _document(with_figure=False)
        doc["table_extraction"] = ["not a dict", {"rows": "not a list"}, None]
        graph = build_paper_graph(doc)
        assert len(list(graph.subjects(RDF.type, ALIME.Measurement))) == 0

    def test_the_graph_conforms_to_the_shapes(self):
        pyshacl = pytest.importorskip("pyshacl")
        from libs.kg import validate_graph

        report = validate_graph(build_paper_graph(_document()))
        violations = [r for r in report.get("results", [])
                      if r.get("severity", "").endswith("Violation")]
        assert not violations, json.dumps(violations, indent=2)[:2000]


def test_table_context_keeps_the_cell_build_this_table_uses():
    from libs.table.miner import context_block, select_context
    li = 'Li cells: Cu foil and Li foil were separated by Celgard 2325 wetted with 40 µL of electrolyte.'
    mg = ('For coin cells, used for all average coulombic efficiency (ACE) measurements, Mg foil was the counter '
          'electrode, with a glass microfiber separator wetted with 80 µL of electrolyte.')
    filler = '\n'.join(f'Step {i}: the powder was milled, dried and sieved before use in batch {i}.' for i in range(200))
    context = f'{li}\n{filler}\n{mg}'
    focus = 'Table S5. Average Coulombic efficiency as a function of current density. ACE cell 1 (%)'
    chosen = select_context(context, focus, 1000)
    # Both builds, so that the one for this table can be told from the other.
    assert mg in chosen and li in chosen and len(chosen) <= 1000
    # A table that shares no word with either still gets them.
    assert li in select_context(context, 'Table S2. Raw data.', 1000)
    assert select_context('short text', focus) == 'short text'
    assert mg in context_block(context, focus=focus) and context_block('') == ''
