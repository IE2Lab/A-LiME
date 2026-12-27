import io
import logging
from collections import defaultdict

import pymupdf
import regex
from chemdataextractor.doc import Paragraph
from chemdataextractor.reader import PdfReader as CdeReader
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import dict_value
from pdfminer.psparser import PSSyntaxError

from .reader_meta import Reader
from .error import ReaderError
from .pdf_glyphs import install_pdfminer_hook

# RSC/Elsevier symbol fonts otherwise come out as "(cid:3)" and stray letters.
install_pdfminer_hook()

logger = logging.getLogger(__name__)


def _info_is_malformed(data):
    """Whether pdfminer rejects this PDF because of its document Info dictionary."""
    document = PDFDocument.__new__(PDFDocument)
    try:
        document.__init__(PDFParser(io.BytesIO(data)))
    except PSSyntaxError:
        # The xref tables are loaded before Info is read, so ask for Info alone.
        for xref in document.xrefs:
            try:
                dict_value(xref.get_trailer().get('Info', {}))
            except PSSyntaxError:
                return True
    return False


def _without_info(data):
    """An in-memory copy of the PDF with no Info dictionary; the pages are unchanged."""
    with pymupdf.open(stream=data, filetype='pdf') as doc:
        doc.xref_set_key(-1, 'Info', 'null')
        # Keep any encryption, so its text extraction permission still applies.
        return doc.tobytes(garbage=1, encryption=pymupdf.PDF_ENCRYPT_KEEP)


def parse_ignoring_bad_info(parse, data):
    """``parse(data)`` for a pdfminer-based parser of PDF bytes, retried without the
    Info dictionary when that is what fails.

    Repository cover sheets can carry an Info dictionary with invalid syntax.
    It holds only metadata, but pdfminer refuses the whole file over it.
    """
    try:
        return parse(data)
    except Exception as error:
        # ChemDataExtractor wraps pdfminer's error in its own.
        syntax_error = isinstance(error, PSSyntaxError) or isinstance(error.__context__, PSSyntaxError)
        if not (syntax_error and _info_is_malformed(data)):
            raise
        logger.warning('Ignoring a malformed PDF Info dictionary; the text is unaffected.')
        return parse(_without_info(data))


class CDEPdfReader(Reader):
    suffix = '.pdf'
    
    @classmethod
    def parsing(cls, file):
        try:
            with open(file, 'rb') as f_cde:
                # Called directly because Document.from_file discards the reader's own error.
                doc = parse_ignoring_bad_info(CdeReader().readstring, f_cde.read())
            elements = [para for para in doc.elements if isinstance(para, Paragraph)]
        except Exception as error:
            raise ReaderError('ChemDataExtractor does not work. Please check your file.') from error

        if not elements:
            raise ReaderError('There are no paragraph in paper')
        return elements

    @classmethod
    def get_metadata(cls, file):
        metadata = defaultdict(type(None))
        elements = cls.parsing(file)
        
        for element in elements:
            text = element.text
            if regex.search(r"(?i)\bdoi\b", text):
                doi_search = regex.search(r"\b\d\d\.\d\d\d\d/\S+", text)
                if doi_search:
                    metadata['doi'] = doi_search.group()
                    return metadata

        return metadata
