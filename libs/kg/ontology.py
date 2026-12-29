"""Namespaces, vocabulary and IRI minting for the A-LiME knowledge graph.

Everything that decides *what a thing is called* in the graph lives here, so
the builder (``libs.kg.builder``) only has to say what it found:

* ``ALIME`` / ``RES`` / ``VOCAB`` — our ontology, instance and concept
  namespaces. Change the base once (``A_LIME_KG_BASE`` env var or the
  constant) and every IRI follows.
* ``*_iri`` helpers — deterministic IRIs, so re-building a paper's graph
  yields byte-identical Turtle and the same material/chemical across papers
  is one node.
* ``unit_iri`` — the QUDT unit for a normalised unit string. Only units with
  a confidently known QUDT IRI are mapped; every quantity also keeps its
  string in ``alime:unitLabel`` so nothing is lost when the table is short.
* ``build_ontology_graph`` — the ``alime.ttl`` ontology itself (classes,
  properties and the SKOS concept schemes generated from the controlled
  vocabularies in ``libs.figure``), so the vocabulary has a single source.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, PROV, RDF, RDFS, SKOS, XSD

from libs.figure.cell_design import CELL_CONFIGURATIONS, CELL_FORMATS
from libs.figure.component_names import BATTERY_CHEMISTRIES, _FORMS
from libs.figure.property_names import PROPERTY_FOMS, X_QUANTITIES

# ── Namespaces ─────────────────────────────────────────────────────────────

DEFAULT_BASE = "https://ie2lab.github.io/A-LiME/"
BASE = os.getenv("A_LIME_KG_BASE", DEFAULT_BASE).rstrip("/") + "/"

ALIME = Namespace(BASE + "ns/alime#")
RES = Namespace(BASE + "resource/")
VOCAB = Namespace(BASE + "ns/vocab/")
CHEM = Namespace(VOCAB + "chemistry/")
FORM = Namespace(VOCAB + "form/")
PROP = Namespace(VOCAB + "property/")
XQ = Namespace(VOCAB + "quantity/")
CELLFORMAT = Namespace(VOCAB + "cellformat/")
CELLCONFIG = Namespace(VOCAB + "cellconfiguration/")

QUDT = Namespace("http://qudt.org/schema/qudt/")
UNIT = Namespace("http://qudt.org/vocab/unit/")
EMMO_BATTERY = Namespace("https://w3id.org/emmo/domain/battery#")
EMMO_ECHEM = Namespace("https://w3id.org/emmo/domain/electrochemistry#")
PUBCHEM = Namespace("https://identifiers.org/pubchem.compound:")
DOI = Namespace("https://doi.org/")

PREFIXES = {
    "alime": ALIME, "res": RES, "chem": CHEM, "form": FORM, "prop": PROP, "xq": XQ,
    "cellformat": CELLFORMAT, "cellconfig": CELLCONFIG,
    "qudt": QUDT, "unit": UNIT, "battery": EMMO_BATTERY, "echem": EMMO_ECHEM,
    "prov": PROV, "dcterms": DCTERMS, "rdf": RDF, "rdfs": RDFS, "skos": SKOS, "owl": OWL, "xsd": XSD,
}


def bind_prefixes(graph: Graph) -> Graph:
    for prefix, ns in PREFIXES.items():
        graph.bind(prefix, ns, replace=True)
    return graph


# ── Units ──────────────────────────────────────────────────────────────────
# Normalised unit string (as produced by libs.figure.component_names) -> QUDT
# unit. Kept deliberately short: an entry here is a claim that the IRI exists
# in QUDT with that meaning. Anything missing is still recorded via
# ``alime:unitLabel``.

UNIT_IRIS = {
    "°C": UNIT["DEG_C"], "K": UNIT["K"],
    "V": UNIT["V"], "mV": UNIT["MilliV"],
    "A": UNIT["A"], "mA": UNIT["MilliA"],
    "A/cm2": UNIT["A-PER-CentiM2"], "mA/cm2": UNIT["MilliA-PER-CentiM2"],
    "M": UNIT["MOL-PER-L"], "mM": UNIT["MilliMOL-PER-L"], "m": UNIT["MOL-PER-KiloGM"],
    "%": UNIT["PERCENT"], "wt%": UNIT["PERCENT"], "vol%": UNIT["PERCENT"], "mol%": UNIT["PERCENT"],
    "g/L": UNIT["GM-PER-L"], "mg/mL": UNIT["MilliGM-PER-MilliL"],
    "mL": UNIT["MilliL"], "µL": UNIT["MicroL"], "g": UNIT["GM"], "mg": UNIT["MilliGM"],
    "mol/mol": UNIT["MOL-PER-MOL"],
}
# Unit label of the mole fractions libs.unit adds beside each reported amount.
MOL_FRACTION_UNIT = "mol/mol"


def unit_iri(unit) -> URIRef | None:
    if not isinstance(unit, str):
        return None
    return UNIT_IRIS.get(unit.strip())


# ── IRI minting ────────────────────────────────────────────────────────────

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def _q(text) -> str:
    """Percent-encode one path segment, keeping case (Co is not CO)."""
    return quote(str(text).strip(), safe="")


def doi_safe(identifier: str) -> str:
    """The on-disk spelling of a DOI (``10.1002/x`` -> ``10.1002_x``)."""
    return str(identifier).strip().replace("/", "_")


def paper_iri(identifier: str) -> URIRef:
    """A DOI resolves to ``https://doi.org/<doi>``; anything else is local."""
    identifier = str(identifier).strip()
    if _DOI_RE.match(identifier):
        return URIRef(str(DOI) + identifier)
    return RES[f"paper/{_q(identifier)}"]


