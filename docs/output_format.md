# extracted_data.json

Every extracted paper has one `extracted_data.json`. It is the source of truth:
the knowledge graph, observations, statistics and registry are all derived
from it. This page describes its layout.

## Top level

| Key | Contents |
|---|---|
| `doi`, `title`, `provider`, `publication_date`, `extracted_at` | Paper identity. `provider` is the route that supplied the manuscript (`elsevier`, `springer`, `wiley`, `openalex`, `local`). |
| `sources` | The sources that were read |
| `graph_digitization` | One entry per digitized figure (`Figure7`, …); layout depends on `--digitization-method` |
| `table_extraction` | One record set per table (with `--sources tables`) |
| `text_measurements` | One record set for values stated in prose (with `--sources text`), plus vial-photograph solubility rows |
| `text_extraction` | The older cell-level summary from the caption and experimental-section miners |
| `cell_design` | Paper-level cell build: format, anode thickness, cathode loading, N/P ratio, electrolyte amount |
| `formulation_context`, `formulation_resolution` | Paper-local electrolyte labels and how they were resolved; see [Electrolyte compositions](electrolyte_composition.md) |
| `electrode_context` | Electrode facts collected from the whole text |
| `figure_structures` | Every structure-drawing decision; see [Chemical names and structures](chemical_identity.md) |
| `chemical_registry_update` | What was added to the lookup table, and what was not and why |
| `supplementary_context` | Facts quoted from SI before extraction |
| `supplementary_extraction` | One entry per mined SI document, in the same layout as the main paper |
| `supplementary_summary` | SI discovery, download and extraction outcomes |
| `smiles_repair`, `unit_repair` | Reports from the optional [repair steps](data_quality.md) |
| `label_definitions` | Abbreviations whose looked-up structure was corrected from the paper's own definition |

Keys appear only when the corresponding step ran.

## Figures read by a vision model

With `--digitization-method vlm` or `calibrated`, each figure entry has
`schema_version` 8 and is organised **per series**. Each curve carries the
battery chemistry, cell components, electrolyte and conditions it was measured
under, because curves in one panel usually differ by exactly those things.
Values common to every curve are stated once in `shared` and copied into each
series; the series' `inherited` list records which fields came from `shared`.

```json
"Figure7": {
  "schema_version": 8,
  "target_panels": ["D"],
  "source": "Figure7.png",
  "shared": {
    "battery_chemistry": ["supercapacitor"],
    "battery_chemistry_as_stated": ["EDLC"],
    "cell_components": {
      "cathode": null, "anode": null,
      "binder": {"name": "PVDF", "form": null, "as_stated": "PVdF binder"},
      "separator": null,
      "current_collector": {"name": "Ni", "form": "foam", "as_stated": "Ni-foam"},
      "counter_or_reference_electrode": null,
      "other": []
    },
    "electrolyte": {
      "solvents": [{"name": "PC", "amount": 1.0, "unit": "v:v", "SMILES": "CC1COC(=O)O1"}],
      "salts": [], "additives": []
    },
    "conditions": {"C_rate": null, "current_density": null,
                   "voltage_range": null, "temperature": {"value": 70.0, "unit": "°C"}}
  },
  "panels": {
    "A": {"description": "CV curves",
          "property_fom": ["current_density"], "property_fom_as_stated": ["current density"],
          "x_quantity": "voltage",
          "x_label": "Voltage", "x_unit": "V", "y_label": "Current density", "y_unit": "A/g"}
  },
  "series": [
    {
      "label": "KOH",
      "panel": "A",
      "property_fom": ["current_density"],
      "x_quantity": "voltage",
      "battery_chemistry": ["supercapacitor"],
      "cell_components": {"cathode": {"name": "PPC-600", "form": null, "as_stated": "PPC-600"}, "...": "..."},
      "electrolyte": {
        "solvents": [{"name": "PC", "amount": 1.0, "unit": "v:v", "SMILES": "CC1COC(=O)O1"}],
        "salts": [{"name": "KOH", "concentration": 6.0, "unit": "M", "SMILES": "[K+].[OH-]"}],
        "additives": []
      },
      "conditions": {"C_rate": null, "current_density": {"value": 1.0, "unit": "A/g"},
                     "voltage_range": {"value": [0.0, 1.0], "unit": "V"},
                     "temperature": {"value": 70.0, "unit": "°C"}},
      "inherited": ["battery_chemistry", "binder", "current_collector", "solvents", "temperature"],
      "data_points": [{"x": 0.0, "y": -0.5}, {"x": 0.1, "y": 0.35}]
    }
  ],
  "warnings": ["Panel G is a schematic and contains no quantitative data."],
  "method": "vlm",
  "model": "ollama/qwen3.8:27b"
}
```

