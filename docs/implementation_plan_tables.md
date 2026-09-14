# Tables and in-text values

> Status: implemented. Switched on with `--sources tables` / `--sources text`;
> off by default, so the figure pipeline is unchanged. Code lives in
> `libs/table/`, `libs/text/` and `libs/records/`, with the knowledge-graph
> side in `libs/kg/builder.py` and `libs/kg/ontology.py`.

## Why

Before this, numbers could only enter the pipeline through
`graph_digitization`: a figure was identified, digitized, and its series
became data points. Tables were not merely unsupported, they were actively
discarded — `GeneralXmlReader` called `.extract()` on `table` and
`table-wrap-foot`, `ElsevierXmlReader` selected only `ce:para` and friends,
and `CDEPdfReader` kept only ChemDataExtractor `Paragraph` objects. Text
*was* mined, but only for cell identity: `PROMPT_RESULT` emits
`name_cathode`, `name_electrolyte` and `measurement_condition`, and has no
field for a measured value anywhere.

The cost of that shows up worst exactly where the data is densest. In
*Adv. Sci.* 2023, **10**, 2201718 (ionic conduction in polymer electrolytes),
Figures 1–9 and 12 are schematics and only Figure 11 is a real data plot —
while Tables 1–4 hold roughly 65 (material, property, value) records, about
45 of them ionic conductivities each paired with a transference number and a
full polymer/salt/filler system.

## Design

### A record is a cell plus the values measured on it

A table row is not a curve. It has no x-axis, no sweep, no independent
variable — it is one material with one or more numbers attached. So a row
becomes a **measurement record** (`libs/records/schema.py`), not a one-point
series.

That choice is forced by the existing code. `libs.kg.metrics.numeric_points`
requires *both* coordinates, so a row pushed into `data_points` as
`{"x": null, "y": 3.2e-4}` is discarded before it reaches the graph and the
only triple written is `alime:pointCount 0`. Faking an x instead records the
value as `yMin`/`yMax` of a one-point curve against an axis that does not
exist. And a row measuring two properties would have to be emitted as two
series, each duplicating the whole cell block.

### The cell description is deliberately the figure path's

A record's `battery_chemistry` / `cell_components` / `electrolyte` /
`conditions` go through the *same* `_normalize_components`,
`_normalize_electrolyte` and `_normalize_conditions` that
`libs/figure/vlm_digitizer.py` uses, with the same `shared` → per-row
inheritance. This is the load-bearing decision: `libs.kg.ontology.cell_hash`
then gives a table row and a digitized curve describing the same electrolyte
**one** `alime:Cell` IRI, and the two sources merge. A parallel normalisation
path would have produced two unrelated cells that no query could join.

### Reading a table: markup where there is markup, pixels where there is not

| Source | Path | Reason |
|---|---|---|
| Elsevier `ce:table` (CALS `tgroup`) | parsed deterministically → text LLM | Exact cells; nothing to recognise. |
| JATS `table-wrap` | parsed deterministically → text LLM | Same. |
| PDF | region located → rendered PNG → vision model | See below. |

PyMuPDF's `find_tables()` is not usable on journal layouts. Measured on
`wiley_LMB_xml/10.1002-bte2.20240002.pdf`: `strategy="lines"` returns three
fragments of one table with the cells merged (`['Boiling point [°C] 7821
8422', '18922', '>25025']`), `strategy="text"` returns sixteen "tables" of
shapes like 70×8 that are just page text, and `lines_strict` returns nothing.