def paper_base(identifier: str) -> Namespace:
    """Namespace under which every paper-scoped node (figures, cells) lives."""
    return Namespace(RES[f"paper/{_q(doi_safe(identifier))}/"])


def figure_iri(base: Namespace, figure_number) -> URIRef:
    return base[f"figure/{_q(figure_number)}"]


def panel_iri(base: Namespace, figure_number, panel_label) -> URIRef:
    return base[f"figure/{_q(figure_number)}/panel/{_q(panel_label)}"]


def series_iri(base: Namespace, figure_number, index: int) -> URIRef:
    return base[f"figure/{_q(figure_number)}/series/{index}"]


def table_iri(base: Namespace, table_number) -> URIRef:
    return base[f"table/{_q(table_number)}"]


def measurement_iri(base: Namespace, table_number, row_index, index) -> URIRef:
    """A measurement's IRI, scoped by where it was read from.

    ``table_number`` is the table it came from, or ``None`` for a value mined
    out of running prose. Two extraction runs of the same paper keep their
    own measurements, exactly as they keep their own figures and series.
    """
    where = f"table/{_q(table_number)}" if table_number is not None else "statement"
    return base[f"{where}/row/{int(row_index)}/measurement/{int(index)}"]


def row_iri(base: Namespace, table_number, row_index) -> URIRef:
    """The row of a table (or the statement) that a set of measurements shares."""
    where = f"table/{_q(table_number)}" if table_number is not None else "statement"
    return base[f"{where}/row/{int(row_index)}"]


def snapshot_iri(snapshot_id: str) -> URIRef:
    return RES[f"snapshot/{_q(snapshot_id)}"]


def extraction_iri(base: Namespace, method, model) -> URIRef:
    digest = hashlib.sha1(f"{method}|{model}".encode("utf-8")).hexdigest()[:8]
    return base[f"extraction/{digest}"]


def material_iri(name: str, composition: str | None = None) -> URIRef:
    """One node per canonical material name, shared by every paper."""
    from libs.figure.electrodes import composition_key
    key = composition_key(composition)
    if key:
        token = "".join(f"{element}{count:g}" for element, count in key) if isinstance(key, tuple) else key
        return RES[f"material/composition/{_q(token)}"]
    return RES[f"material/{_q(name)}"]


def chemical_iri(name: str, smiles: str | None = None) -> URIRef:
    """One node per chemical, shared by every paper.

    Keyed on the InChIKey when RDKit can compute one, else on the SMILES
    itself, else on the name. A chemical with no SMILES therefore only
    merges with other papers that also failed to resolve the same spelling.
    """
    if isinstance(smiles, str) and smiles.strip():
        key = inchikey(smiles)
        if key:
            return RES[f"chemical/{key}"]
        token = base64.urlsafe_b64encode(smiles.strip().encode("utf-8")).decode("ascii").rstrip("=")
        return RES[f"chemical/smiles/{token}"]
    return RES[f"chemical/name/{_q(name)}"]


