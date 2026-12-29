"""Turn one ``extracted_data.json`` into an RDF graph.

The JSON stays the source of truth; this module is a second serialisation
of it with stable, shareable identities (see ``libs.kg.ontology``). It
understands three figure layouts:

* ``schema_version`` >= 4 (the per-series VLM schema): panels, series, a
  cell and protocol per series.
* Older VLM output (figure-level ``metadata`` + ``axes``): mapped through
  ``normalize_vlm_result`` first, exactly as the digitizer would today.
* MatGD/OCR output (``x_axis``/``y_axis`` + ``points``): series and
  points only; no cell is described.

The legacy ``text_extraction`` block (the ``cell`` list from the text
miners) becomes additional ``alime:Cell`` nodes tagged
``alime:extractionSource "text"``, linked to their figure.

``table_extraction`` and ``text_measurements`` (the measurement records of
``libs.records``) become ``alime:Measurement`` nodes linked to their typed
subject: Chemical, Electrolyte, Cell or Material. Legacy rows retain their
cell interpretation. A measurement is a single reported value, not a curve, so
it is deliberately not modelled as a one-point ``alime:DataSeries``: the
series metrics would describe a fabricated axis, and a row with no x-axis
would lose its value entirely. Because the cell description goes through the
same normalisers as a figure's, ``cell_hash`` gives a table row and a
digitized curve describing the same electrolyte one node, and the two
sources merge.

Categorical figure samples also produce scalar ``alime:Measurement`` nodes,
linked back to their figure and series. Category labels and display indices
are separate from numeric coordinates; default condition provenance is kept.

Every result is first completed the way the pipeline completes it
(``libs.records.finalize``): cell-design fields the paper states once in its
experimental section, a configuration inferred from the electrodes, and 25 °C
for an unstated temperature, each marked ``alime:valueSource`` (or
``alime:cellFormatSource`` / ``alime:cellConfigurationSource``). So a JSON
extracted before those steps existed still yields a complete graph. Each
series and measurement also gets ``alime:reviewStatus``: "flagged" when a
plausibility check fired, else "unreviewed" (human decisions are applied over
these when the corpus is built, see ``libs.kg.corpus``).

Nothing here calls a model or the network. A failure to interpret one
block is recorded as a warning on the graph, never raised, so a strange
JSON still yields the parts that could be read.
"""

from __future__ import annotations

import copy
from urllib.parse import quote
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, PROV, RDF, RDFS, SKOS, XSD

from libs.figure.cell_design import (
    CELL_CONFIGURATIONS, CELL_FORMATS, normalize_cell_design,
)
from libs.figure.component_names import CONDITION_PARSERS, normalize_component
from libs.figure.property_names import normalize_property_fom, normalize_x_quantity
from libs.figure.property_units import canonical_measurement, normalize_property_unit
from libs.kg.metrics import numeric_points, series_metrics
from libs.kg.observations import (
    add_ambiguous_categories, add_curve_observations, add_measurement_observation, refresh_observations,
    write_observations,
)
from libs.kg.ontology import (
    ALIME, CELLCONFIG, CELLFORMAT, CHEM, COMPONENT_CLASSES, ELECTROLYTE_CLASSES,
    ELECTROLYTE_PROPERTIES, FORM, MOL_FRACTION_UNIT, PROP, PUBCHEM, XQ, bind_prefixes,
    cell_hash, cell_iri, chemical_iri, concept_iri, doi_safe, extraction_iri, figure_iri,
    inchikey, material_iri, measurement_iri, panel_iri, paper_base, paper_iri, row_iri,
    series_iri, table_iri, unit_iri,
)
from libs.records.paper_meta import normalize_date
from libs.records.validate import PLAUSIBLE_RANGES

KG_FILENAME = "knowledge_graph.ttl"
ELECTROLYTE_CATEGORIES = ("solvents", "salts", "additives", "fillers")
_QUANTITY_FIELD = {"solvents": "amount", "salts": "concentration", "additives": "amount",
                   "fillers": "amount"}
_PROTOCOL_PROPERTIES = {
    "C_rate": "cRate", "current_density": "currentDensity",
    "voltage_range": "voltageRange", "temperature": "temperature", "pressure": "pressure",
}
_TEXT_COMPONENT_FIELDS = {
    "name_cathode": "cathode", "name_anode": "anode", "name_separator": "separator",
    "name_current_collector": "current_collector", "name_interlayer": "interlayer",
}
_DESIGN_QUANTITIES = {
    "anode_thickness": "anodeThickness", "cathode_loading": "cathodeLoading",
    "n_p_ratio": "npRatio", "electrolyte_amount": "electrolyteAmount",
}
_DATE_TYPES = {4: XSD.gYear, 7: XSD.gYearMonth, 10: XSD.date}
# Capacity can grow while an electrode activates, but not to 1.5x its
# starting value over a whole cycling run.
MAX_RETENTION = 1.5
_CELL_KEYS = ("battery_chemistry", "cell_components", "electrolyte")
_FIGURE_KEY_RE = re.compile(r"^\s*(?:figure|fig\.?)\s*", re.IGNORECASE)


def _lit(value):
    if isinstance(value, bool):
        return Literal(value)
    if isinstance(value, int):
        return Literal(value)
    if isinstance(value, float):
        return Literal(value, datatype=XSD.decimal)
    return Literal(str(value))


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").strip())
        except ValueError:
            return None
    return None


