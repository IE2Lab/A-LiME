# Unified observation view

The observation view is a deterministic projection of saved extraction JSON. It
combines main-paper and attached SI evidence without moving or rewriting those
files. It runs offline, costs no model calls, and updates whenever a paper's graph
is written. The normal scheduled corpus merge also refreshes the combined view.

## Build and use

Backfill existing saved extractions once after upgrading:

```bash
.venv/bin/python build_knowledge_graph.py --merge
```

This writes `observations.jsonl` beside each paper's `knowledge_graph.ttl`, and
`data/alime_kg_observations.jsonl` beside the combined graph. A custom corpus
filename gets `<corpus-stem>_observations.jsonl`. JSONL holds one observation per
line; the source JSON remains unchanged. New extractions update their own view;
run `--merge` to refresh the combined corpus after direct single-paper runs.
Scheduled flows already merge after extracting data.

```bash
# Coverage includes flagged evidence, grouped by paper, document role and source.
.venv/bin/python build_knowledge_graph.py --query observation_coverage

# Evidence excluding flagged/rejected results and rejected papers.
.venv/bin/python build_knowledge_graph.py --query observations

# Possible duplicate/conflict pairs for review.
.venv/bin/python build_knowledge_graph.py --query observation_candidates

# Export all evidence, or filter by review status. Nested CSV cells contain JSON.
.venv/bin/python build_knowledge_graph.py --export observations --out data/observations.csv
.venv/bin/python build_knowledge_graph.py --export observations --usable-only --out data/observations.jsonl

.venv/bin/python build_knowledge_graph.py --ask \
  "Show ionic conductivity observations from manuscripts and SI, with temperature, units, review status and source locations."
```

`--usable-only` includes unreviewed evidence and possible duplicates. It filters
review statuses; it does not establish comparability or perform deduplication.
Raw source-specific queries remain available. The Q/A schema now teaches the
model to use `alime:Observation` for questions spanning sources, return evidence,
and distinguish points, summaries and experiments. Check generated SPARQL.
Queries that count every node with `alime:measuresProperty` now also see the new
observations alongside legacy panels, series and measurements. Select an explicit
RDF type (`a alime:Observation`, or the intended legacy type) to avoid counting
both representations of the same evidence.

## What one observation means

| Field | Meaning |
|---|---|
| `observation_id` | Stable evidence IRI, based on the source result and point/metric. Rebuilding unchanged evidence preserves it. Re-extraction or a changed source layout can change IDs. |
| `doi`, `publication_year` | The parent paper, including for SI. |
| `sample_id`, `subject_type`, `sample` | Extracted subject identity and available chemistry, components, electrolyte amounts and mole fractions. Chemical aliases remain grouped under their chemical ID. |
| `experiment_id`, `identity_status` | Experiment identity is currently unknown (`null`). A known sample ID means `extracted_description`, not verified experimental identity. |
| `property_fom`, `value`, `unit` | The property and source-scale numerical value/unit. |
| `canonical_value`, `canonical_unit` | A supported conversion for comparisons. Missing/unsupported units stay unknown; the view does not invent a percentage or temperature unit. |
| `x`, `x_quantity`, `x_unit`, `x_category`, `x_index` | Curve coordinates or categorical labels. Category indices are not numerical experimental coordinates. |
| `conditions`, `cell_design` | Available conditions and construction details, including provenance markers such as `default`, `paper_text`, `supplementary`, `inferred`, `digitized_axis`. A series run at three or more settings (a rate test) gives them all in `value`, ascending; the setting of one point is not recorded. |
| `source`, `extraction` | Document role, source file, extracted JSON file, SI checksum, result IRI, figure/panel/row/point location, JSON pointer, method and model. Legacy upgraded layouts point to their original figure with `normalized_layout: true` and normalized series/point indices. |
| `value_as_stated`, `property_as_stated`, `statement` | Available original wording. Unit/value-origin evidence remains in separate fields. |
| `observation_kind`, `derivation` | What the number represents and how it was obtained. |
| `review_status`, `paper_review_status`, `review_note`, `warnings` | Review state and extraction warnings. Source-result reviews propagate; explicit observation reviews override them. |
| `is_this_work`, `cited_reference` | Result ownership. Missing ownership remains unknown. |
| `comparison_key`, `possible_duplicates`, `possible_conflicts` | Conservative candidate links for review, never automatic merges. |

