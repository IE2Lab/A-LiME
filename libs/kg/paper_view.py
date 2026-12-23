"""A readable picture of one paper's knowledge graph.

A per-paper graph is thousands of triples, most of them bookkeeping: one
Observation per digitized point, a Quantity node per number, provenance and
dedup links. Drawn as-is it is a hairball. This module folds it into the
story a reader cares about::

    Paper -> Figure / Table / text -> DataSeries -> Cell -> Electrolyte -> Chemical
                                                     \\-> anode / cathode ... -> Material

- Quantities become text on their parent ("anode · 94.5 % AM").
- Observations are counted per data series ("33 digitized points") with the
  protocol summarised ("T −60…20 °C · 0.2 C"); text and table Measurements
  become one labelled edge per (source, subject).
- Provenance, context passages and possibleDuplicateOf/ConflictWith are left out.
- Cells with the same composition up to letter case get a dashed
  "same composition?" edge, because that is usually an extraction duplicate.

``paper_view`` returns plain dicts; ``to_dot`` / ``to_html`` / ``write_paper_view``
render them. The HTML lays the DOT out in the browser with Graphviz (WASM),
so nothing has to be installed, and offers SVG download for a figure.
"""

from __future__ import annotations

import html
import json
import re
from collections import defaultdict
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SKOS

from .export import local_name
from .ontology import ALIME

GRAPHVIZ_WASM = "https://cdn.jsdelivr.net/npm/@hpcc-js/wasm-graphviz@1.30.0/dist/index.js"

# Fill, border for each node kind (light, print-friendly).
KIND_STYLE = {
    "paper":       ("#1f2937", "#111827"),
    "figure":      ("#e0ecff", "#3b6fd8"),
    "panel":       ("#eef4ff", "#7da2e8"),
    "table":       ("#e0ecff", "#3b6fd8"),
    "text":        ("#e0ecff", "#3b6fd8"),
    "series":      ("#f3f6fb", "#8aa0bf"),
    "cell":        ("#fff1dc", "#d98a1a"),
    "electrolyte": ("#e3f5ec", "#2f9a68"),
    "chemical":    ("#ffffff", "#2f9a68"),
    "material":    ("#ffffff", "#b5651d"),
}
KIND_ORDER = ["paper", "figure", "table", "text", "panel", "series", "cell", "electrolyte",
              "chemical", "material"]
_ROLES = (("salt", ALIME.hasSalt), ("solvent", ALIME.hasSolvent), ("additive", ALIME.hasAdditive))
_PROTOCOL = (("T", ALIME.temperature), ("C-rate", ALIME.cRate),
             ("j", ALIME.currentDensity), ("V", ALIME.voltageRange))


# ── small helpers ────────────────────────────────────────────────────────────

def _num(lit) -> str:
    try:
        return f"{float(lit):g}"
    except (TypeError, ValueError):
        return str(lit)


def _text(graph: Graph, node, prop):
    value = graph.value(node, prop)
    return None if value is None else str(value)


def _types(graph: Graph, node) -> set[str]:
    return {local_name(t) for t in graph.objects(node, RDF.type)}


def _label(graph: Graph, node) -> str:
    for prop in (RDFS.label, SKOS.prefLabel, ALIME.asStated, SKOS.notation):
        value = graph.value(node, prop)
        if value is not None:
            return str(value)
    return local_name(node)


def _humanize(term) -> str:
    return local_name(term).replace("_", " ") if term is not None else ""


def quantity_text(graph: Graph, node) -> str:
    """``"94.5 %"``, ``"2.5–4.2 V"`` or the value as stated."""
    unit = _text(graph, node, ALIME.unitLabel) or ""
    lo, hi = graph.value(node, ALIME.minValue), graph.value(node, ALIME.maxValue)
    if lo is not None and hi is not None:
        number = f"{_num(lo)}–{_num(hi)}"
    else:
        values = sorted(graph.objects(node, ALIME.value), key=float)
        number = "/".join(_num(v) for v in values) or _text(graph, node, ALIME.asStated) or "?"
    return f"{number} {unit}".strip()


def _quantity_numbers(graph: Graph, node):
    unit = _text(graph, node, ALIME.unitLabel) or ""
    nums = [float(v) for v in graph.objects(node, ALIME.value)]
    for prop in (ALIME.minValue, ALIME.maxValue):
        nums += [float(v) for v in graph.objects(node, prop)]
    return unit, nums


