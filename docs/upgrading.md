# Upgrade existing extractions

New pipeline features apply to new extractions. These commands bring papers
already on disk up to date without re-digitizing their figures. Each one
previews by default and writes only when asked.

| To get… | Run | Model calls |
|---|---|---|
| The current JSON schema: publication dates, cell design, 25 °C defaults, retention cycle numbers, electrode lookup fields | `backfill_extracted_data.py` | none (optional with `--electrodes`) |
| SMILES from structure drawings | `resolve_structure_smiles.py` | vision model |
| Lookup-table identities from older results | `python -m libs.SMILES.registry` | none |
| One name per separator, binder, current collector and carbon | `update_component_names.py` | none |
| Repaired chemical names | `python -m libs.repair` | optional |
| Repaired units | `python -m libs.repair.units` | optional |
| Rebuilt graphs and observations | `build_knowledge_graph.py` | none |

## Bring JSON up to the current schema

```bash
uv run python backfill_extracted_data.py                        # every paper, dry run
uv run python backfill_extracted_data.py 'wiley_LMB_image/*' --offline
uv run python backfill_extracted_data.py 'wiley_LMB_image/*' --offline --electrodes
uv run python backfill_extracted_data.py 'wiley_LMB_image/*' --offline --electrodes --write --merge
```

It adds `publication_date` (from `data/alime.db`, else one OpenAlex or Crossref
lookup), `extracted_at`, the paper-level `cell_design` re-read from the
manuscript on disk, the values every series and record inherits from it, the
25 °C default where no temperature is stated, the cycle number of each stated
retention, and electrode composition and
crystallography defaults. Pre-schema-4 figures are upgraded first.

| Option | Effect |
|---|---|
| `--offline` | No publication-date lookups |
| `--electrodes` | Also scan the local manuscript and checksum-verified SI with the configured text model for electrode metadata |
| `--write` | Save, keeping the original once as `extracted_data.pre-backfill.json`, and rebuild the paper's graph |
| `--merge` | With `--write`, rebuild and snapshot `data/alime_kg.ttl` |

Facts not recovered from local files stay `null`.

## Unify separator, binder and current-collector names

```bash
uv run python update_component_names.py                   # every paper and its SI, dry run
uv run python update_component_names.py --write --merge
```

The dry run writes `changes.csv` (every name change, with its papers) and
`review.csv` (names the tables do not know) to `reports/component_names/`. With
`--write`, each changed file keeps its original once as `*.pre-components.json`,
its graph and database rows are refreshed, and the review list is saved. Files
keep their modification time, which decides the extraction in use when a
document has several. Run it again after editing the tables; see
[Separators, binders, current collectors and carbons](chemical_identity.md#separators-binders-current-collectors-and-carbons).

## Recover SMILES from structure drawings

For papers extracted before the structure step existed, or before mol2sm was
installed:

```bash
uv run python resolve_structure_smiles.py 'wiley_LMB_image/*'
uv run python resolve_structure_smiles.py 'wiley_LMB_image/*' --write
```

`--vlm-model` picks the vision model that reads structure labels (default
`A_LIME_VLM_MODEL`, then `openai/gpt-4o`). See
[Chemical names and structures](chemical_identity.md#smiles-from-structure-drawings).

## Other upgrades

- **Lookup table:** `python -m libs.SMILES.registry <files> --write`; see
  [the lookup table grows as you extract](chemical_identity.md#the-lookup-table-grows-as-you-extract).
- **Names and units:** `python -m libs.repair` and `python -m libs.repair.units`;
  see [Repair and review](data_quality.md).
- **Graphs and observations:** `python build_knowledge_graph.py --merge`
  rebuilds every paper's graph and the corpus. Run it after any change to the
  ontology or the JSON.

## What needs a fresh extraction

Some improvements depend on what the model was asked during extraction and
cannot be backfilled: paper-local formulation labels, solubility values for
papers extracted before `solubility` was in the vocabulary, and the
distinction between an extracted unit and an old default. Re-run those papers
directly with `download_and_extract.py`; acquired SI is reused.