def inchikey(smiles: str) -> str | None:
    """InChIKey for a SMILES via RDKit, or ``None`` when RDKit is absent."""
    try:
        from rdkit import Chem, RDLogger  # optional dependency
        RDLogger.DisableLog("rdApp.*")
    except Exception:
        return None
    try:
        mol = Chem.MolFromSmiles(smiles)
        return Chem.MolToInchiKey(mol) if mol is not None else None
    except Exception:
        return None


def cell_hash(cell: dict) -> str:
    """Stable digest of a cell description: chemistry + components + electrolyte.

    ``as_stated`` wording is excluded so two series that describe the same
    cell in different words share one cell node. Empty categories and
    unfilled roles are excluded too: they carry no identity, and leaving
    them in would make a description produced when the schema had three
    electrolyte categories hash differently from the same description
    produced after a fourth was added.
    """
    components = cell.get("cell_components") or {}
    component_keys = {}
    from libs.figure.electrodes import FIELDS, composition_key
    def component_identity(comp):
        composition = composition_key(comp.get("composition"))
        base = (composition or comp.get("name"), comp.get("form"))
        # Recipe/coating changes identify different electrodes. Citations and
        # spelling never do. Keep legacy identity when no metadata is known.
        metadata = {}
        for key in FIELDS:
            value = comp.get(key)
            if key == "composition" or value is None:
                continue
            if isinstance(value, dict):
                value = {k: value.get(k) for k in ("value", "unit")}
            metadata[key] = value
        return (*base, metadata) if metadata else base
    for role, value in sorted(components.items()):
        if isinstance(value, list):
            entries = [component_identity(c) for c in value if isinstance(c, dict)]
            if entries:
                component_keys[role] = entries
        elif isinstance(value, dict) and value.get("name"):
            component_keys[role] = component_identity(value)
    electrolyte_keys = {}
    from libs.unit.repair_state import effective_unit
    for cat, items in sorted((cell.get("electrolyte") or {}).items()):
        entries = [(i.get("name"), i.get("amount", i.get("concentration")), effective_unit(i))
                   for i in (items or []) if isinstance(i, dict)]
        if entries:
            electrolyte_keys[cat] = entries
    canonical = {
        "chemistry": sorted(cell.get("battery_chemistry") or []),
        "components": component_keys,
        "electrolyte": electrolyte_keys,
    }
    if cell.get("sample_ref"):
        # A named categorical sample may differ in unreported recipe details.
        # The builder scopes this reference to the source figure.
        canonical["sample_ref"] = cell["sample_ref"]
    payload = json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]


def cell_iri(base: Namespace, digest: str) -> URIRef:
    return base[f"cell/{digest}"]


def concept_iri(namespace: Namespace, value: str) -> URIRef:
    return namespace[_q(value)]


# ── Ontology ───────────────────────────────────────────────────────────────

COMPONENT_CLASSES = {
    "cathode": "Cathode", "anode": "Anode", "binder": "Binder", "separator": "Separator",
    "current_collector": "CurrentCollector",
    "counter_or_reference_electrode": "CounterOrReferenceElectrode",
    "other": "OtherComponent", "interlayer": "Interlayer",
}
ELECTROLYTE_CLASSES = {"solvents": "Solvent", "salts": "Salt", "additives": "Additive",
                       "fillers": "Filler"}
ELECTROLYTE_PROPERTIES = {"solvents": "hasSolvent", "salts": "hasSalt", "additives": "hasAdditive",
                          "fillers": "hasFiller"}

