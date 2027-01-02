# Electrolyte compositions and mole fractions

Papers describe electrolytes in many ways: `1 M LiPF6 in EC/DMC (1:1 v/v)`,
`4 m LiFSI`, `20 wt%`, `EO:Li = 20:1`, or a label like `E1` defined once in the
experimental section. A-LiME reconstructs each recipe, keeps it exactly as
reported, and adds mole fractions beside it so electrolytes can be compared
across papers.

## How a recipe is stored

Each electrolyte has four lists: `solvents`, `salts`, `additives` and
`fillers` (the ceramic phase of a composite polymer electrolyte). Every entry
is a name, a number and a normalised unit:

- solvent shares of a ratio: `EC/DMC 1:1 v/v` becomes EC `1 v:v` and DMC
  `1 v:v`; a lone solvent is `1 v:v`;
- salt concentrations: `1 M`, `4 m`, `20 wt%`;
- additive and filler amounts: `2 wt%`.

A concentration written into a name (`1 M LiPF6`) is moved into its field.

## Paper-local labels

Before measurements are extracted, the manuscript and SI are scanned for
formulation labels (`libs/formulations.py`). A label such as `1 M E1` is
expanded only when the source defines its complete recipe: the concentration
belongs to the conducting salt and volume ratios belong to the solvents.
Conventional `denoted as` definitions are parsed without a model, including
blends ("1.5 M LiFSI in an acetonitrile (AN)-DCM mixture (1:4, vol)"), and so are
lists that pair labels with recipes ("the BE and TA-DCM electrolytes were 1.0 M
LiPF6/EC-DMC (1:1, vol) and 1.5 M LiTFSI/AN-DCM (1:4, vol), respectively"); a list
that cannot be read whole defines nothing. Other conventions can use the text model, with checks on the quotation, the
ingredients and the quantities. Definitions are scoped to their DOI, and
main-manuscript definitions are also passed to SI extraction. A paper-local
label is never added as a chemical alias. A longer label that names one
electrolyte ("cell with FA-DCM electrolyte") takes its recipe when the record's
own ingredients fit it.

**Recipes spread over several places.** A paper often gives a label in the
main text, the full recipe in an SI table row, the ratio basis in a caption,
and the total salt concentration somewhere else. `libs/recipes.py` lets a model
propose such recipes with one quote per piece, and trusts none of it:

- every quote must occur verbatim in a passage that was sent;
- every amount must be printed next to its component, and all parts of a
  solvent ratio must sit in one quote;
- the ratio basis ("by volume", "molar ratio") is never taken from the model,
  only from a sentence that binds the same parts or from molecule-count tables.

Conflicting or absent evidence leaves the amounts `null` rather than assuming
"by volume". Passages pass a deterministic gate first, and at most
`A_LIME_RECIPE_MAX_CALLS` (default 2) calls are made per paper.

**Codes defined by a table.** When a composition table lists salt, solvents and
amounts beside a sample code ("1.5M HT12"), figures and sentences that print
only the code take that recipe. Rows with a missing amount, codes with two
different recipes and records that list another ingredient are left alone.

**Series that vary the electrolyte.** A figure series plotted against
concentration takes the recipe's ingredients and solvent ratio, but never a
fixed concentration: salt, additive and filler amounts it does not state itself
stay `null`. Against composition, an unstated solvent ratio stays `null` too.
`electrolyte_resolution.swept` names the ingredients left open. This includes a
salt whose constant concentration is given only in the text.

**What gets recorded.** `formulation_context` holds the definitions and their
evidence. An applied correction keeps the previous recipe in
`electrolyte_resolution`. Conflicting definitions, unverified abbreviations and
solvent/salt assignments that contradict the lookup table go to
`electrolyte_validation` for review instead of being exported with the wrong
role, and mole fractions are withheld for those recipes. Existing extractions
must be re-run to gain these corrections.

### Salts named by a precursor ratio

"DCC (1:2 Bu2Mg/EtAlCl2 in THF)" states the reagents only as a ratio. When none
of the salts has an amount of its own, the ratio in the electrolyte's name is
read in moles and filled in as `mol:mol`; the salts' `mol_fraction` then covers
the salts only (`status: partial`), because the solvent's share is not stated.
The molarity of the complex ("0.25 M DCC") is converted to molarities of the
reagents only when the complex holds one working ion. For "0.4 M APC (2:1
PhMgCl/AlCl3)" the molarity may count complexes or Mg, so only the ratio is
filled in and both readings are listed in `precursor_ratio`.

