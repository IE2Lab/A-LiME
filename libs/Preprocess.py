import json
import re
from pathlib import Path
from libs.reader import CDEPdfReader, ElsevierXmlReader, GeneralXmlReader
from libs.reader.pdf_glyphs import clean_pdf_text
from chemdataextractor.doc import Paragraph, Heading, Title

class Preprocessing:
    def __init__(self, file_path, provider='elsevier', image_base_dir=None, paper_image_dir=None):
        """
        Parameters
        ----------
        file_path : str
            Path to the paper file (XML or PDF).
        provider : str
            Publisher identifier: ``'elsevier'``, ``'wiley'``, or ``'springer'``.
            Controls which XML reader is used.
        image_base_dir : str or Path or None
            Base directory containing per-paper image folders.
            Defaults to ``'./<provider>_LMB_image'`` for backwards compatibility.
        paper_image_dir : str or Path or None
            Explicit path to the per-paper image directory. If provided,
            overrides the stem-based derivation from ``image_base_dir``.
        """
        self.file_path = file_path
        self.provider = provider
        self.image_base_dir = Path(image_base_dir) if image_base_dir else Path(f'./{provider}_LMB_image')
        self._paper_image_dir = Path(paper_image_dir) if paper_image_dir else None
        self.reader = self.load_reader()
        self.caption = self.get_caption()
        self.paras = self.parsing()
        self.texts = self.get_texts()
        self.metadata = self.get_metadata()
        self.experimental_texts = self.get_experimental_texts()
        self.electrolyte_statements = self.get_electrolyte_statements()

    def get_image_path(self):
        if self._paper_image_dir:
            image_path = self._paper_image_dir
        else:
            image_path = self.image_base_dir / Path(self.file_path).stem
        if not image_path.exists(): 
            raise FileNotFoundError(f"No such file or directory: '{image_path}'")
        return image_path
    
    def check_file_type(self): #pdf or xml
        if self.file_path.endswith('.pdf'):
            return 'pdf'
        elif self.file_path.endswith('.docx'):
            return 'docx'
        elif self.file_path.endswith('.xml'):
            return 'xml'
        else:
            raise ValueError('File type not supported.')
        
    def load_reader(self):
        file_type = self.check_file_type()
        if file_type == 'pdf':
            return CDEPdfReader()
        elif file_type == 'docx':
            from libs.supplementary.documents import DocxReader
            return DocxReader()
        elif file_type == 'xml':
            # Elsevier XML uses ce: namespaced tags; Springer/others use JATS
            if self.provider == 'elsevier':
                return ElsevierXmlReader()
            else:
                return GeneralXmlReader()
        
    def get_caption(self):
        image_path = self.get_image_path()
        caption_json_dir = image_path / Path('captions.json')
        with open(caption_json_dir, 'r') as f:
            caption_json = json.load(f)
        captions = ''
        for caption_dict in caption_json:
            captions += '{{' + caption_dict['label'] + '. ' + caption_dict['caption'] + '}} ' + '\n '
        return captions           

    def parsing(self):
        return self.reader.parsing(self.file_path)
        
    def get_metadata(self):
        return self.reader.get_metadata(self.file_path)
    
    def get_title(self):
        return self.metadata['title']
        
    def get_texts(self):
        texts = [paragraph.text for paragraph in self.paras]
        if self.check_file_type() == 'pdf':
            # "Cou-\nlombic eﬃciencies" must read "Coulombic efficiencies"
            # for any phrase matching downstream to find it.
            texts = [clean_pdf_text(text) for text in texts]
        return texts
    
    def get_headings(self):
        return [element.text for element in self.paras if isinstance(element, Heading)]

    def extract_headings(self):
        headings = self.get_headings()
    
        start_keywords = ["exp", "method", "material"]
        end1_keywords = ["result", "acknowledge", "conclus", "supplement", "credit", "discussion"]
        end2_keywords = ["references", "reference"]

        start_heading = next((h for h in headings if any(kw in h.lower() for kw in start_keywords) and len(h) <= 35), None)
        if start_heading != None:
            if "supple" in start_heading.lower():
                start_heading = None                

        if start_heading:
            start_index = headings.index(start_heading)
            end1_heading = next((h for h in headings[start_index+1:]
                                if h.lower() in end2_keywords or any(kw in h.lower() for kw in end1_keywords)), None)
        
        else:
            end1_heading = None
        return start_heading, end1_heading

    def get_experimental_texts(self):
        start_heading, end_heading = self.extract_headings()
        experimental_texts = []
        capture_text = False
        current_text = ""
    
        for element in self.paras:
            if isinstance(element, Heading):
                if element.text == start_heading:
                    capture_text = True
                    continue
                elif element.text == end_heading:
                    if current_text:
                        experimental_texts.append(current_text)
                    break
                elif capture_text:
                    if capture_text != "":
                        experimental_texts.append(current_text)
                    else:
                        pass
                    current_text = element.text + '.'
    
            elif capture_text and isinstance(element, Paragraph):
                current_text += " " + element.text       

        if not experimental_texts:
            fallback = self.keyword_experimental_fallback()
            if fallback:
                print("Heading-based experimental-section detection failed; "
                      f"using keyword fallback ({len(fallback)} paragraphs).")
                return fallback
            print("Check start and end heading")
            return
        return experimental_texts

    # Phrases that describe how a cell was built or what it was built from.
    # "electrolyte" alone is deliberately absent: it appears throughout the
    # results discussion and on its own selects most of the paper.
    _EXPERIMENTAL_MARKERS = (
        'coin cell', 'pouch cell', 'cr2032', 'cr2025', '2032', 'glovebox',
        'glove box', 'celgard', 'separator', 'binder', 'slurry',
        'current collector', 'were assembled', 'was assembled', 'dissolved in',
        'counter electrode', 'reference electrode', 'working electrode',
        'purchased from', 'weight ratio', 'wt%', 'mass ratio', 'vol%',
        'volume ratio', 'electrolyte was', 'electrolyte consisted',
        'as the electrolyte', 'molar ratio', 'argon-filled', 'ar-filled',
    )

    def keyword_experimental_fallback(self, max_paragraphs=25, min_chars=200):
        """Collect experimental-looking paragraphs when heading detection fails.

        PDF parsing (the Wiley/OpenAlex path) often loses section headings, so
        ``extract_headings`` finds nothing and the electrolyte/cell-assembly
        text is never mined.

        ``All_ExperimentalMiner`` issues at least one LLM call per returned
        paragraph, so this ranks candidates by how many distinct experimental
        markers they contain and returns only the strongest ``max_paragraphs``
        (in document order) rather than everything that matches once.
        """
        scored = []
        for position, text in enumerate(self.texts):
            if len(text) < min_chars:
                continue
            lowered = text.lower()
            score = sum(1 for kw in self._EXPERIMENTAL_MARKERS if kw in lowered)
            if score >= 2:
                scored.append((score, position, text))

        if not scored:
            return None

        scored.sort(key=lambda item: (-item[0], item[1]))
        top = sorted(scored[:max_paragraphs], key=lambda item: item[1])
        return [text for _, _, text in top]

    # Sentences that state a composition: "1 M LiPF6 in EC/DMC (1:1 v/v)",
    # "with 2 wt% FEC", "EC:DEC = 3:7 by volume", "6 M KOH aqueous electrolyte".
    _QUANTITY_RE = re.compile(
        r"\d+(?:[.,]\d+)?\s*(?:M\b|m\b|mM\b|mol\s*/?\s*(?:L|kg|dm)|wt\.?\s*%|vol\.?\s*%|mol\s*%|"
        r"v\s*/\s*v|w\s*/\s*w|\s*[:：]\s*\d)"
    )
    _ELECTROLYTE_CUE_RE = re.compile(
        r"electrolyte|dissolv|solvent|salt|additive|ionic liquid|\bILs?\b|eutectic|"
        r"\b(?:TFSI|FSI|BF4|PF6|ClO4|OTf|DFOB|BOB|EMIM|BMIM|Pyr1[34]|Pip1[34])\b", re.IGNORECASE)
    _TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9()·\-]{2,}")

    @staticmethod
    def _mentions_known_electrolyte_chemical(sentence):
        """True if any token is a solvent/salt the local SMILES table knows.

        Catches composition sentences whose only cue is the chemical itself,
        e.g. "4 M EMIMBF4/AN achieved the highest ..." (no "electrolyte" word).
        """
        try:
            from libs.SMILES.local_lookup import lookup_local_smiles
        except Exception:
            return False
        for token in Preprocessing._TOKEN_RE.findall(sentence):
            for part in re.split(r"[/:]", token):
                if len(part) >= 3 and lookup_local_smiles(part):
                    return True
        return False

    def get_electrolyte_statements(self, max_statements=15, max_chars=600):
        """Sentences from anywhere in the paper that state an electrolyte composition.

        Solvent ratios and salt concentrations are usually written once, in
        the experimental section, far from the figure they apply to. The VLM
        only sees figure-adjacent paragraphs plus whatever experimental text
        was detected, so these sentences are collected separately and handed
        to it explicitly. A sentence qualifies when it contains a quantity
        (concentration, percentage or ratio) and an electrolyte cue word.
        """
        seen = set()
        statements = []
        for text in self.texts:
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z(\[])", text):
                sentence = re.sub(r"\s+", " ", sentence).strip()
                if not (20 <= len(sentence) <= max_chars):
                    continue
                if not self._QUANTITY_RE.search(sentence):
                    continue
                if not (self._ELECTROLYTE_CUE_RE.search(sentence)
                        or self._mentions_known_electrolyte_chemical(sentence)):
                    continue
                key = sentence.lower()
                if key in seen:
                    continue
                seen.add(key)
                statements.append(sentence)
                if len(statements) >= max_statements:
                    return statements
        return statements
