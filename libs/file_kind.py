"""Tell a document's type from its name, or from its first bytes.

Downloads can keep a server's generic filename ("f.txt" from Elsevier's object
API) whose extension says nothing about the content, so every reader that
dispatches on the type asks here instead of trusting the suffix alone.
"""

from pathlib import Path

_KNOWN = {'.pdf': 'pdf', '.docx': 'docx', '.xml': 'xml'}


def document_kind(path):
    """'pdf', 'docx', 'xml', or None when neither name nor content says."""
    path = Path(path)
    kind = _KNOWN.get(path.suffix.lower())
    if kind:
        return kind
    try:
        with path.open('rb') as handle:
            head = handle.read(1024)
    except OSError:
        return None
    if head.startswith(b'%PDF-'):
        return 'pdf'
    if head.startswith(b'PK'):
        import zipfile
        try:
            with zipfile.ZipFile(path) as archive:
                return 'docx' if 'word/document.xml' in archive.namelist() else None
        except (OSError, zipfile.BadZipFile):
            return None
    if head.lstrip().startswith(b'<'):
        return 'xml'
    return None
