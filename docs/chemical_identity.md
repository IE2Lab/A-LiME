# Chemical names and structures

Every solvent, salt and additive name is resolved to a SMILES string so that
the same chemical is one entity across papers, and so that molecular weights
and mole fractions can be computed. Cathode and anode names are resolved to a
composition formula.

## How a name becomes a SMILES

Names are tried in order until one source answers:

1. **An exception map**, `libs/SMILES/smiles_dict.json`, if you create one. It
   maps a name (case-insensitive) straight to a SMILES and overrides
   everything else.
2. **Verified paper-specific resolutions** in
   `data/paper_name_resolutions.json`, written by
   [name repair](data_quality.md#chemical-name-repair) for names a paper
   defines.
3. **The lookup table**, `data/solvent_salt_list.csv`, with the extra names and
   paper-scoped aliases in `data/solvent_salt_list.identities.json`. Salts are
   also assembled from their cation and anion rows, so `LiPF6`, `EMIMBF4` and
   `Zn(TFSI)2` resolve without their own row.
   Boron clusters such as `CB11H12` are drawn with ordinary two-centre bonds,
   because the full cage exceeds the valences RDKit accepts: composition, charge
   and mass are exact, but only 13 of the 30 cage contacts appear as bonds.
4. **PubChem**, for full names only. Abbreviations are never sent to PubChem,
   because papers choose them freely ("PS" is propane sultone in one paper and
   polystyrene in another). A hit whose elements contradict a formula-like name
   (such as `HF` returning hafnium) is rejected.
5. **Structure drawings** in the paper's figures (below).

If nothing answers, `SMILES` is `null` and the failure is recorded for the
run's report.

## SMILES from structure drawings

Names still unresolved after the lookup are often paper-specific acronyms
(`F4MEP`, `TTE`, `Pip13FSI`) whose structure is drawn in a figure. Once all
extractors have run, the pipeline:

1. pre-screens each figure for structure drawings, by caption ("chemical
   structures of …") or by a CLIP rating of the image or its quadrants;
2. detects and recognises each drawing with [mol2sm](https://github.com/IE2Lab/A-LiME/blob/main/mol2sm/README.md)
   (MolDetv2 and DECIMER), in its own Python 3.12 worker process;
3. asks the vision model which unresolved name each numbered drawing shows,
   using the labels printed in the figure;
4. keeps a pair only if recognition confidence is at least 0.5, the SMILES has
   no wildcard or radical atoms or stray neutral fragments, a charged drawing is
   not assigned to a neutral compound, any metals are named, and a formula-like
   name matches the elements.

SI figures, images in DOCX files and PDF pages that mention schemes or
structures are searched the same way.

Recovered entries carry `"smiles_source": "figure_structure"` and a
`structure_evidence` block. `figure_structures` in `extracted_data.json`
records every decision, and `<paper>/structures/Figure<N>/review.html` shows each
crop beside its predicted structure. **Treat these SMILES as needing review.**

The step is skipped when `mol2sm/.venv` is missing (see
[installation](installation.md#optional-components)) and turned off by
`A_LIME_STRUCTURE_SMILES=0`. For papers extracted earlier, see
[Upgrade existing extractions](upgrading.md).

## The lookup table grows as you extract

After name and structure repair, extraction adds newly resolved solvent and salt
identities to `data/solvent_salt_list.csv`. This covers electrolyte components
in figures, tables and text, and standalone substance records whose stated role
is solvent, diluent or salt. Registration is offline: it uses structures the
pipeline already resolved, and records their provenance. Unresolved names,
unsupported structures and conflicting names are reported in
`chemical_registry_update` instead of being added.

**Identity.** Existing and incoming SMILES are cleaned up with RDKit and
compared as canonical isomeric SMILES, so atom maps and atom ordering never
create a new identity. Counterions, stoichiometry, hydration, isotopes and
stereochemistry stay part of identity; no fragments are removed and nothing is
neutralised. A complete salt can be stored as `category=salt` beside the ion
rows; a shared ion alone is not a duplicate of the salt.

**Ions from new salts.** When extraction or density lookup adds a salt, it also
adds each missing cation and anion once. For example, zinc nitrate hexahydrate
contributes one zinc ion and one nitrate ion. The water and both nitrate copies
remain in the complete salt. The registry checks the net charge of each
connected fragment, preserves complex ions and skips neutral fragments. If it
cannot identify ions of both signs, it adds only the salt. Existing salts are
not backfilled.

The registry uses conventional labels for common ions and a charged formula
when it has no reliable name. It preserves existing names and abbreviations.
In `chemical_registry_update`, each new salt's `ions_added` lists any new ion
rows. The counts still refer to extracted candidates. The identities JSON
links each derived ion to the parent salt and paper.

**Role check.** A new structure extracted as a salt is not added when its
structure shows it is not one: a neutral molecule (anthranilamide), or an ionic
liquid (EMIM-BF4). It is reported with `status: blocked` and the reason; add it
by hand as `solvent` with `additional_role` `additive` or `ionic_liquid`. Metal
compounds and supporting salts such as TEA-BF4 are not affected, and neither are
rows already in the table. The rules are in `libs/SMILES/salt_check.py`.

**What changes in the files.** Existing rows are kept in order, including
aliases such as LiFSI and LiFSA that share a structure. Only unseen structures
are appended. Extra names and the source DOI, CAS and CID evidence go to the
identities JSON. Full names are reusable everywhere; paper-specific names such
as `C1-2Cl` are scoped to their DOI. A known structure whose row has no
abbreviation takes the paper's when it is a matching formula (`Mg(CF3SO3)2`) or
an acronym of the full name the paper gives (`NMF`), unless that label already
means something else. A chemical with no name gets a
paper-qualified name until a full name turns up. Names that resolve to
conflicting structures are flagged, never overwritten. Keep the CSV and its
identities JSON together.

**Safety.** Writers use a file lock and atomic replacement. A byte-for-byte
backup, `solvent_salt_list.csv.pre-registry.bak`, is kept before the first
change. Lookups reload when either file changes.

**Controls.** `A_LIME_UPDATE_CHEMICAL_REGISTRY=0` turns registration off.
`A_LIME_CHEMICAL_TABLE` points the pipeline at a different table. To register
identities from existing results, preview and then apply:

```bash
uv run python -m libs.SMILES.registry path/to/extracted_data.json
uv run python -m libs.SMILES.registry path/to/extracted_data.json --write
uv run python -m libs.SMILES.registry --write    # validate the table only
```

Registration leaves physical-property columns blank. Density lookup fills them
later (see [densities](electrolyte_composition.md#densities)).

## Electrodes

Cathodes and anodes keep their reported text in `as_stated`, beside a
normalised `name` and a `composition` formula from
`data/cathode_anode_list.csv` (`abbr,name,category,composition`). Matching uses
abbreviations, full names or equivalent elemental compositions within the
electrode's role, so `NMC811` and `NCM811` both resolve to
`LiNi0.8Mn0.1Co0.1O2`. Generic families, metals and carbon allotropes get no
guessed formula, and ambiguous names stay unresolved.

Each cathode and anode also carries `crystal_system`, `space_group`, `phase`,
`coating`, `morphology`, `active_material_content`, `conductive_additive`,
`conductive_additive_content`, `binder` and `binder_content`. Unknown fields are
`null`. Contents are quantities with units, such as `{"value": 80, "unit": "wt%"}`,
and describe the dry electrode recipe.

**Reference defaults.** A missing crystal system or space group is filled from
the matching lookup row; LFP gets `orthorhombic` and `Pnma`. Explicit paper
values always win, and a conflicting phase or composition blocks the default.
Each default is marked `crystal_system_source` or `space_group_source` =
`table:cathode_anode_list.csv`, with the matched rows in `electrode_lookup`.
These are reference values, not evidence that the paper measured the structure.

For coordinates and occupancies, see [electrode crystal structures](electrode_structures.md).

**Evidence.** A dedicated scan collects electrode facts from the whole
manuscript and SI. Missing fields are filled only for the matching electrode
and sample. Conflicts go to `electrode_conflicts` and supporting quotes to
`electrode_evidence`. A new portable abbreviation is added to the CSV only when
the source defines it with its formula; additions record their DOI and quote in
`data/cathode_anode_list.evidence.jsonl`, and existing rows are never
overwritten.

## Separators, binders, current collectors and carbons

Four curated tables in `data/` give each material one name:
`separator_list.csv`, `binder_list.csv`, `current_collector_list.csv` and
`conductive_additive_list.csv`. A row is a family (`glass-fiber`) or, with
`product`, one commercial grade of it (`Whatman GF/D`). `aliases` holds other
spellings, separated by `|`.

**Properties.** Each table also has reference properties, with the unit in the
column name:

| Table | Properties |
|---|---|
| Separators | material, structure, coating, thickness, porosity, pore size, particle retention, Gurley number, basis weight, melting point |
| Binders | CAS number, repeat unit (SMILES), polymer class, fluorinated or not, density, glass transition, melting point, molecular weight, solvent |
| Current collectors | CAS number, density, electrical conductivity at 20 °C, melting point, crystal structure |
| Conductive additives | BET surface area, oil absorption, primary particle size, D50 |

A value is a number (`25`) or a range (`1.76 to 1.78`). `references` gives its
source as `field, field: URL | field: URL`; the repeat unit, polymer class and
fluorination follow from the structure and need none. A blank means that the row
does not fix the property (a bare `Celgard` has no thickness) or that no source
was found. The values are typical ones from datasheets and references, not what
a paper measured, and they are not copied into extracted records. The
assumptions behind them and the remaining gaps are listed in
[Component lookup tables](component_tables.md).

**Matching.** The reported wording in `as_stated` is looked up and never
changed. Every word must be accounted for by an alias, a role or form word, a
supplier or a dimension. `Al2O3-coated PP` and `m-Cu` therefore keep their own
names. `product` is set only when the paper states the grade. Known blends are
joined in alphabetical order (`CMC/SBR`), and solid electrolytes reported as the
separator get `category` = `solid-electrolyte`. The binder and conductive
additive of an electrode recipe stay as reported; the corpus charts look them up
when they count.

**Review list.** The tables never grow on their own, since a name alone cannot
show whether it is a new material or a new spelling. Extraction adds unknown
names and grades to `data/component_review.csv` with their papers, location and,
where the text has one, a sentence. Fill in `decision`:

| `decision` | Effect |
|---|---|
| `alias` | `name` becomes a spelling of the row `table_name` / `table_product` |
| `add` | A new material `table_name` or, with `table_product`, a new grade of it |
| `paper_only` | A lab-made material: stays out of the tables and is not asked about again |

Then apply the decisions and update the papers already extracted. No model is
called:

```bash
uv run python update_component_names.py --apply-review           # preview
uv run python update_component_names.py --apply-review --write --merge
```

If any decision is invalid, no table is changed.
`A_LIME_UPDATE_COMPONENT_REVIEW=0` stops extraction from adding names.