class PaperGraphBuilder:
    """Stateful helper: one instance builds the graph for one paper."""

    def __init__(self, extracted: dict, paper_dir=None, include_points: bool = False):
        # Completed on a copy: building a graph never changes the caller's JSON.
        self.extracted = copy.deepcopy(extracted) if isinstance(extracted, dict) else {}
        self.paper_dir = Path(paper_dir) if paper_dir is not None else None
        scan = self.extracted.get("cell_design")
        self.paper_scan = scan if isinstance(scan, dict) else None
        from libs.records.finalize import finalize_extracted
        finalize_extracted(self.extracted, self.paper_scan)
        self.include_points = include_points
        self.g = bind_prefixes(Graph())
        identifier = self.extracted.get("doi") or (self.paper_dir.name if self.paper_dir else "unknown")
        self.identifier = str(identifier)
        self.paper = paper_iri(self.identifier)
        self.base = paper_base(self.identifier)
        # Figures, panels, series and extraction runs are scoped by *extraction*
        # (provider, plus the output directory when it is not the plain DOI),
        # so a paper extracted twice -- a local PDF and the OpenAlex copy, or a
        # rerun with another model -- keeps both sets under one paper node
        # instead of colliding. Cells stay paper-scoped: identical descriptions
        # from two runs are the same cell.
        provider = str(self.extracted.get("provider") or "unknown")
        slot = provider
        if self.paper_dir is not None and self.paper_dir.name != doi_safe(self.identifier):
            slot = f"{provider}/{self.paper_dir.name}"
        self.scope = Namespace(self.base[slot.strip("/") + "/"])
        self.warnings: list[str] = []
        self._cells: set[URIRef] = set()
        self._runs: set[URIRef] = set()
        self._figures: set[URIRef] = set()
        self._captions = self._load_captions()

    # ── Entry point ─────────────────────────────────────────────────────

    def build(self) -> Graph:
        g = self.g
        self.document = URIRef(self.scope["document"])
        context = self.extracted.get("source_document") or {}
        g.add((self.document, RDF.type, PROV.Entity))
        g.add((self.document, DCTERMS.isPartOf, self.paper))
        g.add((self.document, DCTERMS.type, Literal(context.get("role") or "manuscript")))
        source_file = context.get("path") or str((self.paper_dir or Path(".")) / "extracted_data.json")
        g.add((self.document, ALIME.sourceFile, Literal(source_file)))
        if self.paper_dir is not None:
            g.add((self.document, ALIME.extractedDataFile, Literal(str(self.paper_dir / "extracted_data.json"))))
        if context.get("sha256"):
            g.add((self.document, DCTERMS.identifier, Literal(context["sha256"])))
        g.add((self.paper, RDF.type, ALIME.Paper))
        g.add((self.paper, DCTERMS.identifier, Literal(self.identifier)))
        title = self.extracted.get("title")
        if isinstance(title, str) and title.strip() and title.strip() != "N/A":
            g.add((self.paper, DCTERMS.title, Literal(title.strip())))
            g.add((self.paper, RDFS.label, Literal(title.strip())))
        else:
            g.add((self.paper, RDFS.label, Literal(self.identifier)))
        provider = self.extracted.get("provider")
        if provider:
            g.add((self.paper, ALIME.provider, Literal(str(provider))))
        g.add((self.paper, ALIME.sourceFile, Literal("extracted_data.json")))
        g.add((self.paper, ALIME.builtAt, Literal(
            datetime.now(timezone.utc).isoformat(timespec="seconds"), datatype=XSD.dateTime)))
        self._add_dates()

        digitization = self.extracted.get("graph_digitization")
        if isinstance(digitization, dict):
            for key, entry in digitization.items():
                try:
                    self._add_figure(key, entry)
                except Exception as e:  # keep the rest of the paper
                    self.warnings.append(f"{key}: could not be interpreted ({e})")
        try:
            self._add_text_extraction(self.extracted.get("text_extraction"))
        except Exception as e:
            self.warnings.append(f"text_extraction: could not be interpreted ({e})")

        for index, record_set in enumerate(self.extracted.get("table_extraction") or []):
            source = record_set.get("source") if isinstance(record_set, dict) else None
            label = (source or {}).get("label", "a table") if isinstance(source, dict) else "a table"
            try:
                self._add_record_set(record_set, f"/table_extraction/{index}")
            except Exception as e:
                self.warnings.append(f"{label}: could not be interpreted ({e})")
        try:
            self._add_record_set(self.extracted.get("text_measurements"), "/text_measurements")
        except Exception as e:
            self.warnings.append(f"text_measurements: could not be interpreted ({e})")

        for index, fact in enumerate((self.extracted.get("supplementary_context") or {}).get("facts", [])):
            evidence = fact.get("evidence") or {}
            source = URIRef(self.base[f"supplement/{quote(str(evidence.get('asset_id', 'unknown')), safe='')}/document"])
            node = URIRef(self.scope[f"context/{index}"])
            g.add((source, RDF.type, PROV.Entity))
            g.add((source, DCTERMS.isPartOf, self.paper))
            g.add((source, DCTERMS.identifier, Literal(evidence.get("sha256", ""))))
            g.add((node, RDF.type, PROV.Entity))
            g.add((node, PROV.wasDerivedFrom, source))
            g.add((node, DCTERMS.isPartOf, self.paper))
            g.add((node, DCTERMS.type, Literal(fact.get("kind", "context"))))
            g.add((node, ALIME.valueSource, Literal("supplementary")))
            g.add((node, DCTERMS.description, Literal(json.dumps(fact, ensure_ascii=False))))

        for result in (self.extracted.get('unit_repair') or {}).get('results', []):
            node = URIRef(self.scope[f"unit-repair/{result['id']}"])
            g.add((node, RDF.type, PROV.Entity))
            g.add((node, DCTERMS.isPartOf, self.document))
            g.add((node, ALIME.unitRepairStatus, Literal(result['status'])))
            g.add((node, ALIME.sourceLocator, Literal(json.dumps({'json_pointer': result['path']}))))
            g.add((node, ALIME.unitRepairEvidence, Literal(json.dumps(result, sort_keys=True, ensure_ascii=False))))

        # Separate document scopes prevent Figure 1 / Table 1 / text row 0
        # in different SI files from colliding, while the paper IRI stays DOI-based.
        for document in self.extracted.get("supplementary_extraction") or []:
            try:
                context = document["source_document"]
                if context.get("parent_doi") != self.identifier or document.get("doi") != self.identifier:
                    raise ValueError("SI parent DOI mismatch")
                child_data = {**document, "title": self.extracted.get("title"),
                              "provider": self.extracted.get("provider")}
                child_data.pop("supplementary_extraction", None)
                child = PaperGraphBuilder(child_data, context.get("extraction_directory"), self.include_points)
                token = quote(str(context["asset_id"]), safe="")
                child.scope = Namespace(self.scope[f"supplement/{token}/"])
                child_graph = child.build()
                source = URIRef(child.scope["document"])
                asset_source = URIRef(self.base[f"supplement/{token}/document"])
                child_graph.add((source, RDF.type, PROV.Entity))
                child_graph.add((source, PROV.specializationOf, asset_source))
                child_graph.add((asset_source, RDF.type, PROV.Entity))
                child_graph.add((asset_source, DCTERMS.isPartOf, self.paper))
                child_graph.add((asset_source, ALIME.sourceFile, Literal(context.get("path", ""))))
                child_graph.add((source, DCTERMS.isPartOf, self.paper))
                child_graph.add((source, ALIME.sourceFile, Literal(context.get("path", ""))))
                child_graph.add((source, DCTERMS.identifier, Literal(context.get("sha256", ""))))
                child_graph.add((source, DCTERMS.type, Literal(context.get("role", "supplementary"))))
                for run in child._runs:
                    child_graph.add((run, PROV.used, source))
                g += child_graph
            except Exception as exc:
                self.warnings.append(f"supplementary document: could not be interpreted ({exc})")

        for warning in self.warnings:
            g.add((self.paper, ALIME.warning, Literal(warning)))
        refresh_observations(g)
        return g

    def _add_dates(self) -> None:
        """When the paper was published, and when it was extracted."""
        published = normalize_date(self.extracted.get("publication_date"))
        if published:
            self.g.add((self.paper, DCTERMS.issued,
                        Literal(published, datatype=_DATE_TYPES[len(published)])))
            self.g.add((self.paper, ALIME.publicationYear, Literal(int(published[:4]))))
        extracted_at = self.extracted.get("extracted_at")
        if not extracted_at and self.paper_dir is not None:
            # Papers extracted before the timestamp was recorded: the JSON's
            # modification time is the closest thing on record.
            source = self.paper_dir / "extracted_data.json"
            if source.exists():
                extracted_at = datetime.fromtimestamp(
                    source.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        if isinstance(extracted_at, str) and extracted_at:
            self.g.add((self.paper, ALIME.extractedAt, Literal(extracted_at, datatype=XSD.dateTime)))

    # ── Figures ─────────────────────────────────────────────────────────

    def _figure_node(self, number) -> URIRef:
        fig = figure_iri(self.scope, number)
        if fig not in self._figures:
            self._figures.add(fig)
            self.g.add((self.paper, ALIME.hasFigure, fig))
            self.g.add((fig, RDF.type, ALIME.Figure))
            self.g.add((fig, ALIME.figureNumber, Literal(str(number))))
            self.g.add((fig, RDFS.label, Literal(f"Figure {number}")))
            caption = self._captions.get(str(number))
            if caption:
                self.g.add((fig, ALIME.caption, Literal(caption)))
        return fig

    def _add_figure(self, key: str, entry) -> None:
        if not isinstance(entry, dict):
            return
        number = _FIGURE_KEY_RE.sub("", str(key)).strip() or str(key)
        fig = self._figure_node(number)
        g = self.g
        if entry.get("source"):
            g.add((fig, ALIME.imageFile, Literal(str(entry["source"]))))
        for panel in entry.get("target_panels") or []:
            if isinstance(panel, str) and panel.strip():
                g.add((fig, ALIME.targetPanel, Literal(panel.strip())))
        for warning in entry.get("warnings") or []:
            g.add((fig, ALIME.warning, Literal(str(warning))))

        method = entry.get("method") or ("ocr" if "x_axis" in entry else "vlm")
        run = self._extraction_run(method, entry.get("model"), entry.get("schema_version"))
        g.add((fig, PROV.wasGeneratedBy, run))

        normalized = self._normalize_entry(entry, method)
        panels = normalized.get("panels") or {}
        for label, panel in panels.items():
            self._add_panel(fig, number, label, panel)
        data_file = self._data_file(number)
        locator = {"json_pointer": "/graph_digitization/" + str(key).replace("~", "~0").replace("/", "~1"),
                   "figure": entry.get("original_label") or str(key),
                   "page": entry.get("page"), "image": entry.get("source"),
                   "normalized_layout": normalized is not entry}
        for index, series in enumerate(normalized.get("series") or []):
            if isinstance(series, dict):
                self._add_series(fig, number, index, series, panels, run, data_file, locator)

    def _extraction_run(self, method, model, schema_version) -> URIRef:
        run = extraction_iri(self.scope, method, model)
        if run not in self._runs:
            self._runs.add(run)
            self.g.add((run, RDF.type, ALIME.ExtractionRun))
            self.g.add((run, RDF.type, PROV.Activity))
            self.g.add((run, ALIME.method, Literal(str(method))))
            if model:
                self.g.add((run, ALIME.model, Literal(str(model))))
            if isinstance(schema_version, int):
                self.g.add((run, ALIME.schemaVersion, Literal(schema_version)))
        return run

    def _normalize_entry(self, entry: dict, method: str) -> dict:
        version = entry.get("schema_version")
        if isinstance(version, int) and version >= 4:
            if version < 8 and any(
                isinstance(p, dict) and p.get("x_quantity") == "category"
                for p in (entry.get("panels") or {}).values()
            ):
                from libs.figure.vlm_digitizer import normalize_vlm_result
                return normalize_vlm_result(entry)
            return entry
        series = entry.get("series") or []
        is_ocr = method == "ocr" or "x_axis" in entry or any(
            isinstance(s, dict) and "points" in s and "data_points" not in s for s in series)
        if is_ocr:
            return self._ocr_layout(entry)
        # Older VLM layouts: the digitizer's own normaliser maps them.
        from libs.figure.vlm_digitizer import normalize_vlm_result
        return normalize_vlm_result(entry)

    @staticmethod
    def _ocr_layout(entry: dict) -> dict:
        x_axis = entry.get("x_axis") if isinstance(entry.get("x_axis"), dict) else {}
        y_axis = entry.get("y_axis") if isinstance(entry.get("y_axis"), dict) else {}
        panel = {"x_label": x_axis.get("label"), "x_unit": x_axis.get("unit"),
                 "y_label": y_axis.get("label"), "y_unit": y_axis.get("unit")}
        series_out = []
        for raw in entry.get("series") or []:
            if not isinstance(raw, dict):
                continue
            series_out.append({
                "label": raw.get("label") or "",
                "panel": "main",
                "data_points": raw.get("points") or raw.get("data_points") or [],
            })
        return {"panels": {"main": panel}, "series": series_out}

    def _data_file(self, number) -> str:
        candidate = f"digitized_Figure{number}/Figure{number}_vlm.json"
        if self.paper_dir is not None and (self.paper_dir / candidate).exists():
            return candidate
        return "extracted_data.json"

    def _load_captions(self) -> dict[str, str]:
        if self.paper_dir is None:
            return {}
        path = self.paper_dir / "captions.json"
        if not path.exists():
            return {}
        try:
            with open(path, encoding="utf-8") as f:
                entries = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}
        captions = {}
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            numbers = re.findall(r"[Ss]?\d+", str(entry.get("label", "")))
            if numbers and entry.get("caption"):
                captions.setdefault(numbers[0], str(entry["caption"]))
        return captions

    # ── Panels and series ───────────────────────────────────────────────

    @staticmethod
    def _panel_concepts(panel: dict) -> tuple[list[str], list[str], str | None]:
        """``(property_fom, property_fom_as_stated, x_quantity)``, inferred when absent."""
        fom = panel.get("property_fom")
        as_stated = panel.get("property_fom_as_stated") or []
        if not isinstance(fom, list):
            fom, as_stated = normalize_property_fom(None, panel.get("y_label"), panel.get("y_unit"))
        xq = panel.get("x_quantity")
        if not isinstance(xq, str):
            xq = normalize_x_quantity(None, panel.get("x_label"), panel.get("x_unit"))
        return list(fom), list(as_stated), xq

    def _add_panel(self, fig, number, label, panel) -> None:
        if not isinstance(panel, dict):
            return
        node = panel_iri(self.scope, number, label)
        g = self.g
        g.add((fig, ALIME.hasPanel, node))
        g.add((node, RDF.type, ALIME.Panel))
        g.add((node, ALIME.panelLabel, Literal(str(label))))
        g.add((node, RDFS.label, Literal(f"Figure {number} panel {label}")))
        for key, prop in (("description", ALIME.description), ("x_label", ALIME.xLabel),
                          ("x_unit", ALIME.xUnit), ("y_label", ALIME.yLabel), ("y_unit", ALIME.yUnit)):
            if panel.get(key):
                g.add((node, prop, Literal(str(panel[key]))))
        fom, as_stated, xq = self._panel_concepts(panel)
        for concept in fom:
            g.add((node, ALIME.measuresProperty, concept_iri(PROP, concept)))
        for stated in as_stated:
            g.add((node, ALIME.propertyAsStated, Literal(str(stated))))
        if xq:
            g.add((node, ALIME.againstQuantity, concept_iri(XQ, xq)))

    def _add_series(self, fig, number, index, series, panels, run, data_file, locator) -> None:
        if series.get("sample_ref"):
            # Model/sample references are local to this figure, never corpus IDs.
            series = {**series, "sample_ref": f"{fig}/sample/{quote(str(series['sample_ref']), safe='')}"}
        g = self.g
        node = series_iri(self.scope, number, index)
        g.add((fig, ALIME.hasSeries, node))
        g.add((node, RDF.type, ALIME.DataSeries))
        g.add((node, ALIME.seriesIndex, Literal(index)))
        g.add((node, RDFS.label, Literal(str(series.get("label") or f"series {index}"))))
        g.add((node, PROV.wasGeneratedBy, run))
        g.add((node, ALIME.dataFile, Literal(data_file)))

        panel_label = series.get("panel")
        panel = panels.get(panel_label) if panel_label is not None else None
        if panel_label is not None and isinstance(panel, dict):
            g.add((node, ALIME.inPanel, panel_iri(self.scope, number, panel_label)))
        if series.get("y_unit"):
            axis = "y2" if series.get("y_axis") == "right" else "y"
            panel = {**(panel or {}), f"{axis}_unit": series["y_unit"]}
        fom = series.get("property_fom")
        xq = series.get("x_quantity")
        if isinstance(panel, dict) and (not isinstance(fom, list) or not isinstance(xq, str)):
            panel_fom, _, panel_xq = self._panel_concepts(panel)
            fom = fom if isinstance(fom, list) else panel_fom
            xq = xq if isinstance(xq, str) else panel_xq
        fom = _narrow_property(series.get("label"), fom if isinstance(fom, list) else [])
        for concept in fom:
            g.add((node, ALIME.measuresProperty, concept_iri(PROP, concept)))
        if isinstance(xq, str):
            g.add((node, ALIME.againstQuantity, concept_iri(XQ, xq)))

        if any(series.get(key) for key in _CELL_KEYS):
            g.add((node, ALIME.testedCell, self._cell(series)))
        # Legacy layouts were only just upgraded: complete them like the rest.
        from libs.figure.vlm_digitizer import finalize_block
        finalize_block(series, fom, xq, self.paper_scan)
        protocol = URIRef(f"{node}/protocol")
        if self._protocol(protocol, series.get("conditions")):
            g.add((node, ALIME.underProtocol, protocol))
        design = URIRef(f"{node}/design")
        if self._design(design, series.get("cell_design")):
            g.add((node, ALIME.hasCellDesign, design))
        for field in series.get("inherited") or []:
            g.add((node, ALIME.inheritedFromShared, Literal(str(field))))

        categorical = xq == "category"
        points = numeric_points(series.get("data_points")) if not categorical else []
        category_points = [p for p in series.get("data_points") or []
                           if isinstance(p, dict) and _number(p.get("y")) is not None]
        metrics = series_metrics(points, xq, fom)
        if categorical:
            ys = [_number(p["y"]) for p in category_points]
            metrics = {"pointCount": len(ys)}
            if ys:
                metrics.update(yMin=min(ys), yMax=max(ys))
        for name, value in metrics.items():
            g.add((node, ALIME[name], _lit(value)))
        # A printed value carries its own unit; the panel axis may plot something else.
        axis_panel = {"y_unit": series.get("y_unit")} if series.get("annotation") else panel
        warnings = _series_warnings(fom, metrics, axis_panel, series.get("y_axis"))
        warnings += list(series.get("sample_warnings") or [])
        derivation = _canonical_derivation(series.get("solubility"))
        if derivation:
            g.add((node, ALIME.canonicalDerivation, Literal(derivation)))
            warnings += [str(w) for w in series["solubility"].get("warnings") or []]
        for warning in warnings:
            g.add((node, ALIME.warning, Literal(warning)))
        g.add((node, ALIME.reviewStatus, Literal("flagged" if warnings else "unreviewed")))
        if self.include_points:
            for i, (x, y) in enumerate(points):
                point = URIRef(f"{node}/point/{i}")
                g.add((node, ALIME.hasPoint, point))
                g.add((point, RDF.type, ALIME.DataPoint))
                g.add((point, ALIME.pointIndex, Literal(i)))
                g.add((point, ALIME.x, Literal(x, datatype=XSD.decimal)))
                g.add((point, ALIME.y, Literal(y, datatype=XSD.decimal)))
            if categorical:
                for i, raw in enumerate(category_points):
                    point = URIRef(f"{node}/point/{i}")
                    g.add((node, ALIME.hasPoint, point))
                    g.add((point, RDF.type, ALIME.DataPoint))
                    g.add((point, ALIME.pointIndex, Literal(i)))
                    g.add((point, ALIME.y, _lit(_number(raw["y"]))))
                    if raw.get("x_category") is not None:
                        g.add((point, ALIME.xCategory, Literal(str(raw["x_category"]))))
                    if _number(raw.get("cycle_number")) is not None:
                        g.add((point, ALIME.cycleNumber, _lit(_number(raw["cycle_number"]))))
                    if _number(raw.get("x_index")) is not None:
                        g.add((point, ALIME.xIndex, _lit(_number(raw["x_index"]))))
        if categorical:
            from libs.records.figures import categorical_series_record
            row = categorical_series_record(series, panel or {}, index)
            if row:
                self._add_row(row, None, number, run, "figure", series_node=node, figure_node=fig,
                              locator={**locator, "panel": panel_label, "series_index": index,
                                       "json_pointer": (locator['json_pointer'] if locator['normalized_layout']
                                                        else f"{locator['json_pointer']}/series/{index}")})
            else:
                axis = "y2" if series.get("y_axis") == "right" else "y"
                add_ambiguous_categories(
                    g, node, self.paper, self.document, series.get("data_points"),
                    normalize_property_unit((panel or {}).get(f"{axis}_unit")),
                    {**locator, "panel": panel_label, "series_index": index,
                     "json_pointer": (locator['json_pointer'] if locator['normalized_layout']
                                      else f"{locator['json_pointer']}/series/{index}")})
        else:
            axis = "y2" if series.get("y_axis") == "right" else "y"
            add_curve_observations(
                g, node, self.paper, self.document, series.get("data_points"), fom, xq,
                normalize_property_unit((panel or {}).get(f"{axis}_unit")),
                normalize_property_unit((panel or {}).get("x_unit")),
                {**locator, "panel": panel_label, "series_index": index,
                 "json_pointer": (locator['json_pointer'] if locator['normalized_layout']
                                  else f"{locator['json_pointer']}/series/{index}")})

    # ── Cells ───────────────────────────────────────────────────────────

    def _cell(self, block: dict, source: str = "figure") -> URIRef:
        digest = cell_hash(block)
        cell = cell_iri(self.base, digest)
        if cell in self._cells:
            # Already described by another source (a figure series and a table
            # row can be the same cell). Record that this source describes it
            # too, then leave the existing description alone.
            self.g.add((cell, ALIME.extractionSource, Literal(source)))
            for role, comp in (block.get("cell_components") or {}).items():
                if isinstance(comp, dict):
                    self._component(cell, role, comp)
            return cell
        self._cells.add(cell)
        g = self.g
        g.add((cell, RDF.type, ALIME.Cell))
        g.add((self.paper, ALIME.hasCell, cell))
        g.add((cell, ALIME.cellHash, Literal(digest)))
        g.add((cell, ALIME.extractionSource, Literal(source)))
        chemistry = block.get("battery_chemistry") or []
        for value in (chemistry if isinstance(chemistry, list) else [chemistry]):
            if isinstance(value, str) and value:
                g.add((cell, ALIME.batteryChemistry, concept_iri(CHEM, value)))
        for stated in block.get("battery_chemistry_as_stated") or []:
            g.add((cell, ALIME.chemistryAsStated, Literal(str(stated))))
        components = block.get("cell_components") or {}
        for role, value in (components.items() if isinstance(components, dict) else []):
            if role == "other":
                for i, comp in enumerate(value if isinstance(value, list) else []):
                    self._component(cell, role, comp, i)
            elif isinstance(value, dict):
                self._component(cell, role, value)
        self._electrolyte(cell, block.get("electrolyte"), block.get("molar_composition"))
        parts = [c for c in chemistry if isinstance(c, str)]
        for role in ("cathode", "anode"):
            comp = components.get(role) if isinstance(components, dict) else None
            if isinstance(comp, dict) and comp.get("name"):
                parts.append(f"{role}: {comp['name']}")
        g.add((cell, RDFS.label, Literal("; ".join(parts) if parts else f"cell {digest}")))
        return cell

    def _component(self, cell, role, comp, index=None) -> None:
        if not isinstance(comp, dict) or not comp.get("name"):
            return
        g = self.g
        node = URIRef(f"{cell}/component/{role}" + (f"/{index}" if index is not None else ""))
        g.add((cell, ALIME.hasComponent, node))
        g.add((node, RDF.type, ALIME[COMPONENT_CLASSES.get(role, "OtherComponent")]))
        g.add((node, ALIME.role, Literal(role)))
        material = material_iri(comp["name"], comp.get("composition"))
        g.add((node, ALIME.material, material))
        g.add((material, RDF.type, ALIME.Material))
        g.add((material, RDFS.label, Literal(str(comp["name"]))))
        if comp.get("form"):
            g.add((node, ALIME.form, concept_iri(FORM, str(comp["form"]))))
        if comp.get("as_stated"):
            g.add((node, ALIME.asStated, Literal(str(comp["as_stated"]))))
        for field, predicate in (("product", "product"), ("category", "materialCategory")):
            if comp.get(field):
                g.add((node, ALIME[predicate], Literal(str(comp[field]))))
        from libs.figure.electrodes import TEXT_FIELDS, CONTENT_FIELDS
        predicates = {"composition": "composition", "crystal_system": "crystalSystem",
                      "space_group": "spaceGroup", "phase": "phase", "coating": "coating",
                      "morphology": "morphology", "conductive_additive": "conductiveAdditive",
                      "binder": "binder", "active_material_content": "activeMaterialContent",
                      "conductive_additive_content": "conductiveAdditiveContent", "binder_content": "binderContent"}
        for field in TEXT_FIELDS:
            if comp.get(field) is not None:
                g.add((node, ALIME[predicates[field]], Literal(str(comp[field]))))
        for field in CONTENT_FIELDS:
            quantity = comp.get(field)
            if isinstance(quantity, dict) and quantity.get("value") is not None:
                qnode = URIRef(f"{node}/{field}")
                g.add((node, ALIME[predicates[field]], qnode))
                self._quantity(qnode, quantity["value"], quantity.get("unit"), quantity.get("source"))
        if comp.get("electrode_evidence"):
            g.add((node, ALIME.electrodeEvidence, Literal(json.dumps(comp["electrode_evidence"], sort_keys=True))))
        for field, predicate in (("composition_source", "compositionSource"),
                                 ("crystal_system_source", "crystalSystemSource"),
                                 ("space_group_source", "spaceGroupSource")):
            if comp.get(field):
                g.add((node, ALIME[predicate], Literal(str(comp[field]))))
        if comp.get("electrode_lookup"):
            g.add((node, ALIME.electrodeLookup, Literal(json.dumps(comp["electrode_lookup"], sort_keys=True))))
        if comp.get("electrode_conflicts"):
            g.add((node, ALIME.electrodeConflict, Literal(json.dumps(comp["electrode_conflicts"], sort_keys=True))))

    def _electrolyte(self, cell, electrolyte, composition=None, *, node=None) -> None:
        if not isinstance(electrolyte, dict):
            return
        if not any(electrolyte.get(cat) for cat in ELECTROLYTE_CATEGORIES):
            return
        g = self.g
        node = node if node is not None else URIRef(f"{cell}/electrolyte")
        if cell is not None:
            g.add((cell, ALIME.hasElectrolyte, node))
        g.add((node, RDF.type, ALIME.Electrolyte))
        # How far the mole fractions below can be trusted (libs.unit).
        if isinstance(composition, dict) and composition.get("status"):
            g.add((node, ALIME.molarCompositionStatus, Literal(str(composition["status"]))))
            density = _number(composition.get("electrolyte_density"))
            if density is not None:
                g.add((node, ALIME.electrolyteDensity, Literal(density, datatype=XSD.decimal)))
            if composition.get("electrolyte_density_source"):
                g.add((node, ALIME.electrolyteDensitySource,
                       Literal(str(composition["electrolyte_density_source"]))))
            for warning in composition.get("warnings") or []:
                g.add((node, ALIME.warning, Literal(str(warning))))
        for cat in ELECTROLYTE_CATEGORIES:
            items = electrolyte.get(cat) or []
            for i, item in enumerate(items if isinstance(items, list) else []):
                if not isinstance(item, dict) or not item.get("name"):
                    continue
                comp = URIRef(f"{node}/{cat[:-1]}/{i}")
                g.add((node, ALIME[ELECTROLYTE_PROPERTIES[cat]], comp))
                g.add((comp, RDF.type, ALIME[ELECTROLYTE_CLASSES[cat]]))
                g.add((comp, ALIME.asStated, Literal(str(item["name"]))))
                g.add((comp, ALIME.chemical, self._chemical(item)))
                field = _QUANTITY_FIELD[cat]
                value = item.get(field)
                if value is None:
                    value = item.get("concentration" if field == "amount" else "amount")
                if value is not None:
                    amount = URIRef(f"{comp}/amount")
                    self._quantity(amount, value, item.get("unit"))
                    self._unit_repair(amount, item)
                    g.add((comp, ALIME.amount, amount))
                # The same amount in the one unit every electrolyte shares.
                if _number(item.get("mol_fraction")) is not None:
                    fraction = URIRef(f"{comp}/molFraction")
                    self._quantity(fraction, item["mol_fraction"], MOL_FRACTION_UNIT)
                    g.add((comp, ALIME.molFraction, fraction))

    def _chemical(self, item: dict) -> URIRef:
        name = str(item["name"])
        smiles = item.get("SMILES")
        smiles = smiles if isinstance(smiles, str) and smiles.strip() else None
        chem = chemical_iri(name, smiles)
        g = self.g
        g.add((chem, RDF.type, ALIME.Chemical))
        g.add((chem, RDFS.label, Literal(name)))
        if item.get("cas"):
            g.add((chem, ALIME.casNumber, Literal(str(item["cas"]))))
        for alias in item.get("aliases") or []:
            g.add((chem, SKOS.altLabel, Literal(str(alias))))
        if smiles:
            g.add((chem, ALIME.smiles, Literal(smiles)))
            key = inchikey(smiles)
            if key:
                g.add((chem, ALIME.inchiKey, Literal(key)))
        cid = item.get("pubchem_cid")
        if isinstance(cid, int) and not isinstance(cid, bool):
            g.add((chem, SKOS.exactMatch, URIRef(f"{PUBCHEM}{cid}")))
        return chem

    # ── Quantities and protocols ────────────────────────────────────────

    def _unit_repair(self, node, item):
        from libs.unit.repair_state import valid_repair, effective_unit
        inspection = item.get('unit_inspection') or {}
        if inspection.get('status') not in (None, 'repaired', 'not_needed'):
            self.g.add((node, ALIME.warning, Literal('Unit interpretation requires review: ' +
                ', '.join(inspection.get('diagnostics') or [inspection['status']]))))
            self.g.add((node, ALIME.unitRepairStatus, Literal(inspection['status'])))
        if valid_repair(item):
            self.g.add((node, ALIME.effectiveUnitLabel, Literal(effective_unit(item))))
            self.g.add((node, ALIME.unitRepairStatus, Literal('repaired')))
            self.g.add((node, ALIME.unitRepairEvidence,
                        Literal(json.dumps(item['unit_repair'], sort_keys=True, ensure_ascii=False))))

    def _quantity(self, node, value, unit, source=None) -> None:
        g = self.g
        g.add((node, RDF.type, ALIME.Quantity))
        if isinstance(source, str) and source:
            # Not stated for this result: a paper-level value, an inference
            # or a convention (libs.figure.cell_design).
            g.add((node, ALIME.valueSource, Literal(source)))
        if isinstance(value, (list, tuple)):
            numbers = [n for n in (_number(v) for v in value) if n is not None]
            if len(numbers) == 2:
                g.add((node, ALIME.minValue, Literal(min(numbers), datatype=XSD.decimal)))
                g.add((node, ALIME.maxValue, Literal(max(numbers), datatype=XSD.decimal)))
            else:
                for n in numbers:
                    g.add((node, ALIME.value, Literal(n, datatype=XSD.decimal)))
        else:
            number = _number(value)
            if number is not None:
                g.add((node, ALIME.value, Literal(number, datatype=XSD.decimal)))
            else:
                g.add((node, ALIME.asStated, Literal(str(value))))
        if isinstance(unit, str) and unit.strip():
            g.add((node, ALIME.unitLabel, Literal(unit.strip())))
            iri = unit_iri(unit)
            if iri is not None:
                g.add((node, ALIME.unit, iri))

    def _protocol(self, node, conditions) -> bool:
        if not isinstance(conditions, dict):
            return False
        added = False
        for key, prop in _PROTOCOL_PROPERTIES.items():
            cond = conditions.get(key)
            if not isinstance(cond, dict) or cond.get("value") is None:
                continue
            quantity = URIRef(f"{node}/{prop}")
            self._quantity(quantity, cond["value"], cond.get("unit"), cond.get("source"))
            self.g.add((node, ALIME[prop], quantity))
            added = True
        if added:
            self.g.add((node, RDF.type, ALIME.TestProtocol))
        return added

    def _design(self, node, design) -> bool:
        """A ``cell_design`` block -> an ``alime:CellDesign`` node. False when empty."""
        if not isinstance(design, dict):
            return False
        design = normalize_cell_design(design)
        g = self.g
        added = False
        for key, prop, namespace, vocabulary in (
                ("cell_format", "cellFormat", CELLFORMAT, CELL_FORMATS),
                ("cell_configuration", "cellConfiguration", CELLCONFIG, CELL_CONFIGURATIONS)):
            item = design.get(key)
            if not (isinstance(item, dict) and item.get("value") in vocabulary):
                continue
            g.add((node, ALIME[prop], concept_iri(namespace, item["value"])))
            if item.get("as_stated"):
                g.add((node, ALIME[f"{prop}AsStated"], Literal(str(item["as_stated"]))))
            if item.get("source"):
                g.add((node, ALIME[f"{prop}Source"], Literal(str(item["source"]))))
            added = True
        for key, prop in _DESIGN_QUANTITIES.items():
            item = design.get(key)
            if not isinstance(item, dict) or item.get("value") is None:
                continue
            quantity = URIRef(f"{node}/{prop}")
            self._quantity(quantity, item["value"], item.get("unit"), item.get("source"))
            g.add((node, ALIME[prop], quantity))
            added = True
        if added:
            g.add((node, RDF.type, ALIME.CellDesign))
        return added

    # ── Measurement records (tables and in-text statements) ─────────────

    def _add_record_set(self, record_set, json_pointer) -> None:
        """One table's (or the text harvest's) records -> Measurement nodes.

        Cell rows share the figure cell path. Pure substances and standalone
        formulations instead link directly to Chemical/Electrolyte subjects.
        """
        if not isinstance(record_set, dict):
            return
        rows = record_set.get("rows")
        if not isinstance(rows, list) or not rows:
            return

        g = self.g
        source = record_set.get("source") or {}
        kind = source.get("kind")
        extraction_source = "table" if kind == "table" else "text"
        number = source.get("number")
        run = self._extraction_run(record_set.get("method") or f"{extraction_source}-llm",
                                   record_set.get("model"),
                                   record_set.get("schema_version"))

        table = None
        if extraction_source == "table":
            table = table_iri(self.scope, number if number is not None else "?")
            g.add((self.paper, ALIME.hasTable, table))
            g.add((table, RDF.type, ALIME.Table))
            g.add((table, PROV.wasGeneratedBy, run))
            label = source.get("label") or f"Table {number}"
            g.add((table, RDFS.label, Literal(str(label))))
            if number is not None:
                g.add((table, ALIME.tableNumber, Literal(str(number))))
            if source.get("caption"):
                g.add((table, ALIME.caption, Literal(str(source["caption"]))))
            if source.get("image"):
                g.add((table, ALIME.imageFile, Literal(str(source["image"]))))

        for warning in record_set.get("warnings") or []:
            target = table if table is not None else self.paper
            g.add((target, ALIME.warning, Literal(str(warning))))

        for index, row in enumerate(rows):
            if isinstance(row, dict):
                self._add_row(row, table, number, run, extraction_source,
                              locator={**source, "row_index": row.get("row_index"),
                                       "json_pointer": f"{json_pointer}/rows/{index}"})

    def _add_row(self, row, table, table_number, run, extraction_source,
                 series_node=None, figure_node=None, locator=None) -> None:
        g = self.g
        row_index = row.get("row_index")
        row_index = row_index if isinstance(row_index, int) else 0
        row_node = series_node or row_iri(self.scope, table_number, row_index)
        subject = row.get("subject") or {"type": "cell"}
        kind = subject.get("type", "cell")
        if kind == "chemical_substance":
            cell = self._chemical(subject)
        elif kind == "electrolyte_formulation":
            cell = URIRef(f"{self.base}formulation/{cell_hash(row)}")
            self._electrolyte(None, row.get("electrolyte"), row.get("molar_composition"), node=cell)
            g.add((cell, RDF.type, ALIME.Electrolyte))
            g.add((cell, RDFS.label, Literal(subject.get("name") or row.get("label") or "formulation")))
        elif kind in ("material", "unknown"):
            # Without a verified composition, material names can be paper-local.
            cell = URIRef(f"{row_node}/subject")
            g.add((cell, RDF.type, ALIME.Material))
            g.add((cell, RDFS.label, Literal(subject.get("name") or row.get("label") or "unknown")))
        else:
            cell = self._cell(row, source=extraction_source)

        # The row's own conditions become a protocol on the cell, so a
        # measurement that states none still says how the cell was tested.
        protocol = URIRef(f"{row_node}/protocol")
        has_row_protocol = self._protocol(protocol, row.get("conditions"))
        if has_row_protocol and kind == "cell":
            g.add((cell, ALIME.reportedProtocol, protocol))
        # How the cell of this row was built, shared by all its measurements.
        design = URIRef(f"{row_node}/design")
        has_design = kind == "cell" and self._design(design, row.get("cell_design"))

        for index, measurement in enumerate(row.get("measurements") or []):
            if not isinstance(measurement, dict):
                continue
            node = (URIRef(f"{series_node}/measurement/{index}") if series_node is not None
                    else measurement_iri(self.scope, table_number, row_index, index))
            g.add((cell, ALIME.hasMeasurement, node))
            g.add((node, ALIME.measurementSubject, cell))
            g.add((node, ALIME.subjectType, Literal(kind)))
            g.add((node, RDF.type, ALIME.Measurement))
            g.add((node, PROV.wasGeneratedBy, run))
            g.add((node, ALIME.extractionSource, Literal(extraction_source)))
            g.add((node, ALIME.rowIndex, Literal(row_index)))
            if table is not None:
                g.add((node, ALIME.fromTable, table))
            if series_node is not None:
                g.add((node, ALIME.fromSeries, series_node))
                g.add((node, ALIME.fromFigure, figure_node))
                g.add((node, ALIME.valueSource, Literal("digitized")))
                if measurement.get("x_category") is not None:
                    g.add((node, ALIME.xCategory, Literal(str(measurement["x_category"]))))
                if _number(measurement.get("x_index")) is not None:
                    g.add((node, ALIME.xIndex, _lit(_number(measurement["x_index"]))))

            fom = measurement.get("property_fom")
            if isinstance(fom, str) and fom:
                g.add((node, ALIME.measuresProperty, concept_iri(PROP, fom)))
            if measurement.get("property_as_stated"):
                g.add((node, ALIME.propertyAsStated,
                       Literal(str(measurement["property_as_stated"]))))

            value = _number(measurement.get("value"))
            if value is not None:
                g.add((node, ALIME.value, Literal(value, datatype=XSD.decimal)))
            if measurement.get("unit"):
                g.add((node, ALIME.unitLabel, Literal(str(measurement["unit"]))))
                iri = unit_iri(measurement["unit"])
                if iri is not None:
                    g.add((node, ALIME.unit, iri))
            canonical = _number(measurement.get("canonical_value"))
            derivation = _canonical_derivation(measurement.get("solubility"))
            if derivation:
                g.add((node, ALIME.canonicalDerivation, Literal(derivation)))
            self._unit_repair(node, measurement)
            if canonical is not None:
                g.add((node, ALIME.canonicalValue, Literal(canonical, datatype=XSD.decimal)))
                if measurement.get("canonical_unit") is not None:
                    g.add((node, ALIME.canonicalUnit,
                           Literal(str(measurement["canonical_unit"]))))
            if measurement.get("value_as_stated"):
                g.add((node, ALIME.valueAsStated,
                       Literal(str(measurement["value_as_stated"]))))
            if _number(measurement.get("cycle_number")) is not None:
                g.add((node, ALIME.cycleNumber, _lit(_number(measurement["cycle_number"]))))
            if measurement.get("qualifier"):
                g.add((node, ALIME.qualifier, Literal(str(measurement["qualifier"]))))
            if measurement.get("method"):
                g.add((node, ALIME.measurementMethod, Literal(str(measurement["method"]))))
            if measurement.get("statistic"):
                g.add((node, ALIME.statistic, Literal(str(measurement["statistic"]))))
            for field, prop in (("unit_source", "unitSource"), ("value_origin", "valueOrigin"),
                                ("origin_evidence", "originEvidence")):
                if measurement.get(field):
                    g.add((node, ALIME[prop], Literal(str(measurement[field]))))

            label = row.get("label")
            g.add((node, RDFS.label, _measurement_label(label, fom, measurement)))
            if isinstance(label, str) and label.strip():
                g.add((node, ALIME.rowLabel, Literal(label.strip())))
            if row.get("statement"):
                g.add((node, ALIME.statement, Literal(str(row["statement"]))))

            # Provenance of the *result*, not of the extraction: a review's
            # comparison table reports other groups' numbers, and attributing
            # them to the paper being read would be wrong.
            cited = measurement.get("cited_reference") or row.get("cited_reference")
            if cited:
                g.add((node, ALIME.citedReference, Literal(str(cited))))
            if isinstance(row.get("is_this_work"), bool):
                g.add((node, ALIME.isThisWork, Literal(row["is_this_work"])))

            own = URIRef(f"{node}/protocol")
            if self._protocol(own, measurement.get("conditions")):
                g.add((node, ALIME.underProtocol, own))
            elif has_row_protocol:
                g.add((node, ALIME.underProtocol, protocol))

            if has_design:
                g.add((node, ALIME.hasCellDesign, design))

            warnings = measurement.get("warnings") or []
            for warning in warnings:
                g.add((node, ALIME.warning, Literal(str(warning))))
            g.add((node, ALIME.reviewStatus, Literal("flagged" if warnings or g.value(node, ALIME.warning) else "unreviewed")))
            source_locator = {**(locator or {}), "measurement_index": index}
            if isinstance(row.get("figure_evidence"), dict):
                # A value read from a photograph's caption: where the picture is.
                source_locator["figure_evidence"] = row["figure_evidence"]
            if series_node is not None:
                source_locator["point_index"] = measurement.get("point_index", index)
                if not source_locator.get("normalized_layout"):
                    source_locator["json_pointer"] += f"/data_points/{source_locator['point_index']}"
            else:
                source_locator["json_pointer"] = f"{source_locator.get('json_pointer', '')}/measurements/{index}"
            add_measurement_observation(g, node, self.paper, self.document, source_locator)

    # ── Legacy text extraction ──────────────────────────────────────────

    def _add_text_extraction(self, text) -> None:
        if not isinstance(text, list):
            return
        g = self.g
        for entry in text:
            if not isinstance(entry, dict):
                continue
            graph_data = entry.get("graph_data") if isinstance(entry.get("graph_data"), dict) else {}
            number = graph_data.get("figure")
            fig = self._figure_node(number) if number is not None else None
            panel_label = graph_data.get("graph_label")
            for i, raw in enumerate(entry.get("cell") or []):
                if not isinstance(raw, dict):
                    continue
                block = {
                    "battery_chemistry": [],
                    "cell_components": {role: normalize_component((raw.get("cell_components") or {}).get(role) or raw.get(field), role=role)
                                        for field, role in _TEXT_COMPONENT_FIELDS.items()},
                    "electrolyte": {},
                }
                block["cell_components"] = {k: v for k, v in block["cell_components"].items() if v}
                name = raw.get("name_cell")
                digest_input = dict(block, text_label=name, figure=number, index=i)
                cell = cell_iri(self.base, cell_hash(digest_input))
                if cell in self._cells:
                    continue
                self._cells.add(cell)
                g.add((cell, RDF.type, ALIME.Cell))
                g.add((self.paper, ALIME.hasCell, cell))
                g.add((cell, ALIME.extractionSource, Literal("text")))
                g.add((cell, ALIME.cellHash, Literal(str(cell).rsplit("/", 1)[-1])))
                g.add((cell, RDFS.label, Literal(str(name) if name else f"text cell {i}")))
                if fig is not None:
                    g.add((cell, ALIME.describesFigure, fig))
                if isinstance(panel_label, str) and panel_label.strip():
                    g.add((cell, ALIME.panelLabel, Literal(panel_label.strip())))
                for role, comp in block["cell_components"].items():
                    self._component(cell, role, comp)
                electrolyte = raw.get("name_electrolyte")
                if isinstance(electrolyte, str) and electrolyte.strip():
                    node = URIRef(f"{cell}/electrolyte")
                    g.add((cell, ALIME.hasElectrolyte, node))
                    g.add((node, RDF.type, ALIME.Electrolyte))
                    g.add((node, ALIME.asStated, Literal(electrolyte.strip())))
                conditions = raw.get("measurement_condition")
                if isinstance(conditions, dict):
                    parsed = {key: CONDITION_PARSERS[key](_unwrap_condition(conditions.get(key)))
                              for key in _PROTOCOL_PROPERTIES if key in CONDITION_PARSERS}
                    protocol = URIRef(f"{self.scope}protocol/{quote(str(cell), safe='')}")
                    if self._protocol(protocol, parsed):
                        g.add((cell, ALIME.reportedProtocol, protocol))