def _range_text(unit_values: dict) -> str:
    parts = []
    for unit, nums in unit_values.items():
        if not nums:
            continue
        lo, hi = min(nums), max(nums)
        parts.append(f"{lo:g} {unit}".strip() if lo == hi else f"{lo:g}…{hi:g} {unit}".strip())
    return ", ".join(parts)


def protocol_summary(graph: Graph, protocols) -> str:
    """One line across many TestProtocol nodes: ``"T −60…20 °C · 0.2 C"``."""
    collected: dict[str, dict] = {key: defaultdict(list) for key, _ in _PROTOCOL}
    for protocol in protocols:
        for key, prop in _PROTOCOL:
            for q in graph.objects(protocol, prop):
                unit, nums = _quantity_numbers(graph, q)
                collected[key][unit].extend(nums)
    parts = []
    for key, _ in _PROTOCOL:
        text = _range_text(collected[key])
        if text:
            parts.append(f"T {text}" if key == "T" else text)
    return " · ".join(parts).replace("-", "−")


def electrolyte_formula(graph: Graph, electrolyte) -> str:
    """``"3 m LiFSI in EMC:MP (1:1 v:v) + 4 wt% FEC"`` from the component nodes."""
    def parts(prop):
        out = []
        for comp in sorted(graph.objects(electrolyte, prop), key=str):
            name = _text(graph, comp, ALIME.asStated) or _label(graph, graph.value(comp, ALIME.chemical) or comp)
            amount = graph.value(comp, ALIME.amount)
            out.append((name, quantity_text(graph, amount) if amount is not None else ""))
        return out

    salts, solvents, additives = (parts(p) for _, p in _ROLES)
    text = " + ".join(f"{a} {n}".strip() for n, a in salts)
    if solvents:
        units = {a.split(" ", 1)[1] if " " in a else "" for _, a in solvents}
        if len(solvents) > 1 and len(units) == 1 and all(a for _, a in solvents):
            ratio = ":".join(a.split(" ", 1)[0] for _, a in solvents)
            solv = f"{':'.join(n for n, _ in solvents)} ({ratio} {units.pop()})".replace(" )", ")")
        else:
            solv = ", ".join(n if len(solvents) == 1 else f"{n} {a}".strip() for n, a in solvents)
        text = f"{text} in {solv}" if text else solv
    if additives:
        text += " + " + ", ".join(f"{a} {n}".strip() for n, a in additives)
    return text.strip() or "(composition not extracted)"


# ── the view ─────────────────────────────────────────────────────────────────

class _View:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self._ids: dict[str, str] = {}

    def nid(self, iri) -> str:
        key = str(iri)
        if key not in self._ids:
            self._ids[key] = f"n{len(self._ids)}"
        return self._ids[key]

    def node(self, iri, kind, title, lines=(), details=None) -> str:
        nid = self.nid(iri)
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, "iri": str(iri), "kind": kind, "title": title,
                               "lines": [l for l in lines if l], "details": details or {}}
        return nid

    def edge(self, src, dst, label="", style="solid"):
        edge = {"source": src, "target": dst, "label": label, "style": style}
        if edge not in self.edges:
            self.edges.append(edge)


def _details(graph: Graph, node, skip=()) -> dict:
    """Literal properties of a node, for the click-to-inspect panel."""
    out: dict[str, str] = {}
    for p, o in sorted(graph.predicate_objects(node)):
        if not isinstance(o, Literal) or p in skip:
            continue
        key, value = local_name(p), str(o)
        if len(value) > 600:
            value = value[:600] + "…"
        out[key] = f"{out[key]}\n{value}" if key in out else value
    return out


def _cell_signature(graph: Graph, cell) -> tuple:
    comps = []
    for comp in graph.objects(cell, ALIME.hasComponent):
        material = graph.value(comp, ALIME.material)
        comps.append((_text(graph, comp, ALIME.role) or "",
                      _label(graph, material if material is not None else comp).lower()))
    electrolyte = graph.value(cell, ALIME.hasElectrolyte)
    formula = electrolyte_formula(graph, electrolyte).lower() if electrolyte is not None else ""
    return (_text(graph, cell, ALIME.chemistryAsStated) or "", formula, tuple(sorted(comps)))