## Mole fractions

Once SMILES are final, every electrolyte entry gets a `mol_fraction` beside its
reported `amount` or `concentration` and `unit`, which stay unchanged. The block
holding the electrolyte gets a `molar_composition` summary:

```json
"electrolyte": {
  "solvents": [{"name": "DME", "amount": 1.0, "unit": "v:v", "SMILES": "COCCOC", "mol_fraction": 0.8832}],
  "salts": [{"name": "LiFSI", "concentration": 1.0, "unit": "M", "SMILES": "...", "mol_fraction": 0.1168}]
},
"molar_composition": {
  "status": "ok",
  "electrolyte_density": 0.8688, "electrolyte_density_source": "major_solvent:DME",
  "assumptions": ["electrolyte density taken as 0.8688 g/mL (major_solvent:DME)"],
  "warnings": [], "unresolved": []
}
```

| `status` | Meaning |
|---|---|
| `ok` | Every entry resolved |
| `partial` | Fractions cover only the resolved entries; `unresolved` says why the rest are missing (no amount, no SMILES, unknown density) |
| `unresolved` | Nothing could be converted |
| `inconsistent` | The inputs contradict each other |

**Filter on `status` before comparing papers.** The experimental miner's older
parallel-list layout gets a parallel `mol_fraction` list in `Li_salt` and
`solvent`. The knowledge graph carries each fraction as `alime:molFraction`
(unit `mol/mol`) and the status on the electrolyte.

**Molarity needs a solution density.** The paper's value is used when reported;
otherwise the density of the solvent present in the largest volume. That
approximation overstates the salt share of concentrated electrolytes, so such
results carry a warning. When the salt alone would outweigh the solution, the
conversion falls back to "solution volume = solvent volume".
`libs/unit/molar.py` documents the method and every convention.

## Densities

Pure-component density is taken from the first source that has it:

1. a density reported in the paper or SI;
2. `data/solvent_salt_list.csv`;
3. PubChem, with answers cached in `data/density_cache.json`;
4. for solvents only, the empirical additive-volume model of
   [Mathieu and Bouteloup (doi:10.1021/acs.iecr.6b03809)](https://doi.org/10.1021/acs.iecr.6b03809),
   in `libs/unit/ie6b03809_si_002.py`.

The empirical model is used only for an explicitly identified solvent that is a
single neutral carbon-containing molecule with supported atom and ring
parameters, never for salts, ions, mixtures or whole electrolytes. Its
estimates carry no invented temperature and stay labelled as estimates.

An additive uses an estimate only when `data/solvent_salt_list.csv` lists the
same structure as a `solvent` and already holds its estimated density (VDE,
vinylphosphonic acid dimethyl ester, at 10 vol%). No estimate is calculated for a
compound known only as an additive, which may be a solid.

PubChem densities and estimates are written back to the CSV when the structure
is missing there or its density is blank. `ref_density` names the PubChem CID
and URL, or the empirical method. Curated densities are never replaced; a saved
estimate can later be replaced by a PubChem value. Write-back follows
`A_LIME_UPDATE_CHEMICAL_REGISTRY` and uses the same lock and backup as
[registration](chemical_identity.md#the-lookup-table-grows-as-you-extract).

To fill densities in bulk from the curated `data/solvent_salt_dict.json`
(rows are matched on RDKit canonical SMILES; every filled row gets 25 °C):

```bash
uv run python fill_solvent_densities.py --dry-run
uv run python fill_solvent_densities.py            # add --overwrite to replace existing values
```

## Check coverage

Both commands are offline and change nothing:

```bash
# How many electrolytes resolved, why the rest did not, and which solvents lack a density
uv run python -m libs.unit
uv run python -m libs.unit paper/extracted_data.json --out report.json
uv run python -m libs.unit --offline --density-model solvent_volume

# Counts by molar_composition.status, over all papers and over papers with SI
uv run python -m libs.unit.coverage
uv run python -m libs.unit.coverage path/to/extracted_data.json ...
```

`--density-model` takes `ideal_mixing`, `major_solvent`, `solvent_mixture` or
`solvent_volume`, to see how a different assumption changes the results.
