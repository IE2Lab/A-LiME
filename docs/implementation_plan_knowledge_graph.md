# Knowledge Graph Export for Extracted Battery Data

> Status: **all four phases implemented** (8 Sept 2026) with the defaults from
> the "User Review Required" table. Code lives in `libs/kg/`,
> `ontology/alime.ttl`, `ontology/alime-shapes.ttl` and
> `build_knowledge_graph.py`; the README "Knowledge graph" section documents
> usage. Phase 2: EMMO alignment pinned from domain-battery 0.20.2 /
> domain-electrochemistry 0.37.2 (`--fetch-emmo`), PubChem CID + InChIKey
> identity, SHACL shapes (`--validate`). Phase 3: Oxigraph store (`--store`),
> GraphML / Neo4j export (`--export`), question → SPARQL (`--ask`). One deviation
> from the text below: `property_names.py` already existed under
> `libs/figure/` (schema 5 added `property_fom` / `x_quantity`), so the
> builder reuses it instead of adding a copy under `libs/kg/`.

## Summary

Yes, this is feasible, and most of the hard part is already done. The
`schema_version` 5 output (`extracted_data.json`) is already a normalised,
per-series record with controlled vocabularies (`BATTERY_CHEMISTRIES`,
`normalize_component`, `parse_quantity`, condition parsers) and SMILES for every
electrolyte component. A knowledge graph is a *second serialisation* of that
same record, with two things added that the JSON cannot give you:

1. **Cross-paper identity.** `LiTFSI` in paper A and `LiTFSI` in paper B become
   the same node, so "every lithium-metal cell that used LiTFSI in DME" is a
   single query instead of a script over hundreds of JSON files.
2. **A formal vocabulary (ontology).** Classes and relations are declared once
   in an OWL/SKOS file, aligned to the community battery ontology (EMMO
   domain-battery / BattINFO), so the data is interoperable rather than
   A-LiME-shaped only.

Proposed shape, in one sentence: a new `libs/kg/` package turns each
`extracted_data.json` into an RDF graph (rdflib), written next to the JSON as
`knowledge_graph.ttl`, merged on demand into one corpus graph in `data/`, and
queried with SPARQL. It runs offline, needs no LLM call, and can be back-filled
over the papers already on disk.

## User Review Required

Decisions that change the design; defaults are what the plan assumes.

| # | Question | Default assumed |
|---|---|---|
| 1 | **Graph model: RDF/OWL (rdflib, SPARQL) vs property graph (Neo4j).** RDF is what ontologies are written in, needs no server, is plain text and git-friendly, and imports EMMO/BattINFO directly. Neo4j is nicer for visual browsing. | RDF first; Neo4j/networkx export as an optional later phase. |
| 2 | **Namespace base IRI.** Ontology and instances need a stable base. | Ontology `https://ie2lab.github.io/A-LiME/ns/alime#` (the docs site already lives on GitHub Pages), instances `https://ie2lab.github.io/A-LiME/resource/`. Change once, in `libs/kg/ontology.py`. |
| 3 | **Store raw `data_points` in the graph?** 711 points across 168 series today, so it is affordable, but curve data is not what SPARQL is good at. | Store derived scalar metrics (initial/final value, retention, cycle count) as graph facts; point the series at its JSON file. `--kg-points` flag to inline points as well. |
| 4 | **Depth of EMMO alignment.** Light: our classes are `rdfs:subClassOf` EMMO classes. Deep: emit EMMO's own quantity pattern (`hasNumericalPart`/`hasMeasurementUnit`) instead of our own. | Light alignment via a pinned mapping file. Deep alignment is Phase 2 and only if you need BattINFO-native consumers. |
| 5 | **Default on or off** in `download_and_extract.py`. It is deterministic and offline, so cheap. | On, but never fatal: a builder failure is logged as an issue and the extraction still succeeds. |

## Design

### Why RDF + rdflib

- Ontologies (EMMO, BattINFO, QUDT, ChEBI) are OWL/RDF; anything else means
  re-implementing them.
- Pure Python, supports Python 3.10 (`rdflib>=7,<8`), no server. Only
  `networkx` is installed today; `rdflib` is the one new dependency.
