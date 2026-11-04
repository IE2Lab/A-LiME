# Evidence-grounded unit repair

Status: the initial opt-in implementation is present in `libs/repair/units/`.
Composition and scalar measurement repairs, rules/LLM modes, shared pipeline
integration, provenance, reprocessing and rollback are implemented. Automatic
condition/axis/header-multiplier changes remain deferred as described below.
The automated source fixtures do not replace a manually adjudicated held-out
paper evaluation; the default remains `off`.

Validation performed offline on 2026-11-03:

- Source fixtures and mocked models cover the shared main/SI extraction hook,
  saved JSON/KG/observations, source conflicts, numeric preservation, lookup
  isolation, cache invalidation, reprocessing, and rollback.
- The broad regression run passed 704 tests and skipped 13. Two previously
  reproduced unrelated failures were excluded (`test_elsevier_handles_failed_image_download`
  and `test_vlm_filter_skips_non_plot_images`). One further existing test failed:
  `test_local_table_wins_for_hf_and_fluoride_salts` expects an HF entry absent
  from the CSV. The lookup implementation, registry, CSV and that test match HEAD.
- After tightening rollback to preserve solver options and leave unrelated
  recipes untouched, the focused regression passed 267 tests (one skipped).
- A rules-only dry run on the supplied SI JSON completed with zero accepted
  unit changes and left the extraction file byte-for-byte unchanged. This is
  not evidence that its chemical identities or compositions are complete.
- No live Ollama call or manually adjudicated precision benchmark was run.

## Objective and boundary

Recover unit information that extraction missed or misread, then rerun the existing deterministic converters. The model retrieves evidence and proposes narrowly scoped input corrections. It never supplies conversion factors, canonical values, mole fractions, densities, or replacement physical models.

Support electrolyte composition, measured properties, and measurement conditions through separate adapters. Start automatic application with composition units and scalar measurements. Inspect all domains from the outset; defer automatic changes to digitized curves, axis scales, and unsupported denominator conventions until their adapters are validated.

Successful conversion alone is not proof of correctness. A missing salt unit can currently be assumed to be M, a bare percent assigned a basis by ingredient category, and an unspecified solvent ratio interpreted as volume parts. These successful but assumption-dependent cases must be eligible for source inspection.

## Existing ownership to preserve

| Concern | Current owner | Repair-layer responsibility |
| --- | --- | --- |
| Quantity parsing and composition spelling | `libs/figure/component_names.py` | Preserve raw tokens before normalization; reuse parsing |
| Composition unit classification | `libs/unit/units.py` | Request a supported interpretation; do not copy alias tables |
| Mole-fraction equations, assumptions, density models | `libs/unit/molar.py` | Collect diagnostics and rerun; do not solve independently |
| Pure-component density lookup and estimation | `libs/unit/density.py`, `SMILES/registry.py` | Report missing dependency and route to existing machinery |
| Per-record SI metadata filling | `libs/supplementary/context.py` | Consume existing evidence first; search only residual gaps |
| Recipe reconstruction and ingredient roles | `libs/formulations.py` | Respect quarantine; do not change ingredients or roles |
| Missing chemical identities | `libs/repair/` | Leave SMILES work in its current agent |
| Property normalization and canonical conversion | `libs/figure/property_units.py` | Use existing functions for all conversions |
| Measurement normalization and printed-value check | `libs/records/schema.py` | Reuse `_verify_against_stated` behavior through a public normalization API |
| Plausibility warnings | `libs/records/validate.py`, `libs/kg/builder.py` | Recheck after a patch; never use plausible range as evidence |
| Categorical figure measurement views | `libs/records/figures.py` | Regenerate derived views after changing their authoritative source |

Do not extend `--repair llm` silently: it currently means chemical-name/SMILES repair.

## 1. Add structured diagnostics without changing conversion behavior

Add typed diagnostic records alongside existing human-readable issues, warnings, and assumptions. Initial codes should distinguish:

- Missing unit; unknown spelling; unsupported unit or physical dimension.
- Assumed molarity, ratio basis, percentage basis, or equal solvent volumes.
- Missing ratio/denominator information; ambiguous reference population.
- Source unit conflicting with extracted unit; missing table-header multiplier.
- Missing molecular weight, density, invalid recipe role, or missing source file.
- Underdetermined or inconsistent composition and out-of-range measurement.

Diagnostics identify a stable source record, component/measurement, field, existing input, and reason. Do not parse English warning strings to select repair jobs. A structural dimension registry should be shared with converters, not maintained separately in the agent.

Preserve existing return fields and statuses. An added diagnostic must not alter a conversion, select a different density model, or introduce network calls. Cover existing assumption branches, including conversion paths that return `ok`.

Audit raw-input preservation before enabling repairs. Record exact value/unit tokens, inherited header units, explicit/default/inferred sources, and ratio parsing defaults at extraction boundaries. Preserve case-sensitive evidence (`M`, `m`, `mM`) even if a normalizer later collapses a spelling. Defaults must remain distinguishable from explicit source claims.

## 2. Build one scoped candidate collector

Proposed package: `libs/repair/units/`, containing `diagnostics.py`, `collect.py`, `evidence.py`, `agent.py`, `verify.py`, `apply.py`, and `pipeline.py`.

Use adapters for active electrolyte holders, scalar measurements, and conditions. Process source records once; do not recursively repair snapshots, original-input audits, prior repair histories, or copied measurement views. The existing electrolyte iterator is recursive, so wrap or narrow traversal explicitly rather than passing an output with audit copies into it unfiltered.

Collect only residual diagnostics after SI enrichment, formulation resolution, and SMILES repair. Already supported, explicitly grounded conversions cause zero model calls. Reuse one candidate for repeated recipes only when the source scope, identity, original input, and evidence match; identical ingredient lists across different samples are insufficient.

Dependency routing is explicit: missing SMILES goes to identity repair; missing density uses the existing density hierarchy; unknown ingredient role remains quarantined; unsupported conversion goes to a deterministic converter enhancement or review. These are not unit-agent jobs.

## 3. Retrieve evidence before invoking a model

Search existing record evidence, table headers/footnotes, captions, source sentences, SI facts, and formulation definitions first. Reuse the repair corpus loading/search infrastructure, but add structured source locators: document role, asset ID, content hash, page or XML element, table/row/column, figure/panel/axis, sample, and cited-reference identity.

Scope is mandatory. A quote somewhere in the same DOI is insufficient. Evidence must apply to the particular component/property, sample, measurement temperature where relevant, and this-work/comparison attribution. Conflicting main/SI statements are recorded for review; neither document automatically wins. Shared header evidence is valid only for its actual descendant cells; paper-wide defaults must be explicit.

Try deterministic extraction of explicit units and header links first. A bounded model loop runs only for residual candidates, with tools limited to searching the selected paper/SI and proposing an interpretation or abstaining. Suggested limits: at most three model steps per distinct candidate, a configurable per-paper token/call budget, and cached unsuccessful attempts. No external web search is needed to repair what this paper states.

The existing model interface supports the configured text backend. Reuse its construction and override patterns without assuming that every backend supports native tool calling.

## 4. Define an evidence-bearing proposal, not an unrestricted JSON patch

Each proposal includes:

- Candidate and source-record IDs, original-input hash, and allowed target field.
- Proposed unit interpretation, optional supported denominator/basis, and reason code.
- Exact quote or verified header/cell linkage plus structured source locators.
- Agent/rules version, model identifier, and attempted actions.

The model cannot propose a JSON pointer outside its candidate, arbitrary code, a calculated value, ingredient additions, a different density, or a different density model. Validate proposals with a strict schema and reject unknown actions/fields.

Examples eligible for automatic application after verification:

- A table cell lacks a conductivity unit; its applicable header explicitly says `mS cm−1`.
- An electrolyte salt was assigned M by default; its preparation sentence explicitly says `mol kg−1` for that same formulation.
- A `1:1` solvent ratio was defaulted to volume parts; the sample preparation explicitly states `by weight`.
- A bare additive percent has an explicit total-electrolyte mass basis in its footnote, supported by the converter.