_CLASSES = [
    ("Paper", None, "A scientific article the pipeline extracted data from."),
    ("Figure", None, "A figure of a paper that was identified as a cycling/performance plot."),
    ("Panel", None, "One panel (sub-plot) of a figure with its own axes."),
    ("DataSeries", None, "One curve of a panel: what was measured, on which cell, under which protocol."),
    ("DataPoint", None, "One (x, y) point of a series (only when built with points)."),
    ("Cell", None, "An electrochemical cell as described for one or more series."),
    ("CellComponent", None, "A role a material plays in a cell (cathode, binder, ...)."),
    ("Cathode", "CellComponent", None), ("Anode", "CellComponent", None), ("Binder", "CellComponent", None),
    ("Separator", "CellComponent", None), ("CurrentCollector", "CellComponent", None),
    ("CounterOrReferenceElectrode", "CellComponent", None), ("Interlayer", "CellComponent", None),
    ("OtherComponent", "CellComponent", None),
    ("Material", None, "A material identity shared across papers (Ni, NCM811, PVDF, Celgard)."),
    ("Electrolyte", None, "The electrolyte of a cell: solvents, salts and additives with amounts."),
    ("ElectrolyteComponent", None, "One solvent/salt/additive entry of an electrolyte with its amount."),
    ("Solvent", "ElectrolyteComponent", None), ("Salt", "ElectrolyteComponent", None),
    ("Additive", "ElectrolyteComponent", None),
    ("Filler", "ElectrolyteComponent",
     "The inorganic phase of a composite polymer electrolyte, with its content."),
    ("Chemical", None, "A chemical substance shared across papers, identified by InChIKey/SMILES."),
    ("Table", None, "A table of a paper that measurement records were read from."),
    ("Measurement", None,
     "One property value for a sample, from a table, sentence, or categorical figure."),
    ("Observation", None,
     "A source-preserving analysis value: a reported scalar, digitized point or derived curve summary. "
     "An observation is evidence, not an independent experiment."),
    ("TestProtocol", None, "Measurement conditions a series was recorded under."),
    ("CellDesign", None,
     "How the tested cell was built: format, configuration, anode thickness, cathode "
     "loading, N/P ratio and electrolyte amount. Hangs off a result, not the Cell, so "
     "two builds of the same electrolyte stay one Cell."),
    ("CorpusSnapshot", None,
     "One frozen build of the corpus graph: when it was made, from which code, with "
     "which papers."),
    ("Quantity", None, "A numerical value with a unit."),
    ("ExtractionRun", "prov:Activity", "The extraction method and model that produced a figure's data."),
]

_OBJECT_PROPERTIES = [
    ("hasObservation", "Paper", "Observation"), ("inPaper", "Observation", "Paper"),
    ("observationSubject", "Observation", None), ("sourceDocument", "Observation", "prov:Entity"),
    ("sourceResult", "Observation", None),
    ("possibleDuplicateOf", "Observation", "Observation"),
    ("possibleConflictWith", "Observation", "Observation"),
    ("hasFigure", "Paper", "Figure"), ("hasCell", "Paper", "Cell"),
    ("hasTable", "Paper", "Table"), ("hasMeasurement", None, "Measurement"),
    ("measurementSubject", "Measurement", None),
    ("pressure", "TestProtocol", "Quantity"),
    ("fromTable", None, "Table"),
    ("fromFigure", None, "Figure"), ("fromSeries", None, "DataSeries"),
    ("hasPanel", "Figure", "Panel"), ("hasSeries", "Figure", "DataSeries"),
    ("inPanel", "DataSeries", "Panel"), ("testedCell", "DataSeries", "Cell"),
    ("underProtocol", None, "TestProtocol"), ("reportedProtocol", "Cell", "TestProtocol"),
    ("describesFigure", "Cell", "Figure"), ("hasPoint", "DataSeries", "DataPoint"),
    ("measuresProperty", None, "skos:Concept"), ("againstQuantity", None, "skos:Concept"),
    ("batteryChemistry", "Cell", "skos:Concept"), ("hasComponent", "Cell", "CellComponent"),
    ("material", "CellComponent", "Material"), ("form", "CellComponent", "skos:Concept"),
    ("activeMaterialContent", "CellComponent", "Quantity"),
    ("conductiveAdditiveContent", "CellComponent", "Quantity"),
    ("binderContent", "CellComponent", "Quantity"),
    ("hasElectrolyte", "Cell", "Electrolyte"), ("hasSolvent", "Electrolyte", "Solvent"),
    ("hasSalt", "Electrolyte", "Salt"), ("hasAdditive", "Electrolyte", "Additive"),
    ("hasFiller", "Electrolyte", "Filler"),
    ("chemical", "ElectrolyteComponent", "Chemical"), ("amount", "ElectrolyteComponent", "Quantity"),
    ("molFraction", "ElectrolyteComponent", "Quantity"),
    ("cRate", "TestProtocol", "Quantity"), ("currentDensity", "TestProtocol", "Quantity"),
    ("voltageRange", "TestProtocol", "Quantity"), ("temperature", "TestProtocol", "Quantity"),
    ("hasCellDesign", None, "CellDesign"),
    ("cellFormat", "CellDesign", "skos:Concept"), ("cellConfiguration", "CellDesign", "skos:Concept"),
    ("anodeThickness", "CellDesign", "Quantity"), ("cathodeLoading", "CellDesign", "Quantity"),
    ("npRatio", "CellDesign", "Quantity"), ("electrolyteAmount", "CellDesign", "Quantity"),
    ("unit", None, "qudt:Unit"),
]