def paper_view(graph: Graph, cells=None, max_cells: int | None = None) -> dict:
    """Fold one paper's RDF graph into ``{"paper", "nodes", "edges", "stats"}``.

    ``cells``: cell hashes (or IRI suffixes) to keep; ``max_cells``: keep the
    first N cells by evidence count. Either drops figures, tables and series
    that do not touch a kept cell or formulation.
    """
    papers = list(graph.subjects(RDF.type, ALIME.Paper))
    if len(papers) != 1:
        raise ValueError(f"expected one alime:Paper in the graph, found {len(papers)}")
    paper = papers[0]
    view = _View()

    # Which cells to draw.
    all_cells = sorted(graph.objects(paper, ALIME.hasCell), key=str)
    evidence = {c: len(set(graph.subjects(ALIME.observationSubject, c))) for c in all_cells}
    keep = all_cells
    if cells:
        wanted = [str(c).strip() for c in cells]
        keep = [c for c in all_cells if any(str(c).endswith(w) or _text(graph, c, ALIME.cellHash) == w
                                            for w in wanted)]
        if not keep:
            raise ValueError(f"no cell matches {wanted}; cells: "
                             f"{', '.join(_text(graph, c, ALIME.cellHash) or str(c) for c in all_cells)}")
    if max_cells:
        keep = sorted(keep, key=lambda c: (-evidence[c], str(c)))[:max_cells]
    keep_set = set(keep)
    filtered = len(keep) != len(all_cells)

    # Paper node.
    runs = {(_text(graph, r, ALIME.method), _text(graph, r, ALIME.model))
            for r in graph.subjects(RDF.type, ALIME.ExtractionRun)}
    run_text = "; ".join(f"{m} · {model}" for m, model in sorted(runs, key=str) if m or model)
    doi = _text(graph, paper, URIRef("http://purl.org/dc/terms/identifier")) or _label(graph, paper)
    n_obs = len(set(graph.objects(paper, ALIME.hasObservation)))
    paper_id = view.node(paper, "paper", doi, [
        f"published {_text(graph, paper, URIRef('http://purl.org/dc/terms/issued'))}"
        if graph.value(paper, URIRef("http://purl.org/dc/terms/issued")) else "",
        f"extracted by {run_text}" if run_text else "",
        f"{len(all_cells)} cells · {n_obs} observations"
        + (f" (showing {len(keep)} cells)" if filtered else ""),
    ], _details(graph, paper))

    # Materials and chemicals are shared hubs.
    def material_node(comp):
        material = graph.value(comp, ALIME.material)
        target = material if material is not None else comp
        composition = _text(graph, comp, ALIME.composition)
        title = _label(graph, target)
        lines = [composition] if composition and composition != title else []
        return view.node(target, "material", title, lines, _details(graph, target))

    def chemical_node(chem, fallback):
        if chem is None:
            return view.node(fallback, "chemical", _label(graph, fallback), [], _details(graph, fallback))
        details = _details(graph, chem)
        return view.node(chem, "chemical", _label(graph, chem), [], details)

    def electrolyte_node(electrolyte):
        title = _text(graph, electrolyte, RDFS.label)
        formula = electrolyte_formula(graph, electrolyte)
        status = _text(graph, electrolyte, ALIME.molarCompositionStatus)
        nid = view.node(electrolyte, "electrolyte", title or "Electrolyte",
                        [formula, f"molar composition: {status}" if status else ""],
                        _details(graph, electrolyte))
        for role, prop in _ROLES:
            for comp in graph.objects(electrolyte, prop):
                view.edge(nid, chemical_node(graph.value(comp, ALIME.chemical), comp), role)
        return nid

    # Series metadata: design per cell (format, configuration, N/P).
    designs = defaultdict(set)
    for series in graph.subjects(ALIME.testedCell, None):
        cell = graph.value(series, ALIME.testedCell)
        design = graph.value(series, ALIME.hasCellDesign)
        if design is None:
            continue
        parts = [_text(graph, design, ALIME.cellFormatAsStated) or _humanize(graph.value(design, ALIME.cellFormat)),
                 _humanize(graph.value(design, ALIME.cellConfiguration))]
        np_ratio = graph.value(design, ALIME.npRatio)
        if np_ratio is not None:
            parts.append(f"N/P {quantity_text(graph, np_ratio)}")
        designs[cell].add(" · ".join(p for p in parts if p))

    cell_ids = {}
    for cell in keep:
        hash_ = _text(graph, cell, ALIME.cellHash) or local_name(cell)
        lines = [_text(graph, cell, ALIME.chemistryAsStated) or _humanize(graph.value(cell, ALIME.batteryChemistry))]
        lines += sorted(d for d in designs.get(cell, ()) if d)
        lines.append(f"{evidence[cell]} observations")
        cid = cell_ids[cell] = view.node(cell, "cell", f"Cell {hash_[:6]}", lines, _details(graph, cell))
        electrolyte = graph.value(cell, ALIME.hasElectrolyte)
        if electrolyte is not None:
            view.edge(cid, electrolyte_node(electrolyte), "electrolyte")
        for comp in sorted(graph.objects(cell, ALIME.hasComponent), key=str):
            role = (_text(graph, comp, ALIME.role) or "component").replace("_", " ")
            content = graph.value(comp, ALIME.activeMaterialContent)
            label = role + (f" · {quantity_text(graph, content)} AM" if content is not None else "")
            view.edge(cid, material_node(comp), label)

    # Possible duplicate cells: same composition when case is ignored.
    groups = defaultdict(list)
    for cell in keep:
        groups[_cell_signature(graph, cell)].append(cell)
    duplicate_pairs = 0
    for members in groups.values():
        for a, b in zip(members, members[1:]):
            view.edge(cell_ids[a], cell_ids[b], "same composition?", "duplicate")
            duplicate_pairs += 1

    # Figures -> (panels) -> series -> cell, with observations folded into the series.
    obs_by_series = defaultdict(list)
    for obs in graph.objects(paper, ALIME.hasObservation):
        source = graph.value(obs, ALIME.sourceResult)
        if source is not None and (source, RDF.type, ALIME.DataSeries) in graph:
            obs_by_series[source].append(obs)

    figures_empty = figures_elsewhere = 0
    for figure in sorted(graph.objects(paper, ALIME.hasFigure), key=lambda f: _label(graph, f)):
        all_series = list(graph.objects(figure, ALIME.hasSeries))
        series_list = [s for s in all_series if graph.value(s, ALIME.testedCell) in keep_set]
        if not series_list:
            if all_series:
                figures_elsewhere += 1
            else:
                figures_empty += 1
            continue
        panels = sorted(graph.objects(figure, ALIME.hasPanel), key=str)
        fig_lines = []
        if len(panels) == 1:
            p = panels[0]
            fig_lines.append(f"{_humanize(graph.value(p, ALIME.measuresProperty))} vs "
                             f"{_humanize(graph.value(p, ALIME.againstQuantity))}")
        warnings = len(list(graph.objects(figure, ALIME.warning)))
        if warnings:
            fig_lines.append(f"⚠ {warnings} extraction warning{'s' if warnings > 1 else ''}")
        fid = view.node(figure, "figure", _label(graph, figure), fig_lines, _details(graph, figure))
        view.edge(paper_id, fid)
        panel_ids = {}
        if len(panels) > 1:
            for p in panels:
                panel_ids[p] = view.node(p, "panel", f"panel {_text(graph, p, ALIME.panelLabel) or ''}".strip(),
                                         [f"{_humanize(graph.value(p, ALIME.measuresProperty))} vs "
                                          f"{_humanize(graph.value(p, ALIME.againstQuantity))}"],
                                         _details(graph, p))
                view.edge(fid, panel_ids[p])
        for series in sorted(series_list, key=lambda s: int(_text(graph, s, ALIME.seriesIndex) or 0)):
            obs = obs_by_series.get(series, [])
            points = [o for o in obs if _text(graph, o, ALIME.observationKind) == "digitized_point"]
            derived = [o for o in obs if o not in points]
            lines = []
            if not panels:   # otherwise the figure or panel node already says it
                lines.append(f"{_humanize(graph.value(series, ALIME.measuresProperty))} vs "
                             f"{_humanize(graph.value(series, ALIME.againstQuantity))}")
            if points:
                lines.append(f"{len(points)} digitized points")
            for o in derived[:3]:
                value = graph.value(o, ALIME.value)
                unit = _text(graph, o, ALIME.unitLabel) or ""
                lines.append(f"{_humanize(graph.value(o, ALIME.measuresProperty))}"
                             + (f" = {_num(value)} {unit}".rstrip() if value is not None else ""))
            if len(derived) > 3:
                lines.append(f"+{len(derived) - 3} derived values")
            protocols = {graph.value(o, ALIME.underProtocol) for o in obs} | {graph.value(series, ALIME.underProtocol)}
            lines.append(protocol_summary(graph, [p for p in protocols if p is not None]))
            sid = view.node(series, "series", f"“{_label(graph, series)}”", lines, _details(graph, series))
            panel = graph.value(series, ALIME.inPanel)
            view.edge(panel_ids.get(panel, fid), sid)
            view.edge(sid, cell_ids[graph.value(series, ALIME.testedCell)], "tested cell")

    # Text and table measurements: one labelled edge per (source, subject).
    by_source = defaultdict(lambda: defaultdict(list))
    for measurement in graph.subjects(RDF.type, ALIME.Measurement):
        subject = graph.value(measurement, ALIME.measurementSubject)
        if subject is None:
            continue
        if (subject, RDF.type, ALIME.Cell) in graph and subject not in keep_set:
            continue
        if filtered and (subject, RDF.type, ALIME.Cell) not in graph:
            continue   # a worked example keeps to the chosen cells
        table = graph.value(measurement, ALIME.fromTable)
        by_source[table if table is not None else "text"][subject].append(measurement)

    for source, subjects in sorted(by_source.items(), key=lambda kv: str(kv[0])):
        if source == "text":
            src = view.node(f"{paper}#text", "text", "Text statements",
                            [f"{sum(len(v) for v in subjects.values())} reported values"])
        else:
            src = view.node(source, "table", _label(graph, source),
                            [(_text(graph, source, ALIME.caption) or "")[:60]], _details(graph, source))
        view.edge(paper_id, src)
        for subject, rows in subjects.items():
            if (subject, RDF.type, ALIME.Cell) in graph:
                dst = cell_ids[subject]
            elif (subject, RDF.type, ALIME.Electrolyte) in graph:
                dst = electrolyte_node(subject)
            else:
                dst = chemical_node(subject if (subject, RDF.type, ALIME.Chemical) in graph else None, subject)
            props = sorted({_humanize(graph.value(m, ALIME.measuresProperty)) or "value" for m in rows})
            label = ", ".join(props[:3]) + (f" +{len(props) - 3}" if len(props) > 3 else "")
            if len(rows) == 1:
                value = graph.value(rows[0], ALIME.value)
                if value is not None:
                    label += f" = {_num(value)} {_text(graph, rows[0], ALIME.unitLabel) or ''}".rstrip()
            else:
                label += f" (n={len(rows)})"
            view.edge(src, dst, label)

    plural = lambda n: "s" if n > 1 else ""
    if figures_empty:
        view.nodes[paper_id]["lines"].append(
            f"{figures_empty} figure{plural(figures_empty)} without extracted series not shown")
    if figures_elsewhere:
        view.nodes[paper_id]["lines"].append(
            f"{figures_elsewhere} figure{plural(figures_elsewhere)} about other cells not shown")

    # Cells reached by nothing else hang off the paper.
    reached = {e["target"] for e in view.edges}
    for cell in keep:
        if cell_ids[cell] not in reached:
            view.edge(paper_id, cell_ids[cell])

    counts = defaultdict(int)
    for n in view.nodes.values():
        counts[n["kind"]] += 1
    return {
        "paper": {"iri": str(paper), "doi": doi},
        "nodes": list(view.nodes.values()),
        "edges": view.edges,
        "stats": {"triples": len(graph), "nodes": len(view.nodes), "edges": len(view.edges),
                  "by_kind": dict(counts), "cells_total": len(all_cells), "cells_shown": len(keep),
                  "figures_without_series": figures_empty, "figures_about_other_cells": figures_elsewhere,
                  "possible_duplicate_cells": duplicate_pairs},
    }