Examples requiring abstention or a separate task:

- Both M and m are plausible and the source does not resolve them.
- Choosing a unit or exponent solely because it makes a value plausible.
- Missing density, missing SMILES, absent recipe quantities, or conflicting source claims.
- Converting gravimetric to areal capacity without an applicable loading, or C-rate to current without a documented capacity basis. These remain outside the initial repair scope even when an additional physical model could be constructed.
- Percent explicitly relative to solvent mass when the current equation assumes total electrolyte mass: recognize the evidence, but do not relabel it `wt%` and apply the wrong equation.

## 5. Verify independently and apply transactionally

Required gates, in order:

1. Original input and source hashes still match; target remains within the allowed field set.
2. Quote exists in the source, or header/footnote applicability is deterministically established.
3. Component/property/sample/document scope and citation attribution match without unresolved conflict.
4. Proposed unit is recognized by the existing converter and has the correct dimension and denominator semantics. Explicit source-supported M-to-m changes are allowed because they correct the extracted interpretation; do not pretend they are direct dimensional conversions.
5. Original numeric value remains unchanged in the first release. Reusing an existing printed-value correction is permitted; new header-exponent/value repairs are a later separately gated operation.
6. Run conversion and validation on a copy, using the same density inputs, solver options, and dependencies as the baseline. The model never sees an acceptance rule based solely on plausibility or improvement in resolved counts.
7. Accept independently proven input metadata even if another dependency remains unresolved. Record input repair and downstream conversion outcome separately. New inconsistencies block committing derived mole fractions/canonical outputs; retain a proposed correction for review rather than falsely declaring full resolution.

Apply a recipe-level patch as one transaction so ratio bases cannot become mixed through partial updates. Preserve original reported fields in an immutable repair audit. Feed a verified effective-input view to existing converters; do not overwrite the paper's archived extraction. Expose effective unit/basis and provenance clearly in JSON and KG so consumers can reproduce the calculation.

V1 may store a basis claim, but it cannot apply unsupported semantics. Introduce typed solver basis support in a separate tested change only when required; include that basis in conversion signatures. Do not add a field that the solver ignores.

Use one shared density snapshot during baseline and candidate checks. Trial verification must not write density-cache/CSV changes or trigger fresh independent PubChem lookups. Density fetching stays in the established preprocessing/lookup path; a new density answer invalidates derived checks and is recorded as a dependency change.

## 6. Integrate once in the common per-paper pipeline

Proposed order:

1. Original extraction and normalizers, including existing printed-value checks.
2. Existing SI enrichment, formulation reconstruction, finalization, electrode enrichment, structure backfill, SMILES repair, and final role validation.
3. Existing deterministic unit inspection/conversion produces the baseline and typed diagnostics.
4. Optional unit repair collects residual jobs, retrieves evidence, verifies candidate inputs, and commits accepted effective-input patches.
5. Recompute only affected measurements/recipes using current normalization/conversion functions. Regenerate categorical figure views where applicable.
6. Save JSON, then build KG and reports from the same final state.

The common hook belongs in `download_and_extract.py` around its current mole-fraction annotation/save boundary. Main manuscripts and SI already call the shared pipeline, so both receive the same hook. Keep `run_search_and_extract.py` and `flows/alime_flow.py` as option-forwarding entrypoints. `download_pdf.py` remains acquisition-only.

Controls: `--repair-units off|rules|llm`, initially default `off`; optional `--repair-units-model`; corresponding explicit flow parameters and environment variables. Rules mode uses source-grounded deterministic recovery only. Existing `--repair` semantics remain unchanged. Agent construction is lazy; disabled mode does not require an LLM or read extra sources.

Include repair mode, relevant model/backend identity, repair/schema versions, source fingerprints, converter version, and dependency/options fingerprints in SI extraction and repair-result cache keys. Reuse verified results only after input/source checks. Persist accepted paper-scoped interpretations, never a global unit/name alias learned from one paper.