def _series_warnings(fom, metrics, panel, y_axis) -> list[str]:
    """Why a curve cannot be right as digitised; empty when nothing is suspect.

    Three checks: a capacity that ends far above where it started, an
    Arrhenius plot's ln(D) standing where D itself is expected, and values
    outside the property's plausible range (``_range_warnings``).
    """
    if not isinstance(fom, list) or len(fom) != 1 or "yMin" not in metrics:
        return []
    warnings = []
    retention = metrics.get("retention")
    if isinstance(retention, (int, float)) and retention > MAX_RETENTION:
        warnings.append(
            f"final value is {retention:.3g}x the initial one; a missing first point, a "
            "mixed-up axis or two curves merged into one series is the usual cause.")
    label = (panel or {}).get("y2_label" if y_axis == "right" else "y_label")
    if fom[0] == "diffusion_coefficient" and re.match(r"\s*(?:ln|log)", str(label or ""), re.IGNORECASE):
        warnings.append(f"values are the logarithm of the diffusion coefficient (axis: {label}), "
                        "not the coefficient itself.")
    return warnings + _range_warnings(fom[0], metrics, panel, y_axis)


def _range_warnings(prop, metrics, panel, y_axis) -> list[str]:
    """The bounds of a table value (``libs.records.validate``), on the curve's extremes.

    Checked in the property's canonical unit; an axis unit that cannot be
    converted leaves the curve unchecked. A 1 % margin of the range absorbs
    digitisation noise at the axis ends.
    """
    bounds = PLAUSIBLE_RANGES.get(prop)
    if bounds is None:
        return []
    panel = panel if isinstance(panel, dict) else {}
    axis_unit = panel.get("y2_unit" if y_axis == "right" else "y_unit")
    unit = normalize_property_unit(axis_unit) if axis_unit else None
    low_value, _ = canonical_measurement(prop, metrics["yMin"], unit)
    high_value, canonical_unit = canonical_measurement(prop, metrics["yMax"], unit)
    if low_value is None or high_value is None:
        return []
    low, high = bounds
    margin = 0.01 * (high - low)
    if low - margin <= low_value and high_value <= high + margin:
        return []
    return [f"{prop} values span {low_value:g}–{high_value:g} {canonical_unit or ''}".rstrip()
            + f", outside the plausible range {low:g}–{high:g}; check the axis reading "
              "and the unit."]