_DATATYPE_PROPERTIES = [
    ("observationKind", "Observation", XSD.string),
    ("observationSchemaVersion", "Observation", XSD.integer),
    ("sourceLocator", "Observation", XSD.string), ("derivation", "Observation", XSD.string),
    ("extractedDataFile", None, XSD.string),
    ("comparisonKey", "Observation", XSD.string),
    ("observationReviewOverride", "Observation", XSD.boolean),
    ("casNumber", "Chemical", XSD.string), ("subjectType", None, XSD.string),
    ("measurementMethod", None, XSD.string),
    ("statistic", None, XSD.string),
    ("unitSource", None, XSD.string),
    ("effectiveUnitLabel", None, XSD.string),
    ("unitRepairEvidence", None, XSD.string),
    ("unitRepairStatus", None, XSD.string),
    ("valueOrigin", None, XSD.string),
    ("originEvidence", None, XSD.string),
    ("composition", "CellComponent", XSD.string),
    ("product", "CellComponent", XSD.string), ("materialCategory", "CellComponent", XSD.string),
    ("crystalSystem", "CellComponent", XSD.string), ("spaceGroup", "CellComponent", XSD.string),
    ("phase", "CellComponent", XSD.string), ("coating", "CellComponent", XSD.string),
    ("morphology", "CellComponent", XSD.string), ("conductiveAdditive", "CellComponent", XSD.string),
    ("binder", "CellComponent", XSD.string), ("electrodeEvidence", "CellComponent", XSD.string),
    ("compositionSource", "CellComponent", XSD.string), ("electrodeConflict", "CellComponent", XSD.string),
    ("crystalSystemSource", "CellComponent", XSD.string), ("spaceGroupSource", "CellComponent", XSD.string),
    ("electrodeLookup", "CellComponent", XSD.string),
    ("provider", "Paper", XSD.string), ("sourceFile", None, XSD.string), ("builtAt", "Paper", XSD.dateTime),
    ("publicationYear", "Paper", XSD.integer), ("extractedAt", "Paper", XSD.dateTime),
    ("reviewStatus", None, XSD.string), ("reviewNote", None, XSD.string),
    ("valueSource", None, XSD.string),
    ("cellFormatAsStated", "CellDesign", XSD.string), ("cellFormatSource", "CellDesign", XSD.string),
    ("cellConfigurationSource", "CellDesign", XSD.string),
    ("snapshotId", "CorpusSnapshot", XSD.string), ("paperCount", "CorpusSnapshot", XSD.integer),
    ("codeVersion", "CorpusSnapshot", XSD.string),
    ("figureNumber", "Figure", XSD.string), ("imageFile", "Figure", XSD.string),
    ("caption", None, XSD.string), ("targetPanel", "Figure", XSD.string), ("warning", None, XSD.string),
    ("panelLabel", "Panel", XSD.string), ("description", "Panel", XSD.string),
    ("xLabel", "Panel", XSD.string), ("xUnit", None, XSD.string),
    ("yLabel", "Panel", XSD.string), ("yUnit", "Panel", XSD.string),
    ("propertyAsStated", None, XSD.string),
    ("seriesIndex", "DataSeries", XSD.integer), ("dataFile", "DataSeries", XSD.string),
    ("inheritedFromShared", "DataSeries", XSD.string),
    ("pointCount", "DataSeries", XSD.integer), ("xMin", "DataSeries", XSD.decimal), ("xMax", "DataSeries", XSD.decimal),
    ("yMin", "DataSeries", XSD.decimal), ("yMax", "DataSeries", XSD.decimal),
    ("initialValue", "DataSeries", XSD.decimal), ("finalValue", "DataSeries", XSD.decimal),
    ("retention", "DataSeries", XSD.decimal), ("cycleCount", "DataSeries", XSD.decimal),
    ("meanValue", "DataSeries", XSD.decimal),
    ("pointIndex", "DataPoint", XSD.integer), ("x", None, XSD.decimal), ("y", "DataPoint", XSD.decimal),
    ("xCategory", None, XSD.string), ("xIndex", None, XSD.decimal),
    ("cycleNumber", None, XSD.decimal),
    ("tableNumber", "Table", XSD.string), ("rowIndex", None, XSD.integer),
    ("rowLabel", None, XSD.string), ("qualifier", None, XSD.string),
    ("valueAsStated", None, XSD.string),
    ("canonicalValue", None, XSD.decimal),
    ("canonicalUnit", None, XSD.string),
    ("canonicalDerivation", None, XSD.string),
    ("citedReference", None, XSD.string),
    ("isThisWork", None, XSD.boolean),
    ("statement", None, XSD.string),
    ("chemistryAsStated", "Cell", XSD.string), ("extractionSource", None, XSD.string),
    ("cellHash", "Cell", XSD.string), ("role", "CellComponent", XSD.string), ("asStated", None, XSD.string),
    ("smiles", "Chemical", XSD.string), ("inchiKey", "Chemical", XSD.string),
    ("molarCompositionStatus", "Electrolyte", XSD.string),
    ("electrolyteDensity", "Electrolyte", XSD.decimal),
    ("electrolyteDensitySource", "Electrolyte", XSD.string),
    ("value", None, XSD.decimal), ("minValue", "Quantity", XSD.decimal), ("maxValue", "Quantity", XSD.decimal),
    ("unitLabel", None, XSD.string),
    ("method", "ExtractionRun", XSD.string), ("model", "ExtractionRun", XSD.string),
    ("schemaVersion", "ExtractionRun", XSD.integer),
]