## 7. Audit, reports, KG, and reprocessing

Add `unit_repair` results with `not_needed`, `repaired`, `needs_review`, `unresolved`, `unsupported`, or `failed`, plus a separate downstream conversion status. Retain original diagnostics; mark an issue superseded only by the successful matching candidate, never by chemical name or DOI alone.

Register candidate-specific issue kinds for unresolved units, conflicts, accepted repairs, and failed verification. The reporting agent summarizes the structured results without applying corrections itself. KG exports effective-unit and evidence provenance and preserves relevant outstanding warnings. A repaired unit never automatically grants a human `accepted` review status.

Provide a standalone reprocessing command for existing JSON with an explicit file/DOI selection. Default to a sidecar dry-run report; an explicit write mode creates a backup, performs atomic output replacement, and rebuilds the corresponding KG. Refresh the merged corpus only when requested. Main/SI embedded copies must remain synchronized; do not process the same document twice.

Make repeated runs idempotent using source/input/proposal fingerprints. Keep model version/budget information for reproducibility; a timeout or malformed response leaves existing output intact and reports the failure. Rollback restores the original effective-input view and regenerates derived values without altering curated lookup rows.

## 8. Delivery phases and verification

1. **Diagnostics and provenance:** additive structured diagnostics, raw-unit preservation, read-only candidate reports. Characterize current normalizer assumptions and key collisions before enabling repairs.
2. **Deterministic repairs:** grounded header/sentence recovery and strict verification, composition/scalar adapters, transaction/audit support, no model required.
3. **Bounded agent:** residual evidence retrieval, rejection/abstention, budgets, caches, CLI/flow integration. Keep automatic application opt-in.
4. **Historical reprocessing and KG:** dry-run/write workflow, synchronized SI results, final evidence export, reporting.
5. **Extended scope:** conditions, axis metadata and explicitly printed header multipliers after separate validation. Curve changes require rebuilding affected derived metrics and checking log/linear axis semantics; never multiply archived digitized points blindly.

Use existing tests for units, records, figures, SI, density, formulations, repair, and KG. Add focused offline tests with mocked models and source fixtures:

- M versus m versus mM; micro prefixes; Unicode exponents; kg/m3 versus g/mL; affine temperature units where supported.
- Missing/unknown units, missing amounts, successful-but-assumed M, bare percent, inherited ratio units, and solvent-versus-total denominator conventions.
- Table header/footnote scope, multi-panel figures, main/SI conflicts, comparison rows, different samples/temperatures, and fabricated quotes.
- Existing printed-exponent correction is not applied twice; a header exponent is not invented.
- Missing density/SMILES/role is routed without model unit guessing; empirical solvent density never becomes a salt density or a measured source fact.
- Accepted metadata with still-unresolved conversion remains explicitly unresolved; stale fractions are cleared when inputs change.
- Valid inputs, disabled mode, unrelated records, raw snapshots, numeric curve points, and CSV aliases remain unchanged.
- Identical repeated runs make no new model calls; cache invalidates on relevant source/option/dependency changes; malformed responses, budget exhaustion, and conflicting patches fail safely.
- Shared source copies, legacy parallel arrays, main/SI execution, JSON/KG agreement, concurrent writes, and rollback are covered.

Benchmark on a fixed manually adjudicated mix of correct, recoverable, ambiguous, and unrecoverable records; include held-out papers from different publishers. Measure accepted-repair precision, coverage, abstention, false modifications of correct data, calls/tokens/time per distinct candidate, and downstream conversion correctness. Use the same frozen density inputs for before/after comparisons.

Release gates: all existing relevant tests pass; no changes with repair disabled; no model calls for explicitly grounded valid conversions; every accepted repair has verified scope/evidence and reproducible deterministic output; no automatic correction in ambiguous/conflicting fixtures; zero false modifications in the adjudicated regression set. Report sample sizes and observed precision rather than claiming universal error correction. Keep default off until these gates and a held-out evaluation are reviewed.