_DERIVATION_KEYS = ("status", "solute", "basis", "basis_source", "method",
                    "electrolyte_density", "electrolyte_density_source", "assumptions", "issue")


def _canonical_derivation(block) -> str | None:
    """How a composition-dependent canonical value was reached, as compact JSON.

    Today that is a solubility converted to the solute's mole fraction
    (``libs.unit.solubility``): what dissolved, per solvent or per solution,
    and whether a solution density had to be estimated.
    """
    if not isinstance(block, dict):
        return None
    kept = {key: block[key] for key in _DERIVATION_KEYS if block.get(key) not in (None, [], "")}
    return json.dumps(kept, sort_keys=True, ensure_ascii=False) if kept else None


def _measurement_label(row_label, fom, measurement) -> Literal:
    """A readable label: "3D LLZO nanofibers: ionic_conductivity = 0.00032 S/cm"."""
    parts = []
    if isinstance(row_label, str) and row_label.strip():
        parts.append(row_label.strip())
    right = str(fom) if isinstance(fom, str) and fom else "measurement"
    value = measurement.get("value")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        right += f" = {value:g}"
        if measurement.get("unit"):
            right += f" {measurement['unit']}"
    parts.append(right)
    return Literal(": ".join(parts))


def _narrow_property(label, fom: list) -> list:
    """On a dual-axis panel, pick the property the series label names.

    The digitizer copies the panel's whole ``property_fom`` list onto every
    series, so a Coulombic-efficiency curve on a capacity/efficiency panel
    would otherwise be given a capacity retention. When the label itself
    names a property ("... Coulombic Efficiency"), that one is used;
    otherwise the panel's list is left as it is.
    """
    if not isinstance(label, str) or not label.strip():
        return fom
    named = [c for c in normalize_property_fom([label])[0] if c != "other"]
    if not named:
        return fom
    chosen = [c for c in named if c in fom]
    if chosen:
        return chosen
    # The label names a property the panel does not list (typically the
    # right-hand axis of a dual-axis plot that the panel only described by
    # its left axis): the label is the more specific evidence.
    return named


