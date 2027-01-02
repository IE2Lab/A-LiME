"""Bounded DOCX text/table/image reading; no Office execution or external links.

WordprocessingML structure: https://learn.microsoft.com/en-us/office/open-xml/word/structure-of-a-wordprocessingml-document
"""
import io
import json
import posixpath
import re
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
NS = {'w': W, 'r': R}
CAPTION = re.compile(r'^\s*(?:Supplementary\s+)?(?:Figure|Fig\.?)\s*([Ss]?\s*\d+)\s*[.:]?\s*(.*)', re.I | re.S)


def _read(archive, name):
    info = archive.getinfo(name)
    if info.file_size > 50 * 1024**2:
        raise ValueError('DOCX part exceeds size limit')
    return archive.read(name)


def _xml(archive, name):
    return etree.fromstring(_read(archive, name), etree.XMLParser(resolve_entities=False, no_network=True))


# Word stores a text box twice: as DrawingML and as a legacy fallback copy.
_FALLBACK = '{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback'
_TEXT_BOX = f'{{{W}}}txbxContent'


def _text(node, text_boxes=True):
    """The visible text once; ``text_boxes=False`` leaves out text floating over the paragraph."""
    skipped = {_FALLBACK} if text_boxes else {_FALLBACK, _TEXT_BOX}
    parts = []
    for element in node.iter():
        if any(a.tag in skipped for a in element.iterancestors()):
            continue
        if element.tag == f'{{{W}}}t':
            parts.append(element.text or '')
        elif element.tag in {f'{{{W}}}tab', f'{{{W}}}br'}:
            parts.append(' ')
    return re.sub(r'\s+', ' ', ''.join(parts)).strip()


def _opens_superscript(paragraph):
    """Whether the first printed run is a superscript, as in a table footnote's marker."""
    for run in paragraph.iter(f'{{{W}}}r'):
        if ''.join(t.text or '' for t in run.iter(f'{{{W}}}t')).strip():
            align = run.find('w:rPr/w:vertAlign', NS)
            return align is not None and align.get(f'{{{W}}}val') == 'superscript'
    return False


def read_docx(path):
    """Ordered paragraphs and real table cells; stable block IDs replace pages.

    A paragraph that carries text only in a floating text box is marked
    ``floating_text``; one that opens with a superscript marker, ``superscript_start``.
    """
    with ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > 10000 or sum(i.file_size for i in infos) > 500 * 1024**2:
            raise ValueError('DOCX exceeds parser limits')
        root = _xml(archive, 'word/document.xml')
        body = root.find('w:body', NS)
        blocks = []
        for index, element in enumerate(body if body is not None else []):
            kind = etree.QName(element).localname
            if kind not in {'p', 'tbl'}:
                continue
            block = {'id': f'block{index + 1}', 'kind': 'table' if kind == 'tbl' else 'paragraph'}
            if kind == 'tbl':
                rows = []
                previous_cells = []
                for row in element.findall('w:tr', NS):
                    cells = []
                    for cell in row.findall('w:tc', NS):
                        text = ' '.join(_text(p) for p in cell.findall('w:p', NS))
                        span = cell.find('w:tcPr/w:gridSpan', NS)
                        count = int(span.get(f'{{{W}}}val', '1')) if span is not None else 1
                        merge = cell.find('w:tcPr/w:vMerge', NS)
                        if merge is not None and merge.get(f'{{{W}}}val') != 'restart' and len(cells) < len(previous_cells):
                            text = previous_cells[len(cells)]
                        cells.extend([text] * min(100, max(1, count)))
                    rows.append(cells)
                    previous_cells = cells
                block.update(rows=rows, text='\n'.join(' | '.join(row) for row in rows))
            else:
                block['text'] = _text(element)
                if block['text'] and not _text(element, text_boxes=False):
                    block['floating_text'] = True
                if _opens_superscript(element):
                    block['superscript_start'] = True
            block['images'] = element.xpath('.//@r:embed | .//@r:id', namespaces=NS)
            blocks.append(block)
        return blocks


def _flatten(img):
    """RGB copy on white: a bare convert('RGB') drops the alpha channel, which
    turns a transparent plot's background as black as its axes and labels."""
    from PIL import Image
    if 'A' not in img.getbands() and 'transparency' not in img.info:
        return img.convert('RGB')
    rgba = img.convert('RGBA')
    canvas = Image.new('RGB', rgba.size, 'white')
    canvas.paste(rgba, mask=rgba.getchannel('A'))
    return canvas


