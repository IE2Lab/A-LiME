# Extracted data summary

Use the counting controls to see how often each chemistry, cell format, material, or
measured property appears across the extracted papers.

**Cell format** groups housings such as CR2032 under **coin**. A paper
that reports both coin and pouch cells counts once in each group.
Records without a known format are omitted from this chart.

See [Dataset growth](../corpus-growth/index.md) for changes over time and publisher coverage.

Select **PDF** or **PNG** on any histogram to export the visible categories
with the current record and counting options. PDFs use embedded fonts and
vector bars. PNGs are 4,200 pixels wide at 600 dpi. For the two-panel
comparison of papers and records across all origins, run
`python corpus_stats.py --out reports/corpus_stats --format pdf png --dpi 600`.

Separator, binder, current collector and conductive additive counts use the
[curated names](../chemical_identity.md#separators-binders-current-collectors-and-carbons)
across spellings, grades and physical forms. Solid electrolytes reported as the
separator share one bar. Binder counts include the cell description and both electrode
recipes. A recognized blend such as CMC/SBR contributes once to each
named binder. Repeated mentions of the same binder count once per record.
Missing names and generic labels such as “binder” are excluded.

```{raw} html
<p><a href="../_static/corpus-stats/index.html">Open the full-width summary</a></p>
<iframe src="../_static/corpus-stats/index.html" title="Interactive summary of extracted data"
        style="width: 100%; height: 75vh; border: 0;"></iframe>
```

## Distributions of measured values

Run `corpus_distributions.py` offline to compare ionic conductivity, viscosity,
specific capacity and Coulombic efficiency across figures, tables and text.
It uses the paper and source deduplication from `corpus_stats.py`, including
the main article and supplementary information. It excludes benchmark
predictions. To limit the input, put one or more `extracted_data.json` paths
before the options.

```bash
# Default four-panel figure with half violins and individual observations
uv run python corpus_distributions.py

# Median bars and individual paper medians by chemistry
uv run python corpus_distributions.py --plot bar+swarm --group-by chemistry \
    --chemistries lithium-ion sodium-ion lithium-metal zinc-metal \
    --level paper --properties capacity_retention coulombic_efficiency \
    --out reports/corpus_distributions/bar_swarm

# One pooled distribution of table measurements, excluding cited rows
uv run python corpus_distributions.py --plot violin --origin table --exclude-cited \
    --group-by none --properties ionic_conductivity --format svg pdf png \
    --out reports/conductivity

uv run python corpus_distributions.py --list-properties
```

Use `--plot violin`, `--plot bar`, `--plot swarm` or join any layers with
`+`. Outlined circles mark medians. Dark lines span the 25th to 75th
percentiles. Bars start at zero and end at the median. Violin widths
represent Gaussian kernel densities scaled to equal peak widths and drawn
over each group's observed range. Groups with fewer than three observations
or no variation show points instead. Swarm dots can overlap at high density.
All included values contribute to the summaries.

### Choosing the sample

- By default, `--level record` counts each table or text measurement, each
  categorical figure value and the median of each numeric curve once.
  `--level point` counts every digitized point separately, giving densely
  sampled curves more weight. `--level paper` takes the median of record
  values for each DOI, property and group.
- `--group-by origin` compares figures, tables and text. Use `source` to
  compare main articles with supplementary information or `none` to pool
  them. Add `--chemistries` to filter any of these views.
- Values can recur in different parts of a paper or across papers.
  The distributions summarize extracted evidence across experimental
  conditions. Sample sizes do not establish independent replicates.

### Selecting battery chemistries and electrolyte ions

Use `--list-groups` to see the available names and counts for the requested
properties and sampling level. It prints a table without writing any files.

```bash
uv run python corpus_distributions.py --group-by chemistry --list-groups
uv run python corpus_distributions.py --group-by cation --list-groups \
    --properties ionic_conductivity viscosity

uv run python corpus_distributions.py --chemistries lithium-ion sodium-ion lithium-metal zinc-metal \
    --properties specific_capacity coulombic_efficiency --out reports/corpus_distributions/selected_chemistries
uv run python corpus_distributions.py --ions Li Na Zn --properties ionic_conductivity viscosity \
    --out reports/corpus_distributions/selected_cations
uv run python corpus_distributions.py --group-by anion --ions FSI TFSI PF6 \
    --properties ionic_conductivity viscosity --out reports/corpus_distributions/by_anion
```

`--chemistries` and `--ions` accept names in display order, ignoring case.
Without an explicit grouping, they select chemistry and cation grouping
respectively. Combine them to compare cations within selected chemistries.
Omit the selection to show all identified groups in descending count order,
up to six per figure. A panel only shows groups with data for that property.
Chemistry grouping omits Other, unspecified and multi-chemistry records.

`--group-by cation` (alias `ion`) uses the salt cation symbol. `--group-by anion`
uses the salt anion family. Both reuse the salt name and SMILES classifiers
from `corpus_stats.py`. A formulation with LiFSI and LiTFSI counts once for
Li and is excluded from single-anion comparisons. Missing, unresolved and
mixed assignments are recorded in `exclusions.csv`. A battery label alone
does not supply an ion assignment. Conductivity and viscosity describe the
whole sample, so these groups do not establish individual ion contributions.

### Reported recipe amounts and test conditions

Use `--recipe` or `--conditions` alone for all available fields in that
category, or supply the names you want. Combine either flag with an explicit
`--properties` list to include figures of merit in the same run.
`--list-properties` shows the field names, units and shortcuts.

```bash
# Reported solvent ratio parts and salt concentrations by salt cation
uv run python corpus_distributions.py --recipe volume_ratio weight_ratio molarity molality \
    --ions Li Na Zn --out reports/corpus_distributions/recipe

# Separate panels for the different bases used to report additive amounts
uv run python corpus_distributions.py --recipe additive_amount \
    --ions Li Na Zn --out reports/corpus_distributions/additives

# Test conditions and negative-to-positive electrode capacity ratio
uv run python corpus_distributions.py --conditions temperature current_density C_rate n_p_ratio \
    --chemistries lithium-ion sodium-ion lithium-metal zinc-metal \
    --out reports/corpus_distributions/conditions

# Preview the number of contributing papers for each setting
uv run python corpus_distributions.py --conditions voltage_range cycle_number cathode_loading \
    --level paper --group-by chemistry --list-groups
```

Each recipe component contributes its own reported amount once per series
or row. A 3:7 v/v mixture contributes 3 and 7 parts. A 30:70 mixture
contributes 30 and 70. The plot therefore describes how authors wrote the
ratios. Explicit percentages have separate panels. Molarity uses mol/L
and molality uses mol/kg. The script never calculates either from density
or from the pipeline's mole fractions.

For conditions, the script counts each distinct setting once per series or
row, including measurement-specific settings. A rate schedule of 0.1, 0.5,
1 and 0.1 C contributes three values. `current_density` expands to
`areal_current_density` and `gravimetric_current_density`. The existing
`--properties current_density` selects measured results instead.
`voltage_range` plots the lower and upper limits separately. `cycle_number`
uses explicit cycle annotations. The script skips digitized x-axis grids
and free-text condition descriptions. `--level point` keeps the same
recipe and condition counts. `--level paper` takes a median per DOI,
field and group.

Reported status relies on the extraction metadata. Explicit values from
the paper or supplement and unmarked structured values are eligible.
The script excludes tagged defaults, inferred amounts, ambiguous percentages
and lone-solvent ratio placeholders. Older extractions can lack provenance
for normalized values, including room temperature stored as 25 °C.
Review the field paths, source markers, component names and extracted
values in `values.csv` when checking a result against the paper.

### Units, scales and source data

Each panel uses one canonical unit. For example, `specific_capacity`
uses mAh/g, `areal_capacity` uses mAh/cm² and `capacity` uses mAh.
Charge and discharge capacities have separate property names. The script
uses stored canonical values in the expected unit or converts compatible
reported units. It skips ambiguous properties, log-transformed labels,
explicit inequalities, invalid values and incompatible units. It applies
the project's plausibility ranges before computing medians. Use
`--include-flagged` to retain out-of-range values.

Automatic scaling uses a log axis for positive values spanning at least
two orders of magnitude unless bars are present. Density is estimated in
log₁₀ space on log axes. Quartiles and medians always use the original
canonical values. Override with `--scale linear` or `--scale log`.

The default directory is `reports/corpus_distributions/`. Each figure
holds up to four panels. PDF and 600 dpi PNG are the defaults. SVG keeps
text editable. Swarms above 2,000 values per group are rasterized at
600 dpi in vector files. Use separate `--out` directories to keep variants.

- `values.csv` contains the plotted observations with DOI and zero-based
  row or series indices. Paper medians span records and omit these indices.
- `summary.csv` reports quartiles, counts, contributing papers, raw value
  counts and axis scales for each group.
- `exclusions.csv` counts rejected raw values by source record and reason
  within the requested selection. Review exclusions and unusual values
  against the original sources before publication.
