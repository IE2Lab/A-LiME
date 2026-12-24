# Knowledge graph

Every extraction writes `knowledge_graph.ttl` beside `extracted_data.json`. It
holds the same data as RDF, so the same material or chemical is **one node
across papers**. A question such as "every lithium-metal cell that used LiTFSI
in DME with capacity retention above 80 %" becomes one SPARQL query instead of
a script over hundreds of JSON files.

The graph is built offline from the JSON, with no model call and no network.
The JSON stays the source of truth, and the graph can always be rebuilt.

![A-LiME knowledge graph schema showing how papers, measurements, and observations connect to cells, materials, and electrolytes](img/alime-knowledge-graph.png)

## Build and merge

```bash
uv run python build_knowledge_graph.py                    # rebuild every paper's graph from its JSON
uv run python build_knowledge_graph.py path/to/extracted_data.json   # just these files
uv run python build_knowledge_graph.py --merge            # ... and merge them into data/alime_kg.ttl
uv run python build_knowledge_graph.py --ontology         # regenerate ontology/alime.ttl only
```

| Option | Effect |
|---|---|
| `--merge` | Combine every per-paper graph, plus the ontology, into the corpus file (`data/alime_kg.ttl`, or `--corpus` / `A_LIME_KG`). A paper with only mined SI (no main `extracted_data.json`) contributes its SI graph until the main paper is extracted |
| `--points` | Also write every digitized point as an `alime:DataPoint` node |
| `--jsonld` | Also write a JSON-LD copy of each graph |