The same content is written to `digitized_Figure<N>/Figure<N>_vlm.json`.

### Canonical names

Names are normalised so the same thing has one spelling across papers. The
model chooses from fixed vocabularies; anything unrecognised becomes `other`,
the original wording is kept in an `_as_stated` field, and a warning is added.

| Field | Shape | Vocabulary |
|---|---|---|
| `battery_chemistry` | list | `BATTERY_CHEMISTRIES` in `libs/figure/component_names.py` (`lithium-ion`, `lithium-metal`, `sodium-ion`, `zinc-ion`, `supercapacitor`, …) |
| `property_fom` | list (two for a dual-axis panel) | `PROPERTY_FOMS` in `libs/figure/property_names.py` (`discharge_capacity`, `coulombic_efficiency`, `capacity_retention`, `ionic_conductivity`, …). A conductivity the paper calls "electrical" is `electrical_conductivity`, never `ionic_conductivity` |
| `x_quantity` | string | `X_QUANTITIES` in the same file (`cycle_number`, `c_rate`, `time`, `voltage`, `temperature`, …) |
| cell component | `{"name", "form", "as_stated"}` | `Ni-foam` becomes `{"name": "Ni", "form": "foam"}` |
| `separator`, `binder`, `current_collector` | the same, plus `product` (the stated grade) and `category` where they apply | `data/separator_list.csv`, `binder_list.csv`, `current_collector_list.csv`; `GF/D` becomes `{"name": "glass-fiber", "product": "Whatman GF/D"}`. See [Separators, binders, current collectors and carbons](chemical_identity.md#separators-binders-current-collectors-and-carbons) |
| condition | `{"value", "unit"}` | `voltage_range` is `[low, high]` in V; `temperature` in °C or K (room temperature is 25 °C); `current_density` such as `A/g` or `mA/cm2`; `C_rate` in C (`C/10` is `0.1`) |

If the model gives no property, it is inferred from the axis label and unit.
Electrolyte amounts follow [Electrolyte compositions](electrolyte_composition.md).
Cathodes and anodes also carry composition and crystallography fields; see
[Electrodes](chemical_identity.md#electrodes).

An unstated temperature is filled as
`{"value": 25, "unit": "°C", "source": "default"}`. The `source` marker lets
you filter assumptions out; reported temperatures always win.

### Categorical figures

A bar chart comparing, for example, conductivity and viscosity across five
electrolytes is split into one series per sample and property. Each has its own
complete composition; alternative diluents are never merged into one
electrolyte. The original grouping is kept in `source_series_label` and
`source_series_index`. A point stores its category in `x` and `x_category`,
its plotting position in `x_index`, and a figure-local `sample_ref`:

```json
{"x": "LiFSI-TEP/C1-2Cl", "x_category": "LiFSI-TEP/C1-2Cl", "x_index": 1,
 "sample_ref": "sample:example", "y": 2.03}
```

Metadata that cannot be assigned to one sample is kept under
`unresolved_sample_metadata` and flagged with
`sample_metadata_status: "unresolved"`, never guessed from sample names.

`libs.records.figures.figure_measurement_records(figure, source=...)` turns a
figure into rows in the measurement-record format below, and the knowledge
graph exports them as `alime:Measurement` nodes.

## Figures read by OCR

With `--digitization-method ocr` (MatGD), a figure entry holds numbers only:

```json
"Figure3": {
  "target_panels": ["b"],
  "source": "Figure3.png",
  "x_axis": {"label": "Cycle Number", "unit": null, "scale": "linear"},
  "y_axis": {"label": "Specific Capacity", "unit": "mAh/g"},
  "series": [
    {"label": "blue_markers", "color": [50, 100, 200],
     "points": [[1.0, 150.2], [2.0, 148.5]],
     "pixel_points": [[120, 300], [135, 305]], "confidence": 0.95}
  ],
  "warnings": [],
  "csv_files": ["Figure3_series_0.csv"],
  "debug_image": "Figure3_debug.png"
}
```

Each series also gets a CSV (`x, y, pixel_x, pixel_y, label, color_r, color_g,
color_b, confidence`) and the figure a debug overlay PNG.

## Measurement records (tables and text)

A table row, or a sentence stating a value, becomes one **record**: a typed
subject plus its reported values. Record sets have `schema_version` 4.

`subject.type` is one of `chemical_substance`, `electrolyte_formulation`,
`cell`, `material` or `unknown`.

- **Pure substances** use `subject.name`, `aliases`, `cas` and an optional
  `role` and `purity`. CAS numbers are identifiers, not properties. These rows
  get no cell fields, no assumed temperature and no paper-level cell design.
  Melting, boiling and flash points are properties, not conditions.
- **Cells and formulations** keep the same component and electrolyte fields as
  figure series, with the same `shared` and `inherited` mechanism.

```json
{
  "schema_version": 4,
  "source": {"kind": "table", "label": "Table 3", "number": "3",
             "caption": "Composite polymer electrolytes with active fillers.",
             "page": 11, "source_kind": "pdf", "image": "Table3_p11.png"},
  "method": "table-vlm",
  "shared": {"battery_chemistry": [], "cell_components": {}, "electrolyte": {}, "conditions": {}},
  "rows": [{
    "label": "3D LLZO nanofibers",
    "subject": {"type": "cell", "name": "3D LLZO nanofibers"},
    "row_index": 3,
    "battery_chemistry": ["lithium-metal"],
    "electrolyte": {"solvents": [{"name": "PEO", "amount": 1.0, "unit": "v:v"}],
                    "salts": [{"name": "LiTFSI", "concentration": null, "unit": null}],
                    "additives": []},
    "conditions": {"temperature": {"value": 30, "unit": "°C"}},
    "inherited": ["solvents", "salts"],
    "cited_reference": "[104]",
    "is_this_work": false,
    "measurements": [{
      "property_fom": "ionic_conductivity",
      "property_as_stated": "Conductivity [S cm-1]",
      "value": 0.00032, "unit": "S/cm",
      "canonical_value": 0.00032, "canonical_unit": "S/cm",
      "value_as_stated": "3.2 × 10−4",
      "qualifier": null, "cited_reference": "[104]",
      "conditions": {"temperature": {"value": 30, "unit": "°C"}},
      "warnings": []
    }]
  }],
  "warnings": ["1 of 6 record(s) report values credited to other papers ..."]
}
```

| Field | Meaning |
|---|---|
| `value`, `unit`, `value_as_stated` | The number and unit as printed, and the original text |
| `canonical_value`, `canonical_unit` | The value in the unit that property is normally reported in, so S/cm and mS/cm values compare directly |
| `qualifier` | `minimum`, `maximum` or `null` for bounds such as "> 10" |
| `cycle_number` | The cycle a value was read at ("70.8% after 500 cycles" is `500`); present only when stated. Values printed on a plot ("78.9% 200th") carry it on the data point. |
| `cited_reference`, `is_this_work` | Who reported the value. A citation forces `is_this_work: false`; `null` means it could not be decided. |

Price columns are kept as `other` with their printed header and currency. A
raster table under a searchable caption is still sent to the vision model; a
fully scanned page with no searchable caption is not detected.
[Solubility](solubility.md) describes the extra fields solubility values carry.
