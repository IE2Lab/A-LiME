"""Prompt for pulling measured values out of running text.

The sentences reaching this prompt have already been filtered by
``libs.text.statements.harvest`` — each contains a number with a unit and a
cue that it is a material property. The model's job is to decide which of
them actually report a measurement on a named material, and to say whose
result it is: a review sentence such as "Lin et al. developed ... achieving
3.6 x 10-4 S cm-1" is not the reviewing authors' own result.
"""

from libs.figure.cell_design import CELL_DESIGN_JSON, CELL_DESIGN_RULES
from libs.figure.conductivity import CONDUCTIVITY_RULES
from libs.figure.electrodes import ELECTRODE_RULES
from libs.records.subjects import SUBJECT_RULES
from libs.solubility.prompt import SOLUBILITY_RULES

from libs.formulations import FORMULATION_RULES

PROMPT_TEXT_STATEMENTS = FORMULATION_RULES + ELECTRODE_RULES + SUBJECT_RULES + SOLUBILITY_RULES + """\
You are a scientific data extraction assistant reading a battery/electrolyte \
research paper.

Below are sentences from the paper that state a measured value. For each \
sentence that reports a property of a material, electrolyte or cell, emit \
one record describing the material and the value(s) it reports.

{context_block}

**Sentences**:
{statements}

**Rules**
- Emit a record ONLY for a sentence that states an actual measured value for \
a named material or system. Skip sentences that state a target, a general \
range for a class of materials, a value from a figure axis description, or a \
threshold with no material attached.
- A value that merely points to a figure ("comparable Li CE (~99.7%, fig. \
S38)") is still a measured value: emit it. Only axis ranges and tick labels \
count as "a figure axis description".
- A sentence reporting a change "from X to Y" (e.g. "average Li CE increases \
from 99.49% to 99.55%") states TWO measured values: emit one row for the \
starting state and one for the end state, each labelled with what \
distinguishes it (protocol, electrolyte, cycle). The material and cell come \
from the preceding sentences when this one only refers back to them. Never \
emit the difference itself ("increases by 0.06%") as a value.
- "statistic" is "average" for a value averaged over cycles or cells \
("average Li CE", "mean CE"), "median" for a median, else null. "method" is \
how the value was measured when the paper says so (e.g. "modified Aurbach \
method" for a Li||Cu Coulombic efficiency test), else null.
- "label" is the material or system the value belongs to, as named in the \
sentence (e.g. "PEO/LiTFSI with nanoporous polyimide").
- Sentences are numbered in document order. A sentence that leans on the \
one before it ("Among these electrolytes, A (99.5%) and B (98.4%) achieve \
higher CE") takes its cell, property and conditions from that sentence; \
emit one record per material it names. A sentence numbered 0 is only that \
context: never emit a record for it. Likewise a "(context only -- the text \
before it: ...)" line under a sentence is the paper's text just before it, \
given to name the cells, materials or protocols the sentence refers to: use \
it for labels and metadata, never emit a record for its own values.
- A "(context only -- caption of the cited figure: ...)" line under a \
sentence is the caption of the figure it points to ("As shown in Fig. 4b, \
..."). Test conditions the sentence itself does not state (temperature, \
current density, C-rate, voltage range) come from that caption's \
description of the cited panel: "b ... at 0.2 mA cm−2 ... at −60 °C" for \
"Fig. 4b" gives temperature −60 °C and current density 0.2 mA/cm2. A \
condition the sentence states wins. Never emit a record for the caption's \
own values.
- If the sentence attributes the result to another group or a citation \
("Lin et al. developed ...", "... [20]"), set "is_this_work": false and put \
the attribution text in "cited_reference". A sentence reporting the authors' \
own result ("in this work", "we obtained") is "is_this_work": true. When the \
sentence gives no indication either way, use null for both.
- Report "value" as a plain JSON number with any exponent applied: \
"3.6 × 10⁻⁴ S cm⁻¹" is value 0.00036, unit "S/cm".
- Conditions stated in the sentence ("at 30 °C", "at 0.5 C") go into that \
measurement's "conditions".
- "qualifier" is null, "initial", "maximum", "minimum" or "after_cycling".
- "cycle_number" is the cycle the value was read at, as a plain integer \
("85% after 1,000 cycles" is 1000), or null when the sentence gives none.

**Property vocabulary** — "property_fom" comes ONLY from this list (use \
"other" if none fits, never invent a name):
{fom_vocab}
""" + CONDUCTIVITY_RULES + """\

**Battery chemistry vocabulary** — "battery_chemistry" entries come ONLY \
from this list: {chemistry_vocab}

**Cell description rules** (only for formulation/cell subjects)
- A polymer host (PEO, PVDF, PAN) is an electrolyte SOLVENT; a lithium salt \
(LiTFSI, LiClO₄) is a SALT; an inorganic filler dispersed in the polymer \
(LLZO, Al₂O₃, SiO₂) goes in "electrolyte.fillers" with its content as \
amount + unit.
- Amounts are a number plus a separate unit string.

""" + CELL_DESIGN_RULES + """
**Output format** — return valid JSON and nothing else:
{{
  "rows": [
    {{
      "label": "<material or system>",
      "subject": {{"type": "<chemical_substance, electrolyte_formulation, cell, material or unknown>",
                   "name": "<full name>", "aliases": [], "cas": null, "role": null}},
      "statement": "<the sentence this came from, verbatim>",
      "battery_chemistry": ["<vocabulary entry>", ...],
      "cell_components": {{"cathode": null, "anode": null, "binder": null,
                          "separator": null, "current_collector": null,
                          "counter_or_reference_electrode": null,
                          "other": [{{"name": "<string>", "form": "<string or null>"}}]}},
      "electrolyte": {{"solvents": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}],
                      "salts": [{{"name": "<string>", "concentration": <number or null>, "unit": "<string or null>"}}],
                      "additives": [],
                      "fillers": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}]}},
      "conditions": {{"C_rate": null, "current_density": null,
                     "voltage_range": null, "temperature": null, "pressure": null}},
      """ + CELL_DESIGN_JSON + """,
      "cited_reference": "<citation text or null>",
      "is_this_work": <true, false or null>,
      "measurements": [
        {{"property_fom": "<vocabulary entry>", "property_as_stated": "<as written>",
          "value": <number>, "unit": "<string>", "value_as_stated": "<as written>",
          "qualifier": null, "cycle_number": null, "statistic": null, "method": null,
          "conditions": {{"C_rate": null, "current_density": null,
                         "voltage_range": null, "temperature": null, "pressure": null}}}}
      ]
    }}, ...
  ],
  "warnings": []
}}

If none of the sentences reports a usable measurement, return:
{{"rows": [], "warnings": ["No measured values in these sentences"]}}
"""


__all__ = ["PROMPT_TEXT_STATEMENTS"]
