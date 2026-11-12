# Solubility

How much of a salt (or a liquid) dissolves in a solvent or electrolyte is stored
as the property `solubility`. Every source feeds the same record:

| Source | How it is read |
|---|---|
| Tables (main paper and SI) | the table miner; one measurement per printed value |
| Running text | sentences about solubility that contain a concentration |
| Plots (solubility vs composition / temperature) | the figure digitizer |
| Vial photographs | the caption and the sentences citing the figure (below) |

The value and unit are kept exactly as printed. Next to them, `canonical_value`
is the **mole fraction of the solute in the saturated mixture**
(`canonical_unit: "mole fraction"`; a salt counts per formula unit).

## What each value carries

```json
{"property_fom": "solubility", "value": 204.1, "unit": "g/100 mL",
 "solute": "NaFSI", "basis": null, "qualifier": null,
 "canonical_value": 0.344183, "canonical_unit": "mole fraction",
 "solubility": {"status": "ok", "solute": "NaFSI", "basis": "solvent",
                "basis_source": "molarity_cross_check", "method": "solvent_density",
                "electrolyte_density": null, "electrolyte_density_source": null,
                "assumptions": [], "warnings": []}}
```

- `qualifier`: `null` for a saturation concentration; `minimum` when the mixture
  was only shown to dissolve at that concentration (true solubility is at least
  this); `maximum` when it did not dissolve (true solubility is below this).
- `solubility.basis`: whether the amount is per amount of `solvent` or of `solution`.
- `solubility.method`: what the mole fraction relied on, so density-dependent
  values can be filtered:

| `method` | Needs | Typical units |
|---|---|---|
| `reported_mole_fraction` | nothing | mol%, mole fraction |
| `composition_only` | molecular weights | m, wt%, g/100 g solvent |
| `solvent_density` | pure-solvent densities | g/100 mL of solvent; any volume-ratio blend |
| `electrolyte_density:reported` | the paper's solution density | M, g/L |
| `electrolyte_density:ideal_mixing` | an estimated solution density | M, g/L |

Ideal mixing is least reliable at saturation; treat those values accordingly.

## Solvent or solution?

`g/100 mL` and `g/L` do not say which, and at high concentration the two
readings differ by about a factor of two. The basis is taken, in order, from:

1. the `basis` the extractor recorded, or a word in the unit or column header
   ("g per 100 mL of solvent") — `basis_source: "stated"`;
2. a molarity printed for the same sample: only one reading reproduces it —
   `"matches_molarity"` (solution) or `"molarity_cross_check"` (solvent);
3. a convention — g/100 mL and g/100 g per solvent, g/L per solution —
   recorded as `"assumed"` **with a warning, so the value is flagged for review**.

M is per litre of solution and m per kilogram of solvent by definition
(`"unit_definition"`).

## Plots

Each digitized point gets `canonical_y` / `canonical_unit`, and the series a
`solubility` block. When the x-axis is the share of one solvent in a two-solvent
blend ("Molar % of DME in solvent"), each point is converted with the blend its x
states. A mixture that changes along an axis whose label does not pin the
composition down is left unconverted (`status: "unresolved"`, with the reason).

## Vial photographs

A clear vial at 2 M and a sediment at 3 M are two bounds on the solubility. The
outcome is taken from what the authors wrote, never measured from the picture;
a vision model then looks at the photograph only to cross-check it. A
disagreement adds a warning (flagging the value) and never changes it.

Photographs are common and almost never of this kind, so nothing costs a model
call until a caption passes a deterministic gate:

1. the caption says it is a photograph;
2. the caption, or a sentence citing that figure, speaks of dissolving;
3. that text contains a concentration.

Cost per document: nothing when no caption passes; otherwise one text-model call
for all passing captions together, plus one small vision call per figure for which
that call found a stated outcome. The CLIP figure filter is not run for these.

```bash
A_LIME_SOLUBILITY_PHOTOS=check    # default: caption + vision cross-check
A_LIME_SOLUBILITY_PHOTOS=caption  # no vision call
A_LIME_SOLUBILITY_PHOTOS=off
A_LIME_SOLUBILITY_PHOTO_MAX=3     # figures considered per document
```

The records join `text_measurements`; each row has `figure_evidence` (figure,
panel, image file, caption, `photo_check`) and a copy is written to
`tables/solubility_photo_records.json`.

## In the observation view

`canonical_value` / `canonical_unit` and `qualifier` are exported as for any
property. `derivation.canonical` holds the solute, basis, basis source and method;
`source.locator.figure_evidence` points at the photograph. The same sample
reported in two units appears as a possible duplicate, not a conflict, when the
two mole fractions agree within 2 %.

```bash
.venv/bin/python build_knowledge_graph.py --export observations --out data/observations.csv
```

## Existing extractions

`annotate_solubility` (in `libs/unit/solubility.py`) runs at the end of every
extraction. Papers extracted before this existed have no `solubility` values to
convert: the property was not in the vocabulary, so re-extract the ones that matter.