CONCEPT_SCHEMES = {
    "chemistry": (CHEM, "Battery chemistry", BATTERY_CHEMISTRIES),
    "form": (FORM, "Component form / morphology", _FORMS),
    "property": (PROP, "Measured property / figure of merit", PROPERTY_FOMS),
    "quantity": (XQ, "Plotted-against quantity", X_QUANTITIES),
    "cellformat": (CELLFORMAT, "Cell format / housing", CELL_FORMATS),
    "cellconfiguration": (CELLCONFIG, "Cell configuration (which electrodes face each other)",
                          CELL_CONFIGURATIONS),
}

MAPPING_PATH = Path(__file__).resolve().parent / "mappings" / "emmo_battery.json"


def _ref(name: str) -> URIRef:
    if name.startswith("prov:"):
        return PROV[name.split(":", 1)[1]]
    if name.startswith("skos:"):
        return SKOS[name.split(":", 1)[1]]
    if name.startswith("qudt:"):
        return QUDT[name.split(":", 1)[1]]
    return ALIME[name]


def load_emmo_mapping(path: Path = MAPPING_PATH) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("mappings", [])
    except (OSError, json.JSONDecodeError):
        return []


def build_ontology_graph() -> Graph:
    """The A-LiME ontology as an rdflib graph (what ``ontology/alime.ttl`` holds)."""
    g = bind_prefixes(Graph())
    onto = URIRef(str(ALIME).rstrip("#"))
    g.add((onto, RDF.type, OWL.Ontology))
    g.add((onto, RDFS.label, Literal("A-LiME battery literature ontology", lang="en")))
    g.add((onto, RDFS.comment, Literal(
        "Classes and properties for data extracted from battery papers by A-LiME: "
        "papers, figures, data series, cells, components, electrolytes, chemicals, "
        "test protocols and derived performance metrics.", lang="en")))
    g.add((onto, DCTERMS.creator, Literal("IE2 Lab / A-LiME")))

    for name, parent, comment in _CLASSES:
        cls = ALIME[name]
        g.add((cls, RDF.type, OWL.Class))
        g.add((cls, RDFS.label, Literal(name)))
        if parent:
            g.add((cls, RDFS.subClassOf, _ref(parent)))
        if comment:
            g.add((cls, RDFS.comment, Literal(comment, lang="en")))

    for name, domain, range_ in _OBJECT_PROPERTIES:
        prop = ALIME[name]
        g.add((prop, RDF.type, OWL.ObjectProperty))
        g.add((prop, RDFS.label, Literal(name)))
        if domain:
            g.add((prop, RDFS.domain, _ref(domain)))
        if range_:
            g.add((prop, RDFS.range, _ref(range_)))

    for name, domain, range_ in _DATATYPE_PROPERTIES:
        prop = ALIME[name]
        g.add((prop, RDF.type, OWL.DatatypeProperty))
        g.add((prop, RDFS.label, Literal(name)))
        if domain:
            g.add((prop, RDFS.domain, _ref(domain)))
        g.add((prop, RDFS.range, range_))

    for key, (ns, label, values) in CONCEPT_SCHEMES.items():
        scheme = VOCAB[key]
        g.add((scheme, RDF.type, SKOS.ConceptScheme))
        g.add((scheme, SKOS.prefLabel, Literal(label, lang="en")))
        for value in values:
            concept = concept_iri(ns, value)
            g.add((concept, RDF.type, SKOS.Concept))
            g.add((concept, SKOS.inScheme, scheme))
            g.add((concept, SKOS.prefLabel, Literal(value.replace("_", " "), lang="en")))
            g.add((concept, SKOS.notation, Literal(value)))

    for entry in load_emmo_mapping():
        iri = entry.get("iri")
        if iri and entry.get("alime"):
            g.add((ALIME[entry["alime"]], RDFS.subClassOf, URIRef(iri)))
            g.add((ALIME[entry["alime"]], RDFS.seeAlso, Literal(f"EMMO: {entry.get('emmo_label')}")))
    return g


