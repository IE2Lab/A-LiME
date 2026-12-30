"""Prompts that turn one table into per-row measurement records.

Two prompts, one schema. ``PROMPT_TABLE_VLM`` is sent with a rendered image
of the table region (the PDF path); ``PROMPT_TABLE_TEXT`` is sent with the
parsed cell matrix (the XML path). The rules are shared, because the
failure modes are the same in both: units and multipliers factored into the
column header, cells merged down a column, a reference column that means the
row belongs to a *different* paper, and values written in scientific
notation.
"""

from libs.figure.cell_design import CELL_DESIGN_JSON, CELL_DESIGN_RULES
from libs.figure.conductivity import CONDUCTIVITY_RULES
from libs.figure.electrodes import ELECTRODE_RULES
from libs.records.subjects import SUBJECT_RULES
from libs.solubility.prompt import SOLUBILITY_RULES

from libs.formulations import FORMULATION_RULES

_SHARED_RULES = FORMULATION_RULES + ELECTRODE_RULES + SUBJECT_RULES + SOLUBILITY_RULES + """\
A table row is one material or system with one or more measured values on
it. Return every row, and every measured value in every row.

**What each row is**
- For formulation/cell subjects, the descriptive columns (filler, system, electrolyte, sample name,
  composition) describe the cell it was measured on. Put them into the same
  cell description used elsewhere in this project: "battery_chemistry",
  "cell_components", "electrolyte".
- The row's numeric columns are measurements. One row with a conductivity
  column and a transference-number column yields TWO measurements.
- "label" is the row's own name, taken from its first descriptive column
  (e.g. "3D LLZO nanofibers"). Never put a number or unit in the label.
- **Give every row a subject identity**, even without a composition column. A row
  named after a pure solvent or salt uses "subject.type": "chemical_substance"
  and its name/aliases/CAS under "subject". An individual polymer, filler or
  electrode material uses "subject.type": "material". Mixtures and cells use
  the composition/component fields. Without this the row has no material identity and
  cannot be matched to the same material elsewhere.

**Tables are sometimes transposed**
- If the properties run down the left-hand column and the materials run
  across the top (a header row of substance names), then each MATERIAL is a
  record and each property row contributes one measurement to it. Return one
  entry in "rows" per material, not per property.

**Column headers carry units, multipliers and conditions — apply them to
every value in that column**
- A header like `Conductivity [×10⁻⁴ S cm⁻¹, @70 °C]` means a cell reading
  `2.1` is value 0.00021, unit "S/cm", temperature 70 °C. The multiplier is
  NOT part of the unit and NOT left in the value.
- A header like `Conductivity [S cm⁻¹]` with a cell reading `1.12 × 10⁻⁴`
  is value 0.000112, unit "S/cm".
- Always report "value" as a plain JSON number with the multiplier and the
  exponent already applied. 1.9 × 10⁻⁴ is 0.00019, never 1.9. Check the
  exponent digit by digit: 10⁻⁵ is 0.00001 (five decimal places), 10⁻⁴ is
  0.0001.
- Put the cell exactly as printed into "value_as_stated", including the
  exponent and any ≈, <, > sign. This is re-read by the pipeline and used
  to verify "value".

**Superscript markers are citations, not digits**
- `78²¹` is the value 78 with a reference marker 21. `−95²¹` is −95.
  `0.59^c,26` is 0.59 with footnote c and reference 26. NEVER fuse a
  superscript into the number: 7821 and 9521 are wrong.
- A footnote letter often carries a condition ("ᶜAt 25°C") — read the
  footnotes and apply it to that value's conditions.

**Merged cells run down the column — but every sub-row is its own record**
- When a descriptive cell is blank because the entry above spans several
  rows, repeat the entry above in each of them.
- A spanning cell such as `PEO/LLZO` heading four sub-rows with different
  filler contents (0 / 20 / 50 / 80 wt%) and different conductivities is
  FOUR records, one per sub-row, each with `PEO/LLZO` repeated, its own
  filler content, and its own value. NEVER fold several sub-rows into one
  record with several measurements: the content that goes with each value
  would be lost.
- Give such a record a label that says which sub-row it is:
  "PEO/LLZO, 20 wt% LLZO".

**Citations mean the value belongs to another paper**
- If the table has a `Ref.`/`References`/`Source` column, or a row carries a
  bracketed citation such as `[95]` or `[94b]`, that row's measurements were
  reported by the cited work, NOT by the paper this table appears in.
  Put the citation text in the row's "cited_reference" and set the row's
  "is_this_work": false.
- A superscript numeral attached to a VALUE is also a citation: in `78²¹` the
  78 is the value and 21 is the reference it was taken from. Put that marker
  in THAT measurement's own "cited_reference" (as "21"), and set the row's
  "is_this_work": false. Different cells in one row often cite different
  references — keep each with its own measurement.
- A superscript LETTER (`ᵃ`, `ᶜ`) is a footnote marker, not a citation. Read
  the footnote it points at and apply any condition it states; do not put it
  in "cited_reference".
- A row whose values carry no citation has "cited_reference": null. Use
  "is_this_work": null unless the source explicitly states whose results they are.

**Values with a parenthetical second number**
- `1 × 10⁻⁵ @30 °C (Initial: 10⁻⁶)` is TWO measurements of the same
  property: the main one (0.00001, qualifier null) and the baseline
  (0.000001, qualifier "initial").
- Use "qualifier" for: null, "initial", "maximum", "minimum", or
  "after_cycling". Nothing else.
- "cycle_number" is the cycle a value was read at, as a plain integer (a
  "Retention after 500 cycles" column is 500), or null when none is given.

**Values that are not measurements**
- Skip a cell that is empty, "—", "-", "n/a", or plain prose.
- `>250` is value 250 with qualifier "minimum"; `<0.01` is 0.01 with
  qualifier "maximum"; `≈3 × 10⁻⁷` is 0.0000003.

**Cell description rules** (only for formulation/cell subjects)
- "battery_chemistry" comes ONLY from this vocabulary, as a list; use
  "other" if none fits and never invent a name: {chemistry_vocab}
- Each cell component is {{"name": ..., "form": ...}}. "name" is the bare
  material identity with no role word: "LLZO" not "LLZO filler", "Li" not
  "Li metal foil". "form" is the morphology if stated (nanofiber, nanowire,
  film, foil, powder, membrane, ...) else null.
- A polymer host such as PEO, PVDF or PAN is the electrolyte's SOLVENT.
  A lithium salt (LiTFSI, LiClO₄, LiPF₆) is a SALT. `PEO/LiTFSI` means
  solvent PEO + salt LiTFSI.
- An inorganic filler dispersed in a polymer electrolyte (LLZO, LLZTO,
  LLTO, LATP, LAGP, LGPS, Al₂O₃, SiO₂, TiO₂, Mg₂B₂O₅ ...) goes in
  "electrolyte.fillers" with its content as "amount" + "unit" (20 "wt%",
  12.6 "vol%"; null when the table does not state it). `PEO/LLZO` means
  solvent PEO + filler LLZO. A filler is never a solvent and never a cell
  component.
- Electrode materials, separators and current collectors are cell
  components.
- Amounts are a NUMBER plus a separate "unit" string: 1 "M", 20 "wt%",
  12.6 "vol%". "<10 wt%" is amount 10, unit "wt%", and the row's
  "value_as_stated" keeps the "<". The number never stays inside the name.

**Property vocabulary** — "property_fom" for each measurement comes ONLY
from this list (use "other" if none fits, never invent a name):
{fom_vocab}
""" + CONDUCTIVITY_RULES + """\
Put the column header's own wording in "property_as_stated".

**Shared vs per-row**
- Anything true of EVERY row (the chemistry, a polymer host common to the
  whole table, a temperature stated once in the caption) goes in "shared"
  and is left empty in each row. A row's own value always wins.

**Conditions** — each is {{"value": ..., "unit": ...}} or null:
- "temperature": {{"value": 30, "unit": "°C"}}
- "pressure": {{"value": 100, "unit": "kPa"}} when explicitly stated
- "C_rate": {{"value": 0.5, "unit": "C"}}
- "current_density": {{"value": 1, "unit": "mA/cm2"}}
- "voltage_range": {{"value": [2.0, 4.3], "unit": "V"}}
Conditions written in a column header or a footnote belong to the
measurements in that column. A temperature the paper does not state is left
null. Pure-substance records keep it unknown; the legacy cell/formulation
pipeline may supply a separately flagged default.

""" + CELL_DESIGN_RULES + """
**Output format** — return valid JSON and nothing else:
{{
  "shared": {{
    "battery_chemistry": ["<vocabulary entry>", ...],
    "cell_components": {{
      "cathode": {{"name": "<string>", "form": "<string or null>"}} or null,
      "anode": null, "binder": null, "separator": null,
      "current_collector": null, "counter_or_reference_electrode": null,
      "other": [{{"name": "<string>", "form": "<string or null>"}}, ...]
    }},
    "electrolyte": {{
      "solvents": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}],
      "salts": [{{"name": "<string>", "concentration": <number or null>, "unit": "<string or null>"}}],
      "additives": [],
      "fillers": [{{"name": "<string>", "amount": <number or null>, "unit": "<string or null>"}}]
    }},
    "conditions": {{"C_rate": null, "current_density": null,
                    "voltage_range": null, "temperature": null, "pressure": null}},
    """ + CELL_DESIGN_JSON + """
  }},
  "rows": [
    {{
      "label": "<row name>",
      "subject": {{"type": "<chemical_substance/electrolyte_formulation/cell/material/unknown>",
                   "name": "<full name as printed>", "aliases": ["<abbreviation>"],
                   "cas": "<CAS number or null>", "role": "<role as stated or null>"}},
      "battery_chemistry": [],
      "cell_components": {{ <same keys as shared.cell_components; null / [] when inherited> }},
      "electrolyte": {{ <same shape as shared.electrolyte; empty lists when inherited> }},
      "conditions": {{ <same keys as shared.conditions; null when inherited> }},
      "cell_design": {{ <same keys as shared.cell_design; null when inherited> }},
      "cited_reference": "<citation text or null>",
      "is_this_work": <true, false or null>,
      "measurements": [
        {{
          "property_fom": "<property vocabulary entry>",
          "property_as_stated": "<column header as printed>",
          "value": <number, multiplier and exponent applied>,
          "unit": "<unit without any multiplier>",
          "value_as_stated": "<cell text exactly as printed>",
          "qualifier": <null or "initial"/"maximum"/"minimum"/"after_cycling">,
          "cycle_number": <integer or null>,
          "cited_reference": "<this value's own citation marker, or null>",
          "conditions": {{ <same keys as shared.conditions; null when inherited> }}
        }}, ...
      ]
    }}, ...
  ],
  "warnings": ["<anything you could not read confidently>"]
}}

If the table holds no measured quantities at all (a list of abbreviations, a
synthesis recipe, a summary of prior reviews with no numbers), return:
{{"shared": {{}}, "rows": [], "warnings": ["No measured quantities in this table"]}}
"""