Three observation kinds are available:

- **`reported`**: one scalar from text or a table.
- **`digitized_point`**: one finite numeric curve point or categorical figure
  value. Numeric points are included even without `--points`; that flag still
  controls the separate legacy `DataPoint` representation.
- **`derived_summary`**: capacity/capacitance retention from at least two
  sequential points (`100 * final_y / initial_y`, in percent), or the arithmetic
  mean of an efficiency curve. Derivation records the input series, number of
  points, interval, initial/final values, input unit and formula. Means are not
  time-weighted. A retention-versus-cycle curve is already normalized and does
  not receive another final/initial retention calculation.

A temperature sweep's observations use its digitized temperature coordinates
instead of a constant/default series temperature. Reciprocal or unresolved
temperature axes retain their coordinates, remove the misleading fixed
temperature and flag the observation. Ambiguous multi-property curves retain
their numbers as `other`, flagged, without an invented property/unit conversion.

## Candidate matching and analysis

Matching is restricted to the same paper, extracted subject, property, canonical
unit, conditions (including provenance), cell design, coordinate/category,
qualifier and result ownership/citation. Equal canonical values receive
`possibleDuplicateOf`; unequal values receive `possibleConflictWith`. No links
are generated across different result owners or papers, missing subjects/units,
ambiguous properties, or derived summaries. Different points from the same
source result are not treated as duplicate evidence.

These are candidates based on extracted descriptions: identical missing context
does not prove that two observations came from the same experiment. No values
are dropped or averaged. Review candidates before counting independent results.
Incomplete sample descriptions can still split one sample or conflate distinct
samples; resolving experimental identity remains a curation task.

For trend analysis, choose the appropriate property, observation kind,
coordinate/interval and units; filter the conditions and review/ownership policy;
resolve repeated reporting; then group by the composition or design of interest.
Do not pool every point of a long curve with single table values or a derived
mean as if they were equally many independent experiments.

For example, query canonical conductivity across sources while requiring an
explicit or digitized temperature (excluding assumptions and inherited context):

```sparql
SELECT ?doi ?observation ?kind ?conductivity_S_cm ?temperature ?temperatureUnit ?document ?locator WHERE {
  ?observation a alime:Observation ; alime:inPaper ?paper ;
    alime:measuresProperty prop:ionic_conductivity ;
    alime:canonicalValue ?conductivity_S_cm ; alime:canonicalUnit "S/cm" ;
    alime:observationKind ?kind ; alime:sourceDocument ?document ; alime:sourceLocator ?locator ;
    alime:underProtocol/alime:temperature ?t .
  ?paper dcterms:identifier ?doi .
  ?t alime:value ?temperature ; alime:unitLabel ?temperatureUnit .
  FILTER NOT EXISTS { ?t alime:valueSource ?source . FILTER(?source != "digitized_axis") }
  FILTER NOT EXISTS { ?observation alime:reviewStatus ?status . FILTER(?status IN ("flagged", "rejected")) }
  FILTER NOT EXISTS { ?paper alime:reviewStatus "rejected" }
}
```

SI is included through the parent's `supplementary_extraction` list. Standalone
SI output from a failed/skipped main route remains outside normal corpus
discovery until attached to a parent extraction. Older per-paper graphs require
the offline backfill; simply exporting an old graph cannot recover observations
that were never built. The view preserves extracted data and does not fill gaps
in the extraction itself.

Freeze a final analysis with `--merge --snapshot`. Snapshot graphs contain the
observation view and can be queried/exported directly using
`--corpus data/kg_snapshots/<id>/alime_kg.ttl.gz`. This separates reproducible
analysis from ongoing collection and corrections.