def prepare_docx(path, directory):
    """Extract caption-associated raster figures and unlabelled structure images."""
    from PIL import Image
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    blocks = read_docx(path)
    captions, diagnostics = [], []
    by_index = {}
    for i, block in enumerate(blocks):
        match = CAPTION.match(block['text']) if block['kind'] == 'paragraph' else None
        if match:
            number = re.sub(r'\s+', '', match.group(1)).upper()
            caption = {'label': f'Figure {number}', 'caption': match.group(2),
                       'original_label': match.group(0)[:match.start(2)].strip(' .:'), 'block': block['id']}
            captions.append(caption)
            by_index[i] = (number, caption)
    # An annotation floating over a figure ("Step 1 (1 mA cm-2)") is not the
    # paragraph beside it, unless the text box holds the caption itself.
    readable = [bool(b['text']) and (i in by_index or not b.get('floating_text')) for i, b in enumerate(blocks)]
    groups = {}
    with ZipFile(path) as archive:
        rels_name = 'word/_rels/document.xml.rels'
        rels = _xml(archive, rels_name) if rels_name in archive.namelist() else []
        relationships = {r.get('Id'): r for r in rels}
        for index, block in enumerate(blocks):
            targets = []
            for rid in block['images']:
                relation = relationships.get(rid)
                if relation is None or relation.get('TargetMode') == 'External' or not relation.get('Type', '').endswith('/image'):
                    continue
                target = posixpath.normpath(posixpath.join('word', relation.get('Target', '')))
                if not target.startswith('word/media/'):
                    continue
                if target not in targets:
                    targets.append(target)
            if not targets:
                continue
            # Ignore blank image paragraphs when finding the neighboring caption.
            following = next((i for i in range(index, len(blocks)) if readable[i]), None)
            previous = next((i for i in range(index - 1, -1, -1) if readable[i]), None)
            nearby = following if following in by_index else previous if previous in by_index else None
            label = 'Figure' + by_index[nearby][0] if nearby is not None else f'Structure{index + 1}'
            if nearby is None:
                captions.append({'label': label, 'caption': ' '.join(blocks[i]['text'] for i in (previous, following) if i is not None),
                                 'block': block['id']})
            for target in targets:
                try:
                    with Image.open(io.BytesIO(_read(archive, target))) as img:
                        if img.width * img.height > 40_000_000:
                            raise ValueError('Image exceeds pixel limit')
                        converted = _flatten(img)
                    # Only once it is readable: Pillow opens an EMF but cannot
                    # convert it, and a figure without images has no size.
                    groups.setdefault(label, []).append(converted)
                except Exception as exc:
                    diagnostics.append({'part': target, 'status': 'unsupported_image', 'error': type(exc).__name__})
        for label, images in groups.items():
            width, height = max(i.width for i in images), sum(i.height for i in images)
            if width * height > 40_000_000:
                diagnostics.append({'figure': label, 'status': 'too_large'})
                continue
            canvas = Image.new('RGB', (width, height), 'white')
            top = 0
            for img in images:
                canvas.paste(img, (0, top)); top += img.height
            canvas.save(directory / f'{label}.png')
    (directory / 'captions.json').write_text(json.dumps(captions, indent=2))
    (directory / 'metadata.json').write_text(json.dumps({'format': 'docx', 'diagnostics': diagnostics}, indent=2))
    return diagnostics


def prepare_structure_pages(path, directory):
    """Expose PDF scheme/structure pages that figure-caption extraction misses.

    Render at most 12 relevant pages among the first 200. These images are only
    candidates for the existing structure classifier/recognizer, not plots.
    """
    import pymupdf
    directory = Path(directory)
    captions_path = directory / 'captions.json'
    captions = json.loads(captions_path.read_text()) if captions_path.exists() else []
    count = 0
    diagnostics = []
    from libs.reader.pdf_glyphs import repair_molar_glyphs
    with pymupdf.open(path) as doc:
        repair_molar_glyphs(doc)
        for index in range(min(200, len(doc))):
            page = doc[index]
            text = page.get_text(sort=True)
            if not re.search(r'\bscheme\s*S?\d+|\b(?:molecular|chemical)\s+structures?\b', text, re.I):
                continue
            if count >= 12:
                diagnostics.append({'status': 'structure_page_limit'})
                break
            label = f'Structure{index + 1}'
            # Bound even unusual oversized PDF page dimensions.
            scale = min(2.0, 2400 / max(page.rect.width, page.rect.height))
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(directory / f'{label}.png')
            captions.append({'label': label, 'caption': text[:3000], 'page': index + 1})
            count += 1
        if len(doc) > 200:
            diagnostics.append({'status': 'pdf_page_limit'})
    captions_path.write_text(json.dumps(captions, indent=2))
    return diagnostics


class DocxReader:
    @classmethod
    def parsing(cls, path):
        from chemdataextractor.doc import Paragraph
        return [Paragraph(b['text']) for b in read_docx(path) if b['text']]

    @classmethod
    def get_metadata(cls, path):
        return {'title': next((b['text'] for b in read_docx(path) if b['text']), None)}