PROMPT_TABLE_VLM = """\
You are a scientific data extraction assistant reading a table from a \
battery/electrolyte research paper.

{scope_note}

**Table label**: {label}
**Caption**: {caption}
**Footnotes**: {footnotes}

{context_block}

Read the table from the image. The image is authoritative: superscript \
reference markers are visible as superscripts there, so use it to tell a \
value from its citation.

""" + _SHARED_RULES


PROMPT_TABLE_TEXT = """\
You are a scientific data extraction assistant reading a table from a \
battery/electrolyte research paper.

The table below was parsed from the publisher's markup. Rows are one per \
line and cells are separated by " | ". Cells that were merged in the \
original have already been repeated across the rows and columns they span.

**Table label**: {label}
**Caption**: {caption}
**Footnotes**: {footnotes}

**Table**:
```
{table_text}
```

{context_block}

""" + _SHARED_RULES


# What the image holds. A table printed over several pages is read one page
# at a time; each later page arrives with the first page's caption and column
# header stitched on top, above a thin grey rule.
SCOPE_WHOLE_TABLE = """\
The image below shows one complete table: its label and caption, the table \
itself, and any footnotes beneath it."""

SCOPE_FIRST_PAGE = """\
This table is printed over {n_pages} pages and is read one page at a time. \
The image below shows page 1 of {n_pages}: the label, caption, column header \
and the rows printed on this page. Return every row in this image; the rows \
on later pages are read separately."""

SCOPE_CONTINUATION_PAGE = """\
This table is printed over {n_pages} pages and is read one page at a time. \
The image below shows page {page} of {n_pages}. Above the thin grey rule is \
the table's label, caption and column header, repeated from its first page \
for reference only: it contains no data rows. Below the rule are the rows \
printed on page {page}. Return every row below the rule, reading each column \
by the header above it, and nothing from above the rule."""


__all__ = ["PROMPT_TABLE_VLM", "PROMPT_TABLE_TEXT", "SCOPE_WHOLE_TABLE",
           "SCOPE_FIRST_PAGE", "SCOPE_CONTINUATION_PAGE"]