# ── rendering ────────────────────────────────────────────────────────────────

def _wrap(text: str, width: int = 34) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return lines + ([line] if line else [])


def _html_label(node: dict) -> str:
    esc = lambda s: html.escape(s, quote=True)
    dark = node["kind"] == "paper"
    title_color = "#ffffff" if dark else "#111827"
    body_color = "#d1d5db" if dark else "#4b5563"
    rows = [f'<FONT POINT-SIZE="13" COLOR="{title_color}"><B>{esc(node["title"])}</B></FONT>']
    for line in node["lines"]:
        for piece in _wrap(line):
            rows.append(f'<FONT POINT-SIZE="10" COLOR="{body_color}">{esc(piece)}</FONT>')
    return "<" + "<BR/>".join(rows) + ">"


def to_dot(view: dict, rankdir: str = "LR") -> str:
    """Graphviz DOT; ranks follow the story Paper → source → series → cell → chemistry."""
    lines = [
        "digraph paper {",
        f'  graph [rankdir={rankdir}, nodesep=0.25, ranksep=0.55, splines=true, bgcolor="white", '
        f'fontname="Helvetica", pad=0.3];',
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", penwidth=1.2, margin="0.14,0.07"];',
        '  edge [fontname="Helvetica", fontsize=9, color="#9ca3af", fontcolor="#6b7280", arrowsize=0.6];',
    ]
    by_kind = defaultdict(list)
    for node in view["nodes"]:
        by_kind[node["kind"]].append(node)
    for kind in KIND_ORDER:
        if not by_kind.get(kind):
            continue
        fill, border = KIND_STYLE[kind]
        lines.append(f"  // {kind}")
        for node in by_kind[kind]:
            shape = ', shape=ellipse' if kind in ("chemical", "material") else ""
            lines.append(f'  {node["id"]} [label={_html_label(node)}, fillcolor="{fill}", '
                         f'color="{border}"{shape}, tooltip="{html.escape(node["iri"])}"];')
    # Shared hubs sit together at the far end.
    for kind in ("chemical", "material"):
        if by_kind.get(kind):
            lines.append("  { rank=same; " + " ".join(n["id"] for n in by_kind[kind]) + " }")
    for edge in view["edges"]:
        attrs = []
        if edge["label"]:
            attrs.append(f'label="{html.escape(edge["label"])}"')
        if edge["style"] == "duplicate":
            attrs += ['style=dashed', 'color="#dc2626"', 'fontcolor="#dc2626"', "dir=none", "constraint=false"]
        lines.append(f'  {edge["source"]} -> {edge["target"]}' + (f' [{", ".join(attrs)}]' if attrs else "") + ";")
    lines.append("}")
    return "\n".join(lines)