What *is* reliable is the caption anchor. `tables_from_pdf` finds a block
starting `TABLE n`, requires a block wider than 1.3 × the body-column width
to follow it within two blocks (which rejects "Table 1 provides an overview
of ..." in running prose), then walks down through the full-width row blocks
and the footnotes beneath them, stopping at the first narrow prose block or
the next figure/table label. That region is rendered at 200 dpi.

The rendered image is not a fallback, it is the better representation: the
PDF text layer fuses superscript citation markers into the numbers, so
`78²¹` arrives as `7821` and `−95²¹` as `−9521`. On the image the
superscript is visible as a superscript. Verified on the sample PDF — every
one of 25 values came back correct, with the marker recorded separately as
that measurement's `cited_reference`.

### Attribution

A review's comparison table reports other groups' results, and so does a
superscript marker on a value in an original paper's property table.
Recording those as the paper's own findings would corrupt the graph at
scale — Tables 2–4 of the review above would attribute ~45 measurements to
the wrong authors.

Each measurement therefore carries `cited_reference` (its own marker, or the
row's `Ref.` column) and each row carries `is_this_work`. The two are
reconciled in `libs/records/schema.py`: a citation forces `is_this_work`
false; a row flagged as someone else's work without a citation has one
recovered from its text; a row whose values each cite something is quoting
even when the table has no reference column. `is_this_work` is left `null`
when it genuinely could not be determined, and the SHACL shapes report that
as a warning rather than letting a default stand in for evidence.

### Numbers

Two fixes in the numeric layer were prerequisites, and both also affect the
existing figure path.

1. **`parse_quantity` destroyed scientific notation.** `"1.12 × 10−4"`
   returned `(1.12, "× 10−4")` — mantissa as the value, exponent mistaken
   for a unit. Since every conductivity in the literature is written that
   way, every such value was landing four to five orders of magnitude out.
   `parse_scientific` now handles `×10`/`e`/`^` spellings, superscript
   digits, unicode minus and a bare power of ten, and composes the result as
   a literal so `1.12e-4` is exactly `0.000112`.
2. **There was no property-unit vocabulary.** `unit_iri("S cm−1")`,
   `unit_iri("mAh g-1")` and `unit_iri("mS cm-1")` all returned `None`; the
   alias table in `component_names` covers composition units only.
   `libs/figure/property_units.py` adds one spelling per unit and, more
   importantly, one *unit per property*: `canonical_measurement` rewrites
   every value into the unit that property is normally reported in, so a
   conductivity quoted in mS/cm is comparable with one quoted in S/cm
   without re-reading either.

`PROPERTY_FOMS` also gained the physicochemical properties that solvent
comparison tables are built from — melting/boiling/flash point, density,
vapour pressure, dielectric constant, donor number, molecular weight — plus
the polymer-membrane properties (glass transition temperature,
crystallinity, porosity, electrolyte uptake, tensile strength, Young's
modulus, elongation at break). Without them a physicochemical table maps
entirely to `other`.

### Plausibility

`libs/records/validate.py` holds deliberately wide per-property bounds in
the canonical unit. They exist to catch values wrong by orders of magnitude,
not to referee the literature. Two real failure modes:

- a dropped exponent — Table 3 of the review above really does print a
  composite polymer electrolyte at `1.12` S cm⁻¹, five orders above any real
  polymer electrolyte, because the `× 10⁻⁴` was lost in typesetting;
- a fused citation marker — `7821 °C`.

Neither is recoverable, so nothing is dropped or corrected. The measurement
is kept with a warning that travels to `alime:warning`.

## Knowledge graph

Additive only. Two classes (`alime:Table`, `alime:Measurement`) and the
properties they need; `Figure`, `Panel`, `DataSeries` and every existing
metric are untouched. Four existing properties had their `rdfs:domain`
widened to `None` (`value`, `unitLabel`, `unit`, `caption`, `underProtocol`)
so a measurement can use them without an OWL reasoner concluding that a
`Measurement` is a `Quantity` or a `DataSeries`.

`shp:CellShape` now allows more than one `alime:extractionSource` on a cell,
because a curve and a table row legitimately describe the same one.

## Files

| File | Role |
|---|---|
| `libs/table/extract.py` | Locate tables: CALS/JATS markup parsing with row- and column-span fill, PDF region detection and rendering |
| `libs/table/prompt.py` | The table→records prompts (vision and text) |
| `libs/table/miner.py` | Pick the reader, call the model, hand off to `libs.records` |
| `libs/text/statements.py` | Harvest measurement sentences deterministically, mine them in batches |
| `libs/text/prompt.py` | The statements→records prompt |
| `libs/records/schema.py` | The record schema, normalisation, citation reconciliation, SMILES |
| `libs/records/validate.py` | Per-property plausibility bounds |
| `libs/figure/property_units.py` | One spelling per unit, one unit per property |
| `libs/figure/component_names.py` | `parse_scientific`, and `parse_quantity` built on it |
| `libs/figure/property_names.py` | Physicochemical and membrane properties added to the vocabulary |
| `libs/figure/vlm_digitizer.py` | `encode_image_b64` / `call_vlm` extracted so the table path shares them |
| `libs/kg/ontology.py` | `Table`, `Measurement`, their properties, `table_iri`, `measurement_iri` |
| `libs/kg/builder.py` | `_add_record_set` / `_add_row` |

## Testing

`tests/test_tables.py` (71 tests) covers scientific notation, unit
normalisation and conversion, CALS/JATS parsing including row and column
spans, PDF region detection against the real sample PDF, reader selection
and its fallbacks, record normalisation, citation reconciliation,
plausibility bounds, statement harvesting, and the graph — including that a
table row and a curve of the same cell merge, that a value survives without
an x-axis, and that the result conforms to the SHACL shapes.

The live paths were exercised end to end against the sample PDF (25/25
values correct, superscripts separated from values, per-value citations) and
against a JATS fixture and a prose paragraph.

## Known gaps

- A table continuing across a page break is captured only to the break, with
  a warning on the record set.
- PDF detection is caption-anchored: a table with no `TABLE n` label, or one
  typeset inside a single column, can be missed. XML sources are unaffected.
- `alime:isThisWork` is a model judgement. It is left absent rather than
  guessed when the evidence is not there.
