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
            return index_list
        except Exception as e:
            print(f"Error in CaptionMiner: {e}")
            return []
