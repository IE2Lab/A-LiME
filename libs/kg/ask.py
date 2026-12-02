"""Ask the knowledge graph a question in plain language.

The configured text LLM (``libs.llm.build_text_llm``, so the same backend as
the miners: OpenAI-compatible, Ollama or a command) is given a compact
description of the ontology to write a SPARQL SELECT. Simple electrolyte
inventories run directly. The model can retry failed or empty queries and
queries that return bare chemical identifiers. The executed SPARQL accompanies
the rows.
"""

from __future__ import annotations

import re
from functools import lru_cache

from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from libs.kg.corpus import CANNED_QUERIES, ELECTROLYTE_METALS, PREFIXES, electrolyte_inventory_query, query
from libs.kg.ontology import ALIME, RES, build_ontology_graph

_FENCE_RE = re.compile(r"```(?:sparql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _inventory_query(question: str) -> str | None:
    """Only handle a complete list request. Extra constraints go to the model."""
    words = " ".join(question.casefold().strip().rstrip("?.!").split())
    match = re.fullmatch(
        r"(?:(?:please )?(?:list(?: out)?|show(?: me)?|give me|what(?: are)?|which) )?"
        r"(?:(?:all|the|unique|distinct|extracted) )*(?P<before>.*?)\belectrolytes"
        r"(?: (?:were )?extracted)?(?: for (?P<after>.+?)(?: batteries| cells)?)?"
        r"(?: (?:in|from) the (?:graph|corpus))?", words,
    )
    if match is None:
        return None
    if match["before"].strip() and match["after"]:
        return None
    qualifiers = (match["after"] or match["before"]).strip()
    if not qualifiers:
        return CANNED_QUERIES["electrolytes"].strip()
    aliases = {alias: metal for metal, symbol in ELECTROLYTE_METALS.items()
               for alias in (metal, symbol.lower())}
    tokens = re.split(r"\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+|\s*/\s*", qualifiers)
    if any(token not in aliases for token in tokens):
        return None
    return electrolyte_inventory_query([aliases[token] for token in tokens]).strip()


def _local(iri) -> str:
    return str(iri).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


@lru_cache(maxsize=1)
def schema_summary() -> str:
    """Classes, properties and vocabularies, derived from the ontology graph."""
    g = build_ontology_graph()
    lines = ["PREFIXES:"]
    lines += [f"  {prefix}: <{ns}>" for prefix, ns in PREFIXES.items()]
    lines.append("CLASSES (alime:):")
    for cls in sorted(g.subjects(RDF.type, OWL.Class), key=str):
        parent = g.value(cls, RDFS.subClassOf)
        comment = g.value(cls, RDFS.comment)
        suffix = f" (subclass of {_local(parent)})" if parent else ""
        lines.append(f"  {_local(cls)}{suffix}: {comment or ''}".rstrip(": "))
    lines.append("OBJECT PROPERTIES (alime:), domain -> range:")
    for prop in sorted(g.subjects(RDF.type, OWL.ObjectProperty), key=str):
        dom, rng = g.value(prop, RDFS.domain), g.value(prop, RDFS.range)
        lines.append(f"  {_local(prop)}: {_local(dom) if dom else 'any'} -> {_local(rng) if rng else 'any'}")
    lines.append("DATATYPE PROPERTIES (alime:), domain (type):")
    for prop in sorted(g.subjects(RDF.type, OWL.DatatypeProperty), key=str):
        dom, rng = g.value(prop, RDFS.domain), g.value(prop, RDFS.range)
        lines.append(f"  {_local(prop)}: {_local(dom) if dom else 'any'} ({_local(rng)})")
    lines.append("CONTROLLED VOCABULARIES (SKOS concepts; use the prefixed IRI, e.g. chem:lithium-ion, prop:discharge_capacity, xq:cycle_number, form:foam):")
    for scheme in sorted(g.subjects(RDF.type, SKOS.ConceptScheme), key=str):
        prefix = {"chemistry": "chem", "form": "form", "property": "prop", "quantity": "xq",
                  "cellformat": "cellformat", "cellconfiguration": "cellconfig"}[_local(scheme)]
        values = sorted(str(n) for c in g.subjects(SKOS.inScheme, scheme) for n in g.objects(c, SKOS.notation))
        lines.append(f"  {prefix}: {', '.join(values)}")
    lines.append("EXAMPLE QUERY:")
    lines.append(CANNED_QUERIES["observations"].strip())
    lines.append("ELECTROLYTES: An alime:Electrolyte describes a formulation. Its IRI is local to a paper. "
                 "For component names follow ?e (alime:hasSalt|alime:hasSolvent|alime:hasAdditive|alime:hasFiller) "
                 "?component . ?component alime:chemical/rdfs:label ?chemicalName . "
                 "The component's alime:asStated gives the name used in that extraction. "
                 "Text-only electrolytes may have only alime:asStated, and named formulations may have rdfs:label. "
                 "Separate formulations by their reported components, amounts and units. "
                 "For electrode names follow alime:hasComponent/alime:material/rdfs:label. "
                 "For controlled vocabulary terms use skos:prefLabel or skos:notation.")
    lines.append("UNIFIED OBSERVATION VIEW: Prefer alime:Observation for questions spanning figures, tables, text, "
                 "manuscripts and supplementary information. Each observation has inPaper, sourceResult, "
                 "sourceDocument, observationSubject (when known), measuresProperty, value, optional unitLabel, "
                 "canonicalValue/canonicalUnit, underProtocol, sourceLocator (JSON), and derivation (JSON). "
                 "observationKind is reported, digitized_point, or derived_summary. Numeric curve points carry x, "
                 "againstQuantity and optional xUnit. Categorical points carry xCategory/xIndex. "
                 "Use canonicalValue/canonicalUnit for numeric comparisons; missing canonical units remain unknown. "
                 "Filter the observationKind and coordinate/interval appropriate to the question: curve points and "
                 "derived means/retentions are not independent experiments and must not be pooled blindly. "
                 "Derived retention is a percentage (100 * final_y / initial_y), not the legacy series ratio. "
                 "Never count observations as experiments. observationSubject identifies an extracted sample "
                 "description, not verified experimental identity. possibleDuplicateOf and possibleConflictWith "
                 "are candidates with equal extracted context, including unknown context, not confirmed matches. "
                 "No automatic deduplication occurs. sourceDocument dcterms:type identifies manuscript versus SI "
                 "roles, alime:sourceFile locates the source, and sourceLocator identifies figure/panel/row/point. "
                 "Return DOI, sourceDocument, sourceLocator, kind, units and reviewStatus with results. "
                 "Respect isThisWork and citedReference; absent ownership means unknown. "
                 "A temperature marked valueSource default is assumed; digitized_axis comes from the plotted x-axis. "
                 "If Observation nodes are absent, the saved JSON needs an offline --merge backfill; do not infer "
                 "that no measurements exist. Legacy series queries remain supported.")
    lines.append("NOTES: Papers are <https://doi.org/...>; dcterms:identifier holds the DOI string. "
                 "Every cell hangs off its paper via ?paper alime:hasCell ?cell (use this to reach the paper; "
                 "cells extracted from text have no series, so alime:testedCell alone would miss them). "
                 "Performance numbers live on DataSeries linked by ?series alime:testedCell ?cell. "
                 "Chemicals and materials are matched by rdfs:label. Quantities are nodes: "
                 "?q alime:value ?v ; alime:unitLabel ?u (or alime:minValue/alime:maxValue for a range). "
                 "An electrolyte component's alime:amount is as reported (M, v:v, wt%, ...); its "
                 "alime:molFraction is the same amount as a mole fraction (unitLabel mol/mol), comparable "
                 "across papers; the electrolyte's alime:molarCompositionStatus says whether it is complete (ok) "
                 "or covers only some components (partial). "
                 "Series metrics (retention, initialValue, finalValue, cycleCount, meanValue) are on the DataSeries. "
                 "A paper's publication date is dcterms:issued and alime:publicationYear (integer); "
                 "alime:extractedAt is when A-LiME ingested it. "
                 "Every DataSeries and Measurement has alime:reviewStatus: unreviewed, flagged (failed a "
                 "plausibility check), accepted or rejected; a paper can carry alime:reviewStatus too. Unless "
                 "the question asks for them, exclude results with status flagged or rejected and results of "
                 "papers with status rejected. "
                 "How the tested cell was built: ?result alime:hasCellDesign ?d . with ?d alime:cellFormat "
                 "(cellformat: concepts), alime:cellConfiguration (cellconfig: concepts), and the quantities "
                 "alime:anodeThickness (um), alime:cathodeLoading, alime:npRatio, alime:electrolyteAmount. "
                 "A quantity carrying alime:valueSource records provenance: paper_text (from the "
                 "experimental section), inferred, default (temperature assumed 25 C), supplementary, or digitized_axis. "
                 "When ranking results, return the cell design and temperature columns so that only "
                 "comparable cells are compared. "
                 "Do not use owl or shapes terms; the prefixes above are already declared.")
    return "\n".join(lines)


PROMPT = """You translate questions about a battery-literature knowledge graph into SPARQL.

{schema}

Question: {question}
{feedback}
Write one SPARQL SELECT query in a ```sparql fenced block. Keep every restriction in the question.
Rules: plain SPARQL 1.1, no comments. Match a chemical or material by binding its label in a
triple pattern and filtering on it, e.g. ?chem rdfs:label ?name . FILTER(CONTAINS(LCASE(?name), "litfsi")) ;
never put a property inside a function. Prefer OPTIONAL for fields a row may lack, LIMIT 50
unless the question asks for everything, and return human-readable columns (labels, DOIs)
rather than IRIs where possible. Never use the resource IRI as a fallback for a name."""


def extract_sparql(text: str) -> str:
    match = _FENCE_RE.search(text or "")
    body = match.group(1) if match else (text or "")
    body = body.strip()
    # Strip any prose before the query itself.
    start = re.search(r"\b(PREFIX|SELECT|ASK|CONSTRUCT|DESCRIBE)\b", body, re.IGNORECASE)
    return body[start.start():] if start else body


def _missing_names(question: str, rows: list[dict], graph: Graph) -> bool:
    """Detect chemical/formulation rows containing only identifiers and numeric data."""
    if re.search(r"\b(?:uris?|iris?|urls?|identifiers?)\b", question, re.IGNORECASE):
        return False
    for row in rows:
        strings = [v for v in row.values() if isinstance(v, str) and v]
        if any(not re.match(r"(?:https?://|10\.\d+/)", v) for v in strings):
            continue
        for value in strings:
            if not value.startswith(str(RES)):
                continue
            node = URIRef(value.split("; ", 1)[0])
            if ((node, ALIME.chemical, None) in graph or (node, ALIME.material, None) in graph
                    or any((node, RDF.type, cls) in graph
                           for cls in (ALIME.Electrolyte, ALIME.Chemical, ALIME.Material))):
                return True
    return False


def ask(question: str, graph: Graph, llm=None, retries: int = 2) -> dict:
    """Return the SPARQL, rows, number of model calls and any error."""
    inventory = _inventory_query(question)
    if inventory is not None:
        try:
            rows = query(graph, inventory)
        except Exception as e:
            return {"sparql": inventory, "rows": [], "attempts": 0, "error": str(e)}
        return {"sparql": inventory, "rows": rows, "attempts": 0, "error": None}
    if llm is None:
        from libs.llm import OllamaLLM, OpenRouterLLM, build_text_llm
        try:
            llm = build_text_llm()
        except Exception as e:
            return {"sparql": "", "rows": [], "attempts": 0,
                    "error": f"Could not set up the text LLM: {e}"}
        if isinstance(llm, (OllamaLLM, OpenRouterLLM)):
            # One SELECT is much shorter than the extraction jobs sharing this client.
            llm.minimize_thinking = True
            llm.max_tokens = min(llm.max_tokens, 2048) if llm.max_tokens and llm.max_tokens > 0 else 2048
            llm.timeout = min(llm.timeout, 120)
    feedback = ""
    sparql, rows, error = "", [], None
    attempts = 0
    for attempt in range(retries + 1):
        attempts = attempt + 1
        prompt = PROMPT.format(schema=schema_summary(), question=question, feedback=feedback)
        try:
            sparql = extract_sparql(llm.predict(prompt))
        except Exception as e:
            return {"sparql": "", "rows": [], "attempts": attempts, "error": f"SPARQL generation failed: {e}"}
        if not sparql:
            return {"sparql": "", "rows": [], "attempts": attempts, "error": "The model returned an empty answer."}
        try:
            rows = query(graph, sparql)
            error = None
        except Exception as e:  # a query that does not parse or bind
            rows = []
            error = f"{type(e).__name__}: {e}"
            feedback = (f"Your previous query failed:\n```sparql\n{sparql}\n```\nError: {error}\n"
                        "Fix it.")
            continue
        if rows:
            if attempt < retries and _missing_names(question, rows, graph):
                feedback = ("Your previous query returned resource IRIs in place of chemical or formulation "
                            f"names:\n```sparql\n{sparql}\n```\nUse the electrolyte or material name paths "
                            "above and preserve all requested filters.")
                continue
            break
        feedback = (f"Your previous query ran but returned no rows:\n```sparql\n{sparql}\n```\n"
                    "Loosen it (OPTIONAL, CONTAINS/LCASE on labels) or reconsider the properties used, "
                    "but keep every restriction the question itself asks for.")
    return {"sparql": sparql, "rows": rows, "attempts": attempts, "error": error}
