# Prompts for CaptionMiner
PROMPT_CAPTION = """You are a battery expert analyzing scientific literature.
Your task is to identify the figure numbers and graph labels (e.g., 'a', 'b', 'c') that represent cycling performance graphs (such as cycle life, capacity vs cycle number, coulombic efficiency, capacity retention, or rate capability curves) or graphs of physical/chemical properties of the electrolyte, solvents, or salts (such as ionic conductivity vs temperature/concentration, viscosity, density, or the solubility of a salt or solvent plotted against composition, temperature or concentration). Only plotted graphs count: do not list photographs, schematics or microscopy images, even when their caption mentions one of these properties.

Here are the figure captions of the paper:
{captions}

Return a JSON array of arrays, where each inner array contains the figure number (as a string) and the graph label (as a string).
For example, if Figure 2b, 2c show cycling performance, and Figure 4a shows ionic conductivity, return:
[["2", "b"], ["2", "c"], ["4", "a"]]

Preserve supplementary prefixes: Figure S1 must return "S1", never "1".

Only return the JSON list, nothing else. If none of the figures represent cycling performance or electrolyte properties (ionic conductivity, viscosity, density, solubility), return an empty list: [].
"""

PROMPT_FIGURE = ""