def _unwrap_condition(raw):
    """Text-miner conditions: ``[null]``, ``{"value": null, "unit": null}`` -> ``None``."""
    if isinstance(raw, list):
        values = [v for v in raw if v is not None]
        return values if values else None
    if isinstance(raw, dict) and raw.get("value") is None:
        return None
    return raw


# ── Public API ─────────────────────────────────────────────────────────────

def build_paper_graph(extracted: dict, paper_dir=None, include_points: bool = False) -> Graph:
    """Graph for one paper's ``extracted_data.json`` content."""
    return PaperGraphBuilder(extracted, paper_dir, include_points=include_points).build()


def write_paper_graph(extracted: dict, paper_dir, include_points: bool = False,
                      jsonld: bool = False) -> tuple[Path, int]:
    """Build and write ``<paper_dir>/knowledge_graph.ttl``; return ``(path, n_triples)``."""
    paper_dir = Path(paper_dir)
    graph = build_paper_graph(extracted, paper_dir, include_points=include_points)
    path = paper_dir / KG_FILENAME
    graph.serialize(destination=str(path), format="turtle")
    write_observations(graph, paper_dir / "observations.jsonl")
    if jsonld:
        graph.serialize(destination=str(path.with_suffix(".jsonld")), format="json-ld", indent=2)
    return path, len(graph)


def build_from_file(json_path, include_points: bool = False, jsonld: bool = False) -> tuple[Path, int]:
    """Convenience for the backfill CLI: read a JSON file, write its graph beside it."""
    json_path = Path(json_path)
    with open(json_path, encoding="utf-8") as f:
        extracted = json.load(f)
    if (extracted.get("source_document") or {}).get("kind") == "supplementary":
        # An SI file cannot name its paper; the acquisition manifest
        # (<paper>/extraction/<slot>/extracted_data.json) can.
        try:
            manifest = json.loads((json_path.parents[2] / "manifest.json").read_text(encoding="utf-8"))
        except (IndexError, OSError, ValueError):
            manifest = {}
        if manifest.get("doi") == extracted.get("doi"):
            extracted["title"] = manifest.get("title") or extracted.get("title")
    return write_paper_graph(extracted, json_path.parent, include_points=include_points, jsonld=jsonld)


__all__ = ["KG_FILENAME", "PaperGraphBuilder", "build_paper_graph", "write_paper_graph",
           "build_from_file", "doi_safe"]
