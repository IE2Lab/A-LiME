from .pdf import CDEPdfReader
from .html import CDEHtmlReader
from .xml import ElsevierXmlReader, GeneralXmlReader, CDEXmlReader
from .error import ReaderError

Default_readers = {'.html': CDEHtmlReader, '.pdf': CDEPdfReader, '.xml': CDEXmlReader}

# Provider-to-XML-reader mapping for multi-publisher support
Provider_xml_readers = {
    'elsevier': ElsevierXmlReader,
    'springer': GeneralXmlReader,
    'wiley': None,  # Wiley uses PDF, not XML
}
