"""Prompt text for solubility: the shared extraction rule and the two photo prompts.

``SOLUBILITY_RULES`` is appended to the table and in-text prompts so a
solubility is recorded the same way wherever it is printed. It contains no
braces, so it can sit inside a ``str.format`` template.
"""

SOLUBILITY_RULES = """
**Solubility**
- How much of a salt (or a liquid) dissolves in a solvent or an electrolyte is
  property_fom "solubility". Its subject is an electrolyte_formulation: the
  solvent(s) it dissolves in go under electrolyte.solvents (with their ratio
  when mixed) and the dissolved species under salts (additives for a
  non-salt) with its own concentration left null. The measured value is that
  concentration; keep its unit as printed (M, m, g/100 mL, g/100 g, wt%, mol%).
- On a solubility measurement add two fields: "solute", the name of the
  dissolved species, and "basis": "solvent" when the amount is per amount of
  solvent (g per 100 mL of solvent, g/100 g solvent, mol/kg), "solution" when
  it is per amount of solution (M, g per litre of solution, wt%), null when
  the source does not say which.
- A concentration the species is merely shown to dissolve at ("fully
  dissolved at 2 M", "soluble up to 4 M") is a lower bound: qualifier
  "minimum". A concentration at which solid remains or the liquids separate
  ("precipitate at 3 M", "1 M could not be prepared") is an upper bound:
  qualifier "maximum". A stated saturation concentration has qualifier null.
- The salt concentration of an ordinary electrolyte recipe ("1 M LiPF6 in
  EC/DMC") is NOT a solubility.
"""

# One call per paper: every caption that passed the deterministic gate.
PROMPT_PHOTO_CAPTIONS = SOLUBILITY_RULES + """
You are reading figure captions from a battery/electrolyte paper. The
figures below are photographs of vials or mixtures that show whether a salt
(or liquid) dissolved at a stated concentration. Using ONLY the caption and
the sentences quoted with it, emit one record per photographed mixture whose
outcome the text states.

{context_block}

**Figures**
{figures}

**Rules**
- Emit a record ONLY when the text states both the mixture (what was added
  to which solvent, at what concentration) and the outcome (dissolved /
  clear / homogeneous, or undissolved / precipitate / turbid / phase
  separated). Do not guess an outcome from general knowledge. If the text
  does not state it, emit nothing for that photograph.
- Each record has one "solubility" measurement whose value is the
  concentration shown, with qualifier "minimum" if it dissolved and
  "maximum" if it did not, and "observation" set to "dissolved" or
  "undissolved".
- "figure" is the figure number exactly as given below; "panel" is the
  panel letter the photograph belongs to (null for a single-panel figure).
- "statement" is the caption or sentence the record rests on, verbatim.

**Output format** — return valid JSON and nothing else:
{{
  "rows": [
    {{
      "label": "<the mixture, e.g. 3 M NaFSI in DME>",
      "figure": "<figure number>",
      "panel": "<panel letter or null>",
      "subject": {{"type": "electrolyte_formulation", "name": "<the mixture>"}},
      "statement": "<verbatim caption or sentence>",
      "electrolyte": {{"solvents": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}],
                      "salts": [{{"name": "<string>", "concentration": null, "unit": null}}],
                      "additives": [], "fillers": []}},
      "conditions": {{"temperature": null}},
      "measurements": [
        {{"property_fom": "solubility", "property_as_stated": "<as written>",
          "value": <number>, "unit": "<string>", "value_as_stated": "<as written>",
          "solute": "<dissolved species>", "basis": <"solvent", "solution" or null>,
          "qualifier": <"minimum" or "maximum">,
          "observation": <"dissolved" or "undissolved">}}
      ]
    }}, ...
  ],
  "warnings": []
}}

If no photograph has a stated mixture and outcome, return:
{{"rows": [], "warnings": ["No stated dissolution outcome"]}}
"""

# One call per figure that produced a record: the cross-check only.
PROMPT_PHOTO_CHECK = """You are looking at a figure from a chemistry paper that contains \
photographs of vials or containers holding liquid mixtures.

For each panel listed below, say what the liquid in the photograph looks like:
- "clear": one transparent, homogeneous liquid with no visible solid.
- "undissolved": visible solid, powder, crystals or sediment in the liquid.
- "turbid": cloudy, milky or opaque liquid.
- "phase_separated": two liquid layers.
- "unclear": the panel is not a photograph of a liquid, or it cannot be judged.

Panels to judge: {panels}

Judge only what is visible. Reflections, labels, stir bars and the glass \
itself are not undissolved solid. If you are not sure, answer "unclear".

Return valid JSON and nothing else, on one line:
{{"panels": {{"<panel>": "<clear|undissolved|turbid|phase_separated|unclear>", ...}}}}
"""

__all__ = ["PROMPT_PHOTO_CAPTIONS", "PROMPT_PHOTO_CHECK", "SOLUBILITY_RULES"]