_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: light; font-family: -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif; }
  body { margin: 0; display: grid; grid-template-columns: 1fr 340px; grid-template-rows: auto 1fr;
         height: 100vh; color: #111827; background: #f8fafc; }
  header { grid-column: 1 / -1; display: flex; gap: 16px; align-items: baseline; flex-wrap: wrap;
           padding: 12px 18px; border-bottom: 1px solid #e5e7eb; background: #fff; }
  header h1 { font-size: 16px; margin: 0; font-weight: 600; }
  header .stats { font-size: 12px; color: #6b7280; }
  header .actions { margin-left: auto; display: flex; gap: 6px; }
  button { font: inherit; font-size: 12px; padding: 4px 10px; border: 1px solid #d1d5db; border-radius: 6px;
           background: #fff; cursor: pointer; }
  button:hover { background: #f3f4f6; }
  #canvas { overflow: hidden; position: relative; background: #fff; cursor: grab; }
  #canvas.dragging { cursor: grabbing; }
  #graph svg { position: absolute; top: 0; left: 0; transform-origin: 0 0; }
  #graph .node { cursor: pointer; }
  #graph .node.selected path, #graph .node.selected polygon, #graph .node.selected ellipse { stroke: #111827; stroke-width: 2.6; }
  aside { border-left: 1px solid #e5e7eb; background: #fff; overflow: auto; padding: 14px 16px; font-size: 13px; }
  aside h2 { font-size: 14px; margin: 0 0 4px; }
  aside .kind { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: #6b7280; }
  aside .iri { font-family: ui-monospace, Menlo, monospace; font-size: 11px; color: #6b7280; word-break: break-all; margin: 6px 0 10px; }
  aside dl { margin: 0; }
  aside dt { font-weight: 600; font-size: 12px; margin-top: 8px; color: #374151; }
  aside dd { margin: 2px 0 0; white-space: pre-wrap; word-break: break-word; color: #111827; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 12px; margin-top: 14px; font-size: 12px; color: #4b5563; }
  .legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 3px;
                         margin-right: 5px; vertical-align: -1px; background: var(--f); border: 1.5px solid var(--b); }
  .hint { color: #6b7280; font-size: 12px; }
  #error { padding: 24px; color: #b91c1c; }
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <span class="stats">__STATS__</span>
  <span class="actions">
    <button id="fit">Fit</button><button id="zin">+</button><button id="zout">−</button>
    <button id="svg">Download SVG</button><button id="dot">Download DOT</button>
  </span>
</header>
<div id="canvas"><div id="graph"></div></div>
<aside id="panel">
  <p class="hint">Click a node to see everything the graph holds for it. Drag to pan, scroll to zoom.</p>
  <p class="hint">Hidden from this view: per-point observations (counted on each series), value/unit nodes
  (folded into labels), provenance and duplicate/conflict links. A red dashed edge joins cells whose
  composition matches when letter case is ignored, which is usually an extraction duplicate.</p>
  <div class="legend">__LEGEND__</div>
</aside>
<script id="dot-src" type="text/plain">__DOT__</script>
<script id="nodes" type="application/json">__NODES__</script>
<script type="module">
const dotSrc = document.getElementById("dot-src").textContent;
const nodes = JSON.parse(document.getElementById("nodes").textContent);
const canvas = document.getElementById("canvas"), host = document.getElementById("graph");
const panel = document.getElementById("panel"), intro = panel.innerHTML;
let svg, scale = 1, tx = 0, ty = 0;
const apply = () => { svg.style.transform = `translate(${tx}px, ${ty}px) scale(${scale})`; };
function fit() {
  const w = svg.width.baseVal.value, h = svg.height.baseVal.value;
  const r = canvas.getBoundingClientRect();
  scale = Math.min(r.width / w, r.height / h) * 0.96;
  tx = (r.width - w * scale) / 2; ty = (r.height - h * scale) / 2; apply();
}
function zoom(f, cx, cy) {
  const r = canvas.getBoundingClientRect();
  cx = cx ?? r.width / 2; cy = cy ?? r.height / 2;
  tx = cx - (cx - tx) * f; ty = cy - (cy - ty) * f; scale *= f; apply();
}
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
function show(id) {
  const n = nodes[id]; if (!n) return;
  host.querySelectorAll(".node.selected").forEach(e => e.classList.remove("selected"));
  host.querySelector(`#node-${id}`)?.classList.add("selected");
  const rows = [...n.lines.map(l => ["", l]), ...Object.entries(n.details)];
  panel.innerHTML = `<div class="kind">${esc(n.kind)}</div><h2>${esc(n.title)}</h2>`
    + `<div class="iri">${esc(n.iri)}</div><dl>`
    + rows.map(([k, v]) => k ? `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>` : `<dd>${esc(v)}</dd>`).join("")
    + `</dl><p><button id="back">Back to legend</button></p>`;
  document.getElementById("back").onclick = () => { panel.innerHTML = intro;
    host.querySelectorAll(".node.selected").forEach(e => e.classList.remove("selected")); };
}
function download(name, text, type) {
  const a = Object.assign(document.createElement("a"),
    { href: URL.createObjectURL(new Blob([text], { type })), download: name });
  a.click(); URL.revokeObjectURL(a.href);
}
try {
  const { Graphviz } = await import("__GRAPHVIZ__");
  const gv = await Graphviz.load();
  host.innerHTML = gv.dot(dotSrc, "svg");
  svg = host.querySelector("svg");
  svg.querySelectorAll("g.node").forEach(g => {
    const id = g.querySelector("title")?.textContent;
    g.id = `node-${id}`; g.querySelector("title")?.remove();
    g.addEventListener("click", ev => { ev.stopPropagation(); show(id); });
  });
  fit();
  document.body.dataset.rendered = "1";
} catch (err) {
  host.innerHTML = `<div id="error">Could not load Graphviz (WASM) from the CDN: ${esc(err)}.<br>`
    + `Download the DOT and render it with <code>dot -Tsvg</code> instead.</div>`;
}
document.getElementById("fit").onclick = () => svg && fit();
document.getElementById("zin").onclick = () => svg && zoom(1.25);
document.getElementById("zout").onclick = () => svg && zoom(0.8);
document.getElementById("svg").onclick = () => svg && download("__STEM__.svg",
  new XMLSerializer().serializeToString(Object.assign(svg.cloneNode(true), { style: "" })), "image/svg+xml");
document.getElementById("dot").onclick = () => download("__STEM__.dot", dotSrc, "text/vnd.graphviz");
canvas.addEventListener("wheel", ev => { if (!svg) return; ev.preventDefault();
  const r = canvas.getBoundingClientRect(); zoom(ev.deltaY < 0 ? 1.1 : 0.9, ev.clientX - r.left, ev.clientY - r.top);
}, { passive: false });
let drag = null;
canvas.addEventListener("pointerdown", ev => { if (ev.target.closest(".node")) return;
  drag = { x: ev.clientX - tx, y: ev.clientY - ty }; canvas.classList.add("dragging"); });
window.addEventListener("pointermove", ev => { if (!drag) return; tx = ev.clientX - drag.x; ty = ev.clientY - drag.y; apply(); });
window.addEventListener("pointerup", () => { drag = null; canvas.classList.remove("dragging"); });
</script>
</body>
</html>
"""


def to_html(view: dict, title: str | None = None, stem: str = "paper_view") -> str:
    """Standalone page: Graphviz-WASM layout, click-to-inspect, SVG/DOT download."""
    stats = view["stats"]
    title = title or f"Knowledge graph · {view['paper']['doi']}"
    stats_text = (f"{stats['triples']:,} triples → {stats['nodes']} nodes, {stats['edges']} edges · "
                  f"{stats['cells_shown']}/{stats['cells_total']} cells")
    if stats["possible_duplicate_cells"]:
        stats_text += f" · {stats['possible_duplicate_cells']} possible duplicate cell pair(s)"
    legend = "".join(f'<span style="--f:{KIND_STYLE[k][0]};--b:{KIND_STYLE[k][1]}">{k}</span>'
                     for k in KIND_ORDER if stats["by_kind"].get(k))
    nodes = {n["id"]: {k: n[k] for k in ("kind", "title", "iri", "lines", "details")} for n in view["nodes"]}
    # Keep "</script>" out of the embedded blocks. JSON may escape every "</";
    # DOT must keep "</B>" etc. intact, and labels are already HTML-escaped.
    safe_json = lambda s: s.replace("</", "<\\/")
    safe_dot = lambda s: re.sub(r"</(script)", r"<\\/\1", s, flags=re.IGNORECASE)
    return (_HTML.replace("__TITLE__", html.escape(title))
            .replace("__STATS__", html.escape(stats_text))
            .replace("__LEGEND__", legend)
            .replace("__GRAPHVIZ__", GRAPHVIZ_WASM)
            .replace("__STEM__", re.sub(r"[^\w.-]+", "_", stem))
            .replace("__NODES__", safe_json(json.dumps(nodes, ensure_ascii=False)))
            .replace("__DOT__", safe_dot(to_dot(view))))


def resolve_paper_graph(spec, root: Path) -> Path:
    """A ``knowledge_graph.ttl`` path, a paper directory, or a DOI (``10.1002/advs.78925``)."""
    path = Path(spec)
    if path.is_file():
        return path
    if path.is_dir() and (path / "knowledge_graph.ttl").is_file():
        return path / "knowledge_graph.ttl"
    folder = str(spec).strip().removeprefix("https://doi.org/").replace("/", "_")
    matches = sorted(root.glob(f"*_LMB_image/{folder}/knowledge_graph.ttl"))
    if not matches:  # a paper of which only the SI could be extracted
        from .corpus import find_paper_graphs
        matches = [p for p in find_paper_graphs(root) if len(p.parents) > 2
                   and p.parents[2].name.rsplit("--", 1)[0] == folder]
    if not matches:
        raise FileNotFoundError(f"no knowledge_graph.ttl for {spec!r} under {root}/*_LMB_image/; "
                                "build it first with build_knowledge_graph.py")
    return matches[0]


def write_paper_view(graph: Graph, out, cells=None, max_cells=None) -> dict:
    """Write ``.html``, ``.dot`` or ``.json`` (chosen by suffix); returns the view's stats."""
    out = Path(out)
    view = paper_view(graph, cells=cells, max_cells=max_cells)
    out.parent.mkdir(parents=True, exist_ok=True)
    suffix = out.suffix.lower()
    if suffix == ".dot":
        out.write_text(to_dot(view), encoding="utf-8")
    elif suffix == ".json":
        out.write_text(json.dumps(view, indent=2, ensure_ascii=False), encoding="utf-8")
    elif suffix in (".html", ".htm"):
        out.write_text(to_html(view, stem=out.stem), encoding="utf-8")
    else:
        raise ValueError(f"--out must end in .html, .dot or .json, not {out.name!r}")
    return {**view["stats"], "path": str(out)}