Each merge also writes the [unified observation view](unified_observations.md)
and applies any [review decisions](data_quality.md#review-decisions). The
scheduled flow merges automatically after every run that extracted something.

## Snapshots

Freeze the corpus before an analysis, so later extractions do not change your
results:

```bash
uv run python build_knowledge_graph.py --merge --snapshot     # freeze under data/kg_snapshots/<id>/
uv run python build_knowledge_graph.py --list-snapshots
uv run python build_knowledge_graph.py --diff-snapshots OLD NEW   # papers added, removed, re-extracted
uv run python build_knowledge_graph.py --query comparable_cycling \
    --corpus data/kg_snapshots/<id>/alime_kg.ttl.gz
```

A snapshot records its papers, their dates and the code version.

## Query

`--query` runs a SPARQL `SELECT` against the corpus: a canned query by name, a
`.rq` file, or inline text. The prefixes `alime:`, `prop:`, `dcterms:`,
`rdfs:` and `skos:` are declared for you. `--list-queries` prints the canned
queries in full.

| Canned query | Returns |
|---|---|
| `papers` | Papers with their series counts |
| `electrolytes` | Distinct electrolyte descriptions, with names and DOIs |
| `salts`, `solvents`, `additives`, `fillers` | Chemicals by number of papers and cells |
| `materials` | Electrode and component materials by role |
| `retention` | Series with a capacity retention, highest first |
| `comparable_cycling` | Cycling series with cell design and temperature (and its source), for cross-paper comparison |
| `observations`, `observation_coverage`, `observation_candidates` | The [observation view](unified_observations.md) |
| `snapshots` | Corpus snapshots |

```bash
uv run python build_knowledge_graph.py --query salts
uv run python build_knowledge_graph.py --query queries/viscosity_with_electrolyte.rq
```

[`queries/`](https://github.com/IE2Lab/A-LiME/tree/main/queries) holds longer
example queries. `viscosity_with_electrolyte.rq` lists every viscosity with
its electrolyte composition and temperature; swap `prop:viscosity` for any
other property.

Because figure panels, table values and text values all use the same property
concepts, one query spans every source:

```sparql
# Every ionic conductivity a paper reports as its own work, from any source
SELECT ?cell ?v ?unit WHERE {
  ?cell alime:hasMeasurement ?m .
  ?m alime:measuresProperty prop:ionic_conductivity ;
     alime:canonicalValue ?v ; alime:canonicalUnit ?unit .
  FILTER NOT EXISTS { ?m alime:isThisWork false }
}
```

### Ask in plain language

```bash
uv run python build_knowledge_graph.py --ask "which lithium-metal cells used LiTFSI, and what retention did they reach?"
uv run python build_knowledge_graph.py --ask "..." --llm-backend ollama --llm-model llama3.1
```

Simple electrolyte lists ("list all the unique lithium, sodium and zinc
electrolytes") run offline against the saved graph. They match the linked
cell's chemistry, the salt's name or SMILES, or the electrolyte's reported
label, and recognise lithium, sodium and zinc.

Other questions go to the configured text model, which gets a summary of the
ontology and writes a SPARQL query. If the query fails, returns nothing, or
returns only identifiers, the model can retry. The executed SPARQL is printed
above the rows, so check it. For Ollama, each generation has a 120-second
timeout and a 2,048-token cap. The backend comes from `.env`; the
`--llm-backend`, `--llm-model` and `--llm-base-url` flags override it.

## Draw one paper

A paper's graph is thousands of triples, mostly bookkeeping. `--paper-view`
folds it into a readable figure: paper → figure, table or text → series → cell
→ electrolyte → chemical, with quantities as text on their parent and
observations counted per series. Cells with the same composition up to letter
case get a dashed "same composition?" edge, since that is usually an
extraction duplicate.

```bash
uv run python build_knowledge_graph.py --paper-view 10.1002/advs.78925 --out view.html
uv run python build_knowledge_graph.py --paper-view 10.1002/advs.78925 --max-cells 2 --out fig.dot
```

The paper can be a DOI, a paper folder or a `knowledge_graph.ttl`. `--out`
picks the format: `.html` lays the graph out in the browser with Graphviz
(nothing to install) and offers an SVG download; `.dot` and `.json` are for
your own tools. `--cells` keeps only the named cell hashes, and `--max-cells N`
keeps the N cells with the most observations.

## Draw a chord diagram

```bash
uv run python build_knowledge_graph.py --chord 10.1002/advs.78925 --out paper.svg
uv run python build_knowledge_graph.py --chord --out corpus.pdf
uv run python build_knowledge_graph.py --chord --corpus data/alime_kg.ttl --out counts.csv
```

Give `--chord` a DOI, paper folder or Turtle file for a single paper. Omit
the argument for the corpus. Choose SVG, PDF, PNG or a CSV of ribbon counts
by filename extension. For large Turtle files, the optional `pyoxigraph`
parser (included in the kg extra) reads the graph in two passes to reduce
memory use. Without it, RDFLib loads the graph into memory.

Each ribbon counts distinct unordered pairs of resources connected by an
`alime:` predicate across two groups. Multiple predicates and inverse links
between the same resources count once. Each arc sums the incident ribbons.
Widths are relative to each diagram's total. Ribbon color matches the smaller
sector. Groups with no cross-group links are omitted.

| Sector | Resources |
|---|---|
| Papers | Papers, figures, panels and tables |
| Results | Data series, measurements and individual data points |
| Observations | Unified observations |
| Cells | Cells |
| Test setup | Cell designs and test protocols |
| Components | Cell components, electrolytes and their ingredients |
| Substances | Materials and chemicals |
| Quantities | Quantity nodes |
| Concepts | A-LiME vocabulary IRIs, including properties and axis quantities |

The diagram excludes literals, within-group links and resources outside
these groups. An observation-heavy graph can therefore have a wide ribbon
to Concepts even when only a few different properties were measured.

## Export and scale

```bash
uv run python build_knowledge_graph.py --export graphml --out kg.graphml        # Gephi, Cytoscape, yEd
uv run python build_knowledge_graph.py --export neo4j --out neo4j_import/       # nodes.csv + edges.csv
uv run python build_knowledge_graph.py --export observations --out data/observations.csv
```

GraphML and Neo4j exports turn the instance data into a property graph: one
node per resource with its literal properties as attributes, one typed edge per
relationship.

Queries load the Turtle corpus into memory, which is fine up to about a million
triples (thousands of papers). Beyond that, keep the corpus in an on-disk
Oxigraph store (needs `uv sync --extra kg`):

```bash
uv run python build_knowledge_graph.py --merge --store data/alime_kg.oxigraph
uv run python build_knowledge_graph.py --query salts --store data/alime_kg.oxigraph
```

`A_LIME_KG_STORE` sets the store for every command, including the scheduled
flow. `--query`, `--ask`, `--validate` and `--export` read from it when it
exists.

## What the graph holds

The ontology is [`ontology/alime.ttl`](https://github.com/IE2Lab/A-LiME/blob/main/ontology/alime.ttl),
generated from `libs/kg/ontology.py`.

**Papers, figures and series.** `alime:Paper` (`https://doi.org/<doi>`) has
figures, panels and data series. Figures and series are scoped by extraction
run, so a paper extracted twice keeps both sets under one paper node, each with
its own `alime:ExtractionRun`. A panel says what it plots
(`alime:measuresProperty`, `alime:againstQuantity`, as SKOS concepts from
`PROPERTY_FOMS` and `X_QUANTITIES`). A series points at the cell it was
measured on (`alime:testedCell`), its conditions (`alime:underProtocol`) and
the fields it inherited.

**Cells and chemicals.** `alime:Cell` is one node per distinct description
(chemistry, components and electrolyte); wording differences do not split a
cell. Components are typed by role (`alime:Cathode`, `alime:Binder`, …) and link
to a cross-paper `alime:Material` plus a form concept (`foam`, `foil`, …).
The electrolyte lists `alime:Solvent`, `alime:Salt`, `alime:Additive` and
`alime:Filler` entries, each with an `alime:Quantity` (value, QUDT unit where
known, and the unit text) and a cross-paper `alime:Chemical` keyed on its
InChIKey. Chemicals found through PubChem link to it by `skos:exactMatch`.

**Performance as facts.** Series carry `pointCount` and x/y extents. A
capacity-like quantity against cycle number or time also gets `initialValue`,
`finalValue`, `retention` (final / initial) and `cycleCount`; efficiencies get
`meanValue`.

**Measurements.** Table and text values become `alime:Measurement` nodes,
linked by `alime:measurementSubject` to a chemical, electrolyte, cell or
material, with `alime:subjectType` giving the JSON subject type.
`alime:hasMeasurement` is the inverse link used by older queries.

```text
res:.../table/3/row/3/measurement/0
    a alime:Measurement ;
    alime:measuresProperty prop:ionic_conductivity ;
    alime:value 0.00032 ; alime:unitLabel "S/cm" ;
    alime:canonicalValue 0.00032 ; alime:canonicalUnit "S/cm" ;
    alime:valueAsStated "3.2 × 10−4" ;
    alime:fromTable res:.../table/3 ;
    alime:citedReference "[104]" ; alime:isThisWork false .
```

**Provenance and review.** `prov:wasGeneratedBy` links results to an
`alime:ExtractionRun` with method, model and schema version. Every normalised
value keeps its raw text in `alime:asStated`, warnings are carried as
`alime:warning`, and each series and measurement has an `alime:reviewStatus`.

**Older outputs.** The legacy `text_extraction` cells become `alime:Cell` nodes
tagged `alime:extractionSource "text"`. OCR figures contribute series and
points only. Pre-schema-4 figure outputs are normalised on the way in.

### Alignment with EMMO

Alignment with the community battery ontology (EMMO domain-battery /
[BattINFO](https://github.com/BIG-MAP/BattINFO)) is declared as
`rdfs:subClassOf` links from a pinned mapping file,
`libs/kg/mappings/emmo_battery.json` (`alime:Cell` ⊂ `BatteryCell`,
`alime:Cathode` ⊂ `PositiveElectrode`, …). EMMO IRIs are UUID-based, so they
are resolved by label once:

```bash
uv run python build_knowledge_graph.py --fetch-emmo                  # download the modules into ontology/external/
uv run python build_knowledge_graph.py --emmo-ttl battery.ttl electrochemistry.ttl   # or use local copies
```

No EMMO module defines an electrolyte-salt class, so `alime:Salt` stays
unaligned.