- Serialises to Turtle (human-readable, diffable) and JSON-LD (looks like the
  JSON you already produce, so `extracted_data.json` consumers can stay).
- Scale: ~150–300 triples per paper. rdflib in memory is comfortable to
  roughly a million triples, i.e. thousands of papers. A persistent store
  (Oxigraph via `oxrdflib`) is a drop-in swap later.

### Vocabularies

| Prefix | Namespace | Used for |
|---|---|---|
| `alime:` | our ontology (see #2 above) | every class/property we need that is A-LiME specific: figure, panel, series, extraction run, `asStated`, `inherited`, warnings |
| `battery:` / `echem:` | `https://w3id.org/emmo/domain/battery#`, `https://w3id.org/emmo/domain/electrochemistry#` | `rdfs:subClassOf` targets for Cell, Electrode, Electrolyte, Separator, CurrentCollector, chemistries (`LithiumIonBattery`, ...). EMMO IRIs are UUID-based, so they are looked up by `skos:prefLabel` once and pinned in `libs/kg/mappings/emmo_battery.json`, never typed by hand. |
| `qudt:` / `unit:` | `http://qudt.org/schema/qudt/`, `http://qudt.org/vocab/unit/` | units (`unit:DEG_C`, `unit:V`, `unit:A-PER-GM`, `unit:MOL-PER-L`). A small alias table in `ontology.py`; unmapped units keep the string in `alime:unitLabel` so nothing is lost. |
| `prov:` | `http://www.w3.org/ns/prov#` | which extraction run, model and method produced each fact |
| `dcterms:` | Dublin Core | paper title, DOI, provider |
| `skos:` | SKOS | controlled vocabularies (battery chemistry, component form, measured property) as concept schemes |
| PubChem / DOI | `https://identifiers.org/pubchem.compound:<CID>`, `https://doi.org/<doi>` | external identity for chemicals and papers |

### Core classes and relations (`ontology/alime.ttl`)

```
alime:Paper            dcterms:title, dcterms:identifier (DOI), alime:provider
  alime:hasFigure   -> alime:Figure   (alime:figureNumber, alime:imageFile, alime:caption)
  alime:hasPanel    -> alime:Panel    (alime:panelLabel, alime:xLabel/xUnit/yLabel/yUnit,
                                       alime:measuresProperty -> skos:Concept,
                                       alime:againstProperty  -> skos:Concept)
  alime:hasSeries   -> alime:DataSeries (alime:label, alime:inPanel, alime:testedCell -> alime:Cell,
                                       alime:underProtocol -> alime:TestProtocol,
                                       alime:dataFile, alime:initialValue, alime:finalValue,
                                       alime:retention, alime:cycleCount, alime:warning*)
alime:Cell             alime:batteryChemistry -> skos:Concept (BATTERY_CHEMISTRIES scheme)
  alime:hasComponent -> alime:CellComponent  (subclasses Cathode, Anode, Binder, Separator,
                                              CurrentCollector, CounterOrReferenceElectrode, OtherComponent;
                                              alime:material -> alime:Material, alime:form -> skos:Concept,
                                              alime:asStated)
  alime:hasElectrolyte -> alime:Electrolyte
      alime:hasSolvent/hasSalt/hasAdditive -> alime:ElectrolyteComponent
          (alime:chemical -> alime:Chemical, alime:amount -> alime:Quantity, alime:asStated)
alime:Material         rdfs:label (canonical name), alime:asStated*  -- shared across papers
alime:Chemical         alime:smiles, alime:inchiKey?, skos:exactMatch -> PubChem CID  -- shared across papers
alime:TestProtocol     alime:cRate / currentDensity / voltageLow / voltageHigh / temperature -> alime:Quantity
alime:Quantity         alime:value (xsd:double or list), alime:unit -> unit:*, alime:unitLabel
alime:ExtractionRun    prov:Activity; alime:model, alime:method, alime:schemaVersion, prov:startedAtTime
```

Everything canonicalised keeps its raw text in `alime:asStated`, and each series
records `alime:inheritedFromShared` exactly as the JSON does today, so the graph
never claims more certainty than the extractor had.

### IRI minting and entity resolution (the part that makes it a *graph*)

| Thing | IRI | Identity rule |
|---|---|---|
| Paper | `https://doi.org/<doi>` (local PDFs without DOI: `resource/paper/<stem>`) | DOI |
| Figure / panel / series | `resource/paper/<doi_safe>/figure/7`, `.../panel/A`, `.../series/0` | position in the paper |
| Cell | `resource/paper/<doi_safe>/cell/<sha1[:10] of canonical (chemistry, components, electrolyte)>` | series with identical cell descriptions share one cell node |
| Material | `resource/material/<slug(canonical name)>` | canonical `name` from `normalize_component`; `form` lives on the component node, so Ni foam and Ni foil are one material |
| Chemical | `resource/chemical/<InChIKey>` when RDKit is available, else `resource/chemical/smiles/<urlsafe-b64(SMILES)>`; `resource/chemical/name/<slug>` when SMILES is `null` | SMILES already resolved by `Get_smiles`; capture the PubChem CID there too and emit `skos:exactMatch` |
| Property concept | `alime:property/SpecificCapacity` etc. | `libs/figure/property_names.py` (now in place: `property_fom` / `x_quantity` on every panel and series, schema 5) maps `y_label`/`y_unit` to a SKOS scheme (capacity, capacitance, coulombic efficiency, capacity retention, voltage, ionic conductivity, current density, cycle number, time, temperature); unknown → `UnclassifiedProperty` with label kept |
| Quantity / unit | blank node or `.../conditions/temperature`; unit IRI from alias table | as parsed by `component_names` |

### Worked example (the README Figure 7 series, abbreviated)

```text
<https://doi.org/10.xxxx/abc> a alime:Paper ; dcterms:title "..." ; alime:hasFigure res:paper/10.xxxx_abc/figure/7 .

res:paper/10.xxxx_abc/figure/7/series/0 a alime:DataSeries ;
    rdfs:label "KOH" ; alime:inPanel res:paper/10.xxxx_abc/figure/7/panel/A ;
    alime:testedCell res:paper/10.xxxx_abc/cell/3f9c2a1b7e ;
    alime:underProtocol [ a alime:TestProtocol ;
        alime:currentDensity [ alime:value 1.0 ; alime:unit unit:A-PER-GM ] ;
        alime:voltageLow 0.0 ; alime:voltageHigh 1.0 ;
        alime:temperature [ alime:value 70.0 ; alime:unit unit:DEG_C ] ] ;
    alime:inheritedFromShared "binder", "current_collector", "solvents", "temperature" ;
    alime:dataFile "digitized_Figure7/Figure7_vlm.json" ;
    prov:wasGeneratedBy res:paper/10.xxxx_abc/extraction/2026-09-07T10:00:00Z .

res:paper/10.xxxx_abc/cell/3f9c2a1b7e a alime:Cell ;
    alime:batteryChemistry alime:chemistry/supercapacitor ;
    alime:hasComponent [ a alime:Cathode ; alime:material res:material/ppc-600 ; alime:asStated "PPC-600" ] ,
                       [ a alime:CurrentCollector ; alime:material res:material/ni ; alime:form alime:form/foam ; alime:asStated "Ni-foam" ] ;
    alime:hasElectrolyte [ a alime:Electrolyte ;
        alime:hasSolvent [ alime:chemical res:chemical/RUOJZAUFBMNUDX-UHFFFAOYSA-N ; alime:amount [ alime:value 1.0 ; alime:unitLabel "v:v" ] ] ;
        alime:hasSalt    [ alime:chemical res:chemical/KWYUFKZDYYNOTN-UHFFFAOYSA-M ; alime:amount [ alime:value 6.0 ; alime:unit unit:MOL-PER-L ] ; alime:asStated "KOH" ] ] .

res:chemical/KWYUFKZDYYNOTN-UHFFFAOYSA-M a alime:Chemical ; rdfs:label "KOH" ; alime:smiles "[K+].[OH-]" ;
    skos:exactMatch <https://identifiers.org/pubchem.compound:14797> .
```

### Performance metrics (`libs/kg/metrics.py`)

Pure functions over `data_points`, computed only when the panel's x property is
`CycleNumber` (or time) and the y property is a capacity/capacitance/efficiency:
`initialValue`, `finalValue`, `cycleCount` (max x), `retention` =
final/first, `meanCoulombicEfficiency`. Anything else gets only `pointCount`
and the min/max of x and y. These are the facts a "performance" query actually
filters on; the curve itself stays in the JSON.

### Legacy inputs

- `text_extraction` (the older `cell` list with `name_cathode`, ...) is mapped
  to the same `alime:Cell` shape through `normalize_component`, tagged
  `alime:extractionSource "text"`, and linked to its figure by `graph_data`.
  Where a schema-4 series already describes the same figure, the text cell is
  kept as a separate node (it is independent evidence), not merged.
- Figures without `schema_version` (pre-schema-4 outputs still on disk, e.g.
  `10.1007_s43939-023-00065-3`) get paper/figure/series/panel nodes and the
  old figure-level `metadata` block mapped as a `shared` cell with a
  `alime:schemaVersion 3` note. OCR (MatGD) figures get series and points only.

## Proposed Changes

### New: `libs/kg/` package

| File | Responsibility |
|---|---|
| `libs/kg/__init__.py` | `build_paper_graph(extracted: dict, paper_dir) -> rdflib.Graph`, `write_paper_graph(...)`, re-exports |
| `libs/kg/ontology.py` | namespaces, class/property constants, unit alias table, IRI minting helpers (`paper_iri`, `material_iri`, `chemical_iri`, `cell_hash`) |
| `libs/kg/builder.py` | walks `extracted_data.json` (schema 4, legacy, OCR) and emits triples; one function per block (`_add_cell`, `_add_electrolyte`, `_add_protocol`, `_add_series`) mirroring the `_normalize_*` split in `vlm_digitizer.py` |
| `libs/kg/metrics.py` | series summary metrics (above) |
| `libs/kg/property_names.py` | axis label/unit → measured-property concept, same style as `component_names.py` |
| `libs/kg/corpus.py` | merge per-paper `.ttl` files plus `ontology/alime.ttl` into `data/alime_kg.ttl`; `query(sparql)`; a few canned queries |
| `libs/kg/mappings/emmo_battery.json` | pinned `{alime class: EMMO IRI}` alignment, generated once by a helper that loads the versioned domain-battery Turtle and looks up `skos:prefLabel` |
| `ontology/alime.ttl` | the OWL/SKOS ontology: classes, properties, the three concept schemes (chemistry generated from `BATTERY_CHEMISTRIES`, form from `_FORMS`, property from `property_names`) |

### New: `build_knowledge_graph.py` (repo root, alongside the other entry points)

```
python build_knowledge_graph.py                 # backfill: every *_LMB_image/*/extracted_data.json -> knowledge_graph.ttl
python build_knowledge_graph.py --merge         # also write data/alime_kg.ttl
python build_knowledge_graph.py --query q.rq    # run SPARQL against the corpus graph, print a table
python build_knowledge_graph.py --format jsonld # alternative serialisation
```

This means the 168 series already extracted become a graph without a single
LLM call, and is how the builder gets exercised before touching the pipeline.

### Modified

- `download_and_extract.py` — in `_run_extraction_pipeline`, right after
  `extracted_data.json` is written: `write_paper_graph(final_output,
  paper_image_dir)` inside try/except that calls
  `report_issue("kg_build_failed", ...)`. Add `--knowledge-graph /
  --no-knowledge-graph` and `--kg-points` to `parse_args`, threaded through
  `run_download_and_extraction` and `run_local_pdf_extraction` like
  `digitization_method` is. Return `kg_path` in the `_result` dict.
- `libs/monitor/store.py` — add `kg_path TEXT` and `kg_triples INTEGER` to
  `papers` (the schema is `CREATE TABLE IF NOT EXISTS`, so add a small
  `ALTER TABLE ... ADD COLUMN` migration guarded by `PRAGMA table_info`);
  `record_attempt` accepts them.
- `flows/alime_flow.py` — `extract_paper_task` passes `kg_path` into
  `record_attempt`; add a `merge_kg_task` after extraction that rebuilds
  `data/alime_kg.ttl`; `report_task` gets a line with triple counts and
  `kg_build_failed` issues (the reporting agent already summarises issue kinds).
- `run_search_and_extract.py` — forward the new flags, nothing else.
- `SMILES/get_smiles.py` — return the PubChem CID alongside the SMILES (it is
  on the same `compound` record) so `chemical_iri` can emit `skos:exactMatch`.
  Non-breaking: keep the existing return and add a `last_cid` attribute or a
  second method.
- `libs/figure/vlm_digitizer.py` — no schema change. Only if InChIKey is
  wanted: `_annotate_smiles` gains an optional RDKit step. Skip in Phase 0.
- `pyproject.toml` — add `rdflib>=7.0,<8`. Optional extras group `kg-extra`:
  `pyshacl` (validation), `rdkit` (InChIKey), `oxrdflib` (persistent store).
- `README.md` "Output Format" — new "Knowledge graph" subsection with the
  file locations and two SPARQL examples. `docs/automation.md` gets the new
  flow task and DB columns.

### Untouched

CaptionMiner, ResultMiner, ExperimentalMiner, Merge, MatGD, prompts. The graph
is built from the JSON, so extraction quality and graph quality are decoupled
and the JSON stays the source of truth.

## Phases

1. **Phase 0 — offline builder** (`libs/kg/`, `ontology/alime.ttl`,
   `build_knowledge_graph.py`, tests). Deliverable: every existing
   `extracted_data.json` has a `knowledge_graph.ttl`, and a corpus query like
   the one below returns rows.
2. **Phase 1 — pipeline integration** (`download_and_extract.py`, store
   columns, flow task, README/docs).
3. **Phase 2 — identity and alignment**: PubChem CID + InChIKey, pinned EMMO
   mapping file, SHACL shapes (`ontology/alime-shapes.ttl`) run by the corpus
   merge to flag e.g. a salt without a concentration or a series without a cell.
4. **Phase 3 — optional**: Oxigraph persistent store when the corpus outgrows
   memory; networkx/Neo4j export for visual browsing; natural-language →
   SPARQL helper using the existing `build_text_llm`.

## Verification Plan

- `tests/test_kg_builder.py` — same style as `tests/test_vlm_digitizer.py`:
  a fixture dict in schema 4 (reuse `_raw()` through `normalize_vlm_result`),
  assert triple patterns (`(series, alime:testedCell, cell)`, one
  `alime:Chemical` node for two series that share `KOH`, unit IRIs, `asStated`
  preserved, `inheritedFromShared` emitted). Legacy and OCR fixtures assert
  the builder degrades rather than raises.
- `tests/test_kg_metrics.py` and `tests/test_property_names.py` — table-driven.
- `tests/test_kg_corpus.py` — two tiny papers with a shared material merge into
  one material node; a SPARQL query over the merged graph returns both DOIs.
- `tests/test_download_and_extract.py` — extend the existing pipeline tests
  to check `knowledge_graph.ttl` is written and that a builder exception does
  not change the `extracted` status.
- Manual: `python build_knowledge_graph.py --merge` over the current
  `openalex_LMB_image/`, then
  ```sparql
  SELECT ?doi ?salt ?retention WHERE {
    ?series alime:testedCell ?cell ; alime:retention ?retention .
    ?cell alime:batteryChemistry <https://ie2lab.github.io/A-LiME/ns/vocab/chemistry/lithium-metal> ;
          alime:hasElectrolyte/alime:hasSalt/alime:chemical ?chem .
    ?chem rdfs:label ?salt .
    ?paper alime:hasFigure/alime:hasSeries ?series ; dcterms:identifier ?doi .
    FILTER(?retention > 0.8)
  }
  ```
- Ontology sanity: load `ontology/alime.ttl` with rdflib and (Phase 2) run
  `pyshacl` on a merged corpus in CI.
