import json
from langchain.prompts import PromptTemplate
from libs.llm import build_text_llm
from .prompt import PROMPT_CAPTION, PROMPT_FIGURE

class CaptionMiner:
    def __init__(self, captions, openai_api_key=None, llm=None):
        self.captions = captions
        self.openai_api_key = openai_api_key
        self.llm = llm or build_text_llm(openai_api_key=self.openai_api_key)
        self.index = self.get_cycle_figure_index()
        
        if not self.index:
            self.cycle_figure_index = None
        else:
            self.cycle_figure_index = self.index

    def get_cycle_figure_index(self):
        try:
            prompt = PromptTemplate.from_template(PROMPT_CAPTION)
            output = self.llm.predict(prompt.format(captions=self.captions))
            
            # Clean output if it contains markdown formatting
            output = output.strip()
            if output.startswith("```json"):
                output = output.replace("```json", "", 1)
            if output.endswith("```"):
                output = output[:-3]
            output = output.strip()
            
            index_list = json.loads(output)
            return self._normalize_index(index_list)
        except Exception as e:
            print(f"Error in CaptionMiner: {e}")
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
