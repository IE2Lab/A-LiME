"""Readers take the file type from content when the extension says nothing."""
import io
import zipfile

import pytest

from libs.file_kind import document_kind
from libs.Preprocess import Preprocessing


def office(member):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, 'w') as archive:
        archive.writestr(member, '<x/>')
    return blob.getvalue()


@pytest.mark.parametrize('name,body,expected', [
    ('si.pdf', b'', 'pdf'),
    ('asset__f.txt', b'%PDF-1.7\n', 'pdf'),
    ('asset__f.txt', office('word/document.xml'), 'docx'),
    ('asset__f.txt', office('xl/workbook.xml'), None),
    ('asset__f.txt', b'<?xml version="1.0"?>', 'xml'),
    ('notes.txt', b'plain text', None),
])
def test_document_kind(tmp_path, name, body, expected):
    path = tmp_path / name
    path.write_bytes(body)
    assert document_kind(path) == expected


def test_preprocessing_accepts_pdf_with_generic_name_and_rejects_text(tmp_path):
    reader = Preprocessing.__new__(Preprocessing)
    reader.file_path = str(tmp_path / 'asset__f.txt')
    (tmp_path / 'asset__f.txt').write_bytes(b'%PDF-1.7\n')
    assert reader.check_file_type() == 'pdf'
    (tmp_path / 'asset__f.txt').write_bytes(b'plain text')
    with pytest.raises(ValueError):
        reader.check_file_type()


def test_pdf_reader_parses_pdf_with_generic_name(tmp_path):
    import pymupdf
    from libs.reader.pdf import CDEPdfReader
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), 'Electrolytes were prepared with LiFSI in DME.')
        (tmp_path / 'asset__f.txt').write_bytes(doc.tobytes())
    elements = CDEPdfReader.parsing(str(tmp_path / 'asset__f.txt'))
    assert any('LiFSI' in e.text for e in elements)
