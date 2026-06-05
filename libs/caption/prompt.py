# Prompts for CaptionMiner
PROMPT_CAPTION = """You are a battery expert analyzing scientific literature.
Your task is to identify the figure numbers and graph labels (e.g., 'a', 'b', 'c') that represent cycling performance graphs (such as cycle life, capacity vs cycle number, coulombic efficiency, capacity retention, or rate capability curves).

Here are the figure captions of the paper:
{captions}

Return a JSON array of arrays, where each inner array contains the figure number (as a string) and the graph label (as a string).
For example, if Figure 2b, 2c and Figure 4a show cycling performance, return:
[["2", "b"], ["2", "c"], ["4", "a"]]

Only return the JSON list, nothing else. If none of the figures represent cycling performance, return an empty list: [].
"""

PROMPT_FIGURE = ""
