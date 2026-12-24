# Repair and review

Extraction is forgiving by design: a name that will not resolve or a unit that
is missing does not abort a paper. This page covers the tools that find those
gaps and close them: two optional repair steps, warnings, SHACL validation, and
human review decisions.

Both repair steps share one rule: **a model may only point at text the paper
wrote.** It never supplies a SMILES, a conversion factor or a number. Every
answer passes deterministic checks before it is accepted.

## Chemical-name repair

Some names never resolve to a SMILES because they are acronyms the paper
defines once ("diglyme (G2)"). Name repair works through each unresolved name
in stages, each cheaper and more trustworthy than the next:

1. **Look it up again.** The lookup table may have grown, or a PubChem outage
   may have passed.
2. **Material rules.** Non-integer formulas (`Li5.4PS4.4Cl1.6`) and names with
   material words (`Ta-doped LLZO`, `PVDF membrane`) are not molecules, so no
   SMILES is expected (`non_molecular`).
3. **The name itself**, when it is a full name, through PubChem and OPSIN.
4. **Definitions in the paper**, found by pattern ("fluoroethylene carbonate
   (FEC)").
5. **Mixture names** (`LiCl-LiBr-KBr`, `TFETHF/LiFSI`), split into parts that
   must each resolve, at most two levels deep.
6. **A bounded model loop** (only with `llm`). The model may search the paper
   and propose a full name. An answer is accepted only if its quote is verbatim
   in the paper or SI, contains both the name and the full name, and the full
   name resolves to a structure.

Results are `resolved`, `non_molecular` or `needs_review`. Only the first two
are stored, in `data/paper_name_resolutions.json`, so later extractions of that
paper resolve the name directly. Repaired entries carry
`smiles_source: "repair"` with the supporting quote, and the output lists
everything under `smiles_repair`.

Abbreviations that the local table *did* resolve are checked in every run,
without a model: the table's "DEE" is diethyl ether, but a paper may define it
as 1,2-diethoxyethane. When the article (or the SI) defines the abbreviation
as a different compound, that structure is used, marked `smiles_source:
"main_text_name"` (`"supplementary_name"` for the SI) with the quote in
`smiles_evidence` and the old structure in `replaced_smiles`; the output lists
the corrections under `label_definitions`. A definition that is only a
fragment, names no isomer, or conflicts with another one changes nothing.
SI results reused from an earlier run are not checked again.

**During extraction**, use `--repair rules` (no model calls) or `--repair llm`
on any entry point, or set `A_LIME_REPAIR`. `--repair-model` overrides the
model. It runs after the structure step and before mole fractions, so repaired
SMILES reach the conversions and the graph in the same run.

**After a run**, repair the SMILES failures the run logged:

```bash
uv run python -m libs.repair                       # latest run with failures, dry run
uv run python -m libs.repair --run 11 --no-llm     # deterministic stages only
uv run python -m libs.repair --doi 10.1002/batt.70496 --llm-model qwen3.8:27b
uv run python -m libs.repair --all --write         # every logged failure; store verified results
uv run python -m libs.repair --apply-report reports/smiles_repair/<run>.json   # store a reviewed dry run
```

Without `--write` or `--apply-report`, nothing outside
`reports/smiles_repair/` changes. `--max-steps` (default 6) bounds the model
loop per name. Re-extract a paper to apply stored resolutions to its JSON.

## Unit repair

Unit repair recovers units that extraction missed or misread, then reruns the
existing converters. It inspects missing and unknown units, bare percentages,
inferred ratio bases, and disagreements with the source, including recipes
that converted successfully only because of an assumption (such as a missing
salt unit read as M). Valid units cost no model calls.

- `rules` recovers explicitly scoped units from source sentences and from
  XML and DOCX table headers.
- `llm` adds a bounded evidence search for what is left. Both modes use the
  same verifier. A quote must bind the sample, the chemical or property, and the
  unchanged number.

Original `value`, `amount`, `concentration` and `unit` fields stay as they
were. Accepted entries carry `unit_repair.effective_unit`, the input hash and
the evidence; mole fractions and canonical values are recomputed from it. The
top-level `unit_repair` report separates accepted repairs from the conversion
status, since a correct unit can still leave a recipe unresolved for another
reason. In the knowledge graph, quantities keep the original unit and add
`alime:effectiveUnitLabel` and `alime:unitRepairEvidence`.

Left for review rather than changed: conflicting main and SI statements,
unsupported percentage bases, ambiguous sample scope, image-only table headers,
axis changes and header multipliers. Conditions and axis units are inspected
but not changed automatically.

**During extraction**, use `--repair-units rules|llm` (or `A_LIME_UNIT_REPAIR`).
`--repair-units-model` overrides the model and `--repair-units-max-calls`
(default 12) caps calls per document. It runs for the manuscript and each SI
document, before the JSON and graph are written.

**On existing results:**

```bash
# Dry run: write a report, change nothing
uv run python -m libs.repair.units path/to/extracted_data.json --repair-units rules

# Apply verified repairs; back up originals; update JSON, graph and observations together
uv run python -m libs.repair.units path/to/extracted_data.json --repair-units llm --write

# Remove unit interpretations and recalculate from the original units
uv run python -m libs.repair.units path/to/extracted_data.json --rollback --write
```

`--doi` selects an existing output by DOI, and `--report` sets the report
path. Selecting a main paper also processes its SI files. Writes are backed up
as `*.before-unit-repair`, locked and replaced atomically, and an error during
replacement restores files already changed. The merged corpus is not rebuilt;
run `build_knowledge_graph.py --merge` afterwards.

Keep unit repair opt-in while you evaluate its precision on your papers.
Passing verification does not prove every source error was found, and a
`not_needed` report does not certify that the rest of the extraction is
complete.

## Warnings and plausibility

Every figure, record set and measurement has a `warnings` list. Warnings come
from the digitizer (a panel it could not read, a cut-off answer), from
normalisation (an unrecognised chemistry or property, an applied default), and
from plausibility bounds on each property (`libs/records/validate.py`). Values
are never dropped or changed because of a warning. Warnings are carried into
the graph as `alime:warning`, and a result with warnings is marked `flagged`.

## SHACL validation

With the knowledge-graph extras installed (`uv sync --extra kg`), the merged
corpus can be checked against `ontology/alime-shapes.ttl`: a salt without a
concentration, a chemical without SMILES, a series without a label. Violations
are a to-do list for the extraction side.

```bash
uv run python build_knowledge_graph.py --validate
```

The scheduled flow runs this after each merge and reports problems as a
`kg_validation` issue.

## Review decisions

You can record a decision about a whole paper (by DOI) or about one result (by
the IRI of its `DataSeries` or `Measurement` node). Decisions are kept in
`data/alime.db` and applied as `alime:reviewStatus` the next time the corpus is
merged.

```bash
uv run python -m libs.monitor.review queue                 # flagged results, with their warnings
uv run python -m libs.monitor.review set 10.1002/aenm.71422 rejected --note "review article"
uv run python -m libs.monitor.review set https://.../series/3 accepted
uv run python -m libs.monitor.review list                  # every decision in force
uv run python -m libs.monitor.review show 10.1002/aenm.71422   # full history of one target
uv run python build_knowledge_graph.py --merge             # apply them
```

Statuses are `accepted`, `rejected`, `flagged` and `unreviewed`. Canned queries
and `--export observations --usable-only` exclude flagged and rejected results
and rejected papers. See [Unified observations](unified_observations.md).

## Run reports

After each scheduled run, a reporting agent groups the run's recorded issues
and writes a report to `reports/`. See
[Schedule extraction runs](automation.md#the-reporting-agent).
