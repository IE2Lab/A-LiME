"""A malformed document Info dictionary must not make a PDF unreadable."""
import re

import pymupdf
import pytest
from pdfminer.psparser import PSSyntaxError

from libs.crawling.wiley_download import _captions_from_plain_text, extract_captions_from_pdf
from libs.reader import pdf as pdf_reader
from libs.reader.error import ReaderError
from libs.reader.pdf import CDEPdfReader

TEXT = 'Electrolytes were prepared with LiFSI in DME.'
# As written by the cover-sheet generator of a university repository: the key's
# "[1]" is read as an array, leaving an odd number of objects in the dictionary.
BAD_ENTRY = b'/CrossMarkDomains[1](rsc.org)'


def write_pdf(path, *, malformed, text=TEXT, **save_options):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), text)
        doc.set_metadata({'title': 'T' * 60})
        info = int(doc.xref_get_key(-1, 'Info')[1].split()[0])
        data = doc.tobytes(**save_options)
    if malformed:
        # Same length, so the cross-reference offsets stay valid.
        data, count = re.subn(
            rb'(?s)(\n%d 0 obj\s*<<)(.*?)(>>\s*endobj)' % info,
            lambda m: m[1] + BAD_ENTRY.ljust(len(m[2])) + m[3], data)
        assert count == 1
    path.write_bytes(data)
    return path


@pytest.fixture
def repairs(monkeypatch):
    """Counts the calls to the repair step, which still runs."""
    calls = []
    original = pdf_reader._without_info
    monkeypatch.setattr(pdf_reader, '_without_info', lambda data: calls.append(1) or original(data))
    return calls


def test_malformed_info_is_ignored_and_the_file_is_untouched(tmp_path, repairs):
    healthy = write_pdf(tmp_path / 'healthy.pdf', malformed=False)
    broken = write_pdf(tmp_path / 'broken.pdf', malformed=True)
    before = broken.read_bytes()
    with pytest.raises(Exception) as normal_parse:
        pdf_reader.CdeReader().readstring(before)
    assert isinstance(normal_parse.value.__context__, PSSyntaxError)

    texts = [e.text for e in CDEPdfReader.parsing(str(broken))]

    assert repairs == [1]
    assert texts == [e.text for e in CDEPdfReader.parsing(str(healthy))] == [TEXT]
    assert broken.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ['broken.pdf', 'healthy.pdf']


def test_healthy_pdf_takes_the_normal_path(tmp_path, repairs, monkeypatch):
    monkeypatch.setattr(pdf_reader, '_info_is_malformed', lambda data: pytest.fail('checked a healthy PDF'))
    CDEPdfReader.parsing(str(write_pdf(tmp_path / 'healthy.pdf', malformed=False)))
    assert repairs == []


def test_other_syntax_errors_are_not_repaired_and_keep_their_cause(tmp_path, repairs):
    path = write_pdf(tmp_path / 'catalog.pdf', malformed=False)
    data, count = re.subn(rb'/Type\s*/Catalog', lambda m: b'/A 1 2'.ljust(len(m[0])), path.read_bytes())
    assert count == 1
    path.write_bytes(data)

    with pytest.raises(ReaderError) as failure:
        CDEPdfReader.parsing(str(path))

    assert repairs == []
    assert isinstance(failure.value.__cause__.__context__, PSSyntaxError)
    assert 'Invalid dictionary construct' in str(failure.value.__cause__)


def test_repair_keeps_the_text_extraction_permission(tmp_path, repairs):
    path = write_pdf(tmp_path / 'protected.pdf', malformed=True, owner_pw='owner',
                     encryption=pymupdf.PDF_ENCRYPT_AES_128, permissions=pymupdf.PDF_PERM_PRINT)
    with pytest.raises(ReaderError) as failure:
        CDEPdfReader.parsing(str(path))
    assert repairs == [1]
    assert 'extraction not allowed' in str(failure.value.__cause__)


def test_plain_text_captions_survive_malformed_info(tmp_path, repairs):
    text = 'Figure 1. Cycling stability of the cells.'
    healthy = write_pdf(tmp_path / 'healthy.pdf', malformed=False, text=text)
    broken = write_pdf(tmp_path / 'broken.pdf', malformed=True, text=text)
    before = broken.read_bytes()

    expected = _captions_from_plain_text(healthy)
    assert repairs == []
    assert [c['label'] for c in expected] == ['Figure 1']
    assert _captions_from_plain_text(broken) == expected
    assert repairs == [1]
    assert broken.read_bytes() == before


def test_pdf_without_captions_survives_malformed_info(tmp_path, repairs):
    # No caption block is found, so the public function reaches the pdfminer fallback.
    assert extract_captions_from_pdf(write_pdf(tmp_path / 'broken.pdf', malformed=True)) == []
    assert repairs == [1]
