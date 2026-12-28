import re

from langchain.prompts import PromptTemplate
from libs.llm import build_text_llm, parse_last_llm_json
from .prompt import PROMPT_CAPTION, PROMPT_FIGURE

# Added to the prompt when the first reply could not be read.
RETRY_NOTE = """

Your previous reply could not be parsed. Reply with one JSON array and nothing
else: no explanation, no reconsidering in the reply, no second array.
"""


_FIGURE_PANEL_RE = re.compile(r"(?:fig(?:ure)?\.?\s*)?(S?\d+)\s*\(?([a-z])?\)?", re.I)


def parse_figure_panels(value) -> list[list[str]]:
    """``"2a, 5b, 10"`` -> ``[["2", "a"], ["5", "b"], ["10", ""]]``.

    Figures a user asks for by name, in the form of ``CaptionMiner.index``; an
    empty label is the whole figure. Raises ``ValueError`` on anything else.
    """
    parts = value.split(",") if isinstance(value, str) else list(value or [])
    panels = []
    for part in (str(p).strip() for p in parts):
        if not part:
            continue
        match = _FIGURE_PANEL_RE.fullmatch(part)
        if not match:
            raise ValueError(f"{part!r} is not a figure or panel; write e.g. '2a,5b,10'.")
        panel = [match.group(1).upper(), (match.group(2) or "").lower()]
        if panel not in panels:
            panels.append(panel)
    return panels


class CaptionMiner:
    """Picks the figure panels worth digitizing from a paper's captions.

    ``error`` is ``None`` when the model's answer was read, including when it
    answered that no panel qualifies; otherwise it says why there is no answer.
    Callers must not report the latter as "the paper has no target figures".
    """

    def __init__(self, captions, openai_api_key=None, llm=None):
        self.captions = captions
        self.openai_api_key = openai_api_key
        self.llm = llm or build_text_llm(openai_api_key=self.openai_api_key)
        self.index = self.get_cycle_figure_index()
        
        if not self.index:
            self.cycle_figure_index = None
        else:
            self.cycle_figure_index = self.index

    def add_panels(self, panels):
        """Add panels the user asked for to the ones picked from the captions."""
        self.index = [*self.index, *(p for p in panels if p not in self.index)]
        self.cycle_figure_index = self.index or None

    def get_cycle_figure_index(self):
        self.error = None
        try:
            prompt = PromptTemplate.from_template(PROMPT_CAPTION).format(captions=self.captions)
            for attempt_prompt in (prompt, prompt + RETRY_NOTE):
                output = self.llm.predict(attempt_prompt)
                index_list = parse_last_llm_json(
                    output, accept=lambda value: isinstance(value, list) and all(
                        isinstance(item, (list, dict)) for item in value))
                if index_list is not None:
                    index = self._normalize_index(index_list)
                    if index or not index_list:
                        self.error = None
                        return index
                self.error = f"response was not usable JSON. First 300 chars: {str(output)[:300]!r}"
                print(f"Error in CaptionMiner: {self.error}")
        except Exception as e:
            self.error = str(e) or type(e).__name__
            print(f"Error in CaptionMiner: {self.error}")
        return []

    def _normalize_index(self, index_list):
        """Coerce whatever the LLM returned into a clean list of
        ``[figure_num, graph_label]`` pairs.

        Different backends/models are inconsistent about following the
        "array of 2-element arrays" instruction exactly — some add a third
        explanatory element, some return objects instead of arrays. Rather
        than let a malformed entry blow up every downstream consumer that
        does ``for figure_num, graph_label in index``, we normalize once
        here and skip/repair anything that doesn't fit.
        """
        normalized = []
        for item in index_list or []:
            figure_num = graph_label = None
            if isinstance(item, dict):
                figure_num = item.get('figure_num') or item.get('figure') or item.get('figure_number')
                graph_label = item.get('graph_label') or item.get('label')
            elif isinstance(item, (list, tuple)):
                if len(item) < 2:
                    print(f"Warning: skipping malformed CaptionMiner entry {item!r} (expected at least 2 values)")
                    continue
                figure_num, graph_label = item[0], item[1]
                if len(item) > 2:
                    print(f"Warning: CaptionMiner entry {item!r} has extra values; using the first two ({figure_num!r}, {graph_label!r})")
            else:
                print(f"Warning: skipping malformed CaptionMiner entry {item!r}")
                continue

            if figure_num is None or graph_label is None:
                print(f"Warning: skipping malformed CaptionMiner entry {item!r} (missing figure number or graph label)")
                continue

            normalized.append([str(figure_num), str(graph_label)])
        return normalized