def resolve_emmo_mapping(ttl_paths, mapping_path: Path = MAPPING_PATH) -> dict:
    """Fill in the EMMO IRIs of ``mappings/emmo_battery.json`` from local Turtle files.

    EMMO class IRIs are UUID-based, so they are never typed by hand: the
    versioned domain-battery / domain-electrochemistry Turtle files are loaded
    and each mapping's ``emmo_label`` is looked up as a ``skos:prefLabel``.
    Returns ``{"resolved": [...], "unresolved": [...]}`` and rewrites the
    mapping file with the IRIs it found.
    """
    emmo = Graph()
    versions: dict[str, str] = {}
    for path in ttl_paths:
        module = Graph().parse(str(path), format="turtle")
        for onto in module.subjects(RDF.type, OWL.Ontology):
            for version in module.objects(onto, OWL.versionInfo):
                versions[Path(path).name] = str(version)
        emmo += module
    by_label = {}
    for subject, label in emmo.subject_objects(SKOS.prefLabel):
        by_label.setdefault(str(label), subject)
    for subject, label in emmo.subject_objects(RDFS.label):
        by_label.setdefault(str(label), subject)

    with open(mapping_path, encoding="utf-8") as f:
        doc = json.load(f)
    resolved, unresolved = [], []
    for entry in doc.get("mappings", []):
        found = by_label.get(entry.get("emmo_label"))
        if found is not None:
            entry["iri"] = str(found)
            resolved.append(entry["emmo_label"])
        else:
            unresolved.append(entry["emmo_label"])
    doc["sources"] = [Path(p).name for p in ttl_paths]
    doc["versions"] = versions
    doc["emmo_domain_battery_version"] = versions.get("battery.ttl")
    doc["emmo_domain_electrochemistry_version"] = versions.get("electrochemistry.ttl")
    with open(mapping_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return {"resolved": resolved, "unresolved": unresolved}
