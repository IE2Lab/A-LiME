"""Class-group chord diagrams for A-LiME RDF instance graphs."""
from __future__ import annotations

import csv
from collections import Counter
from math import cos, degrees, pi, sin
from pathlib import Path

from rdflib import RDF, URIRef

from .ontology import ALIME, VOCAB

# Circular order, stable colors and the classes folded into each sector.
GROUPS = {
    "Observations": ("#ed815a", "Observation"),
    "Papers": ("#e1ac47", "Paper Figure Panel Table"),
    "Cells": ("#8fbe57", "Cell"),
    "Components": ("#41ac8c", "CellComponent Anode Cathode Binder Separator CurrentCollector "
                   "CounterOrReferenceElectrode Interlayer OtherComponent Electrolyte "
                   "ElectrolyteComponent Solvent Salt Additive Filler"),
    "Substances": ("#299498", "Chemical Material"),
    "Quantities": ("#56b5da", "Quantity"),
    "Test setup": ("#5786cc", "TestProtocol CellDesign"),
    "Results": ("#9185cb", "Measurement DataSeries DataPoint"),
    "Concepts": ("#cf75a3", "skos:Concept"),
}


def count_links(types, edges):
    """Count distinct unordered resource pairs, even with multiple RDF predicates."""
    lookup = {str(ALIME[c]): name for name, (_, classes) in GROUPS.items()
              for c in classes.split() if ':' not in c}
    groups = {}
    for node, kind in types:
        if kind in lookup:
            groups.setdefault(node, set()).add(lookup[kind])
    # A resource can have multiple types. Resolve ties by the fixed sector order.
    rank = {name: i for i, name in enumerate(GROUPS)}
    labels = {node: min(names, key=rank.get) for node, names in groups.items()}
    # Per-paper files reference vocabulary IRIs even when the ontology is absent.
    vocab = str(VOCAB)
    seen = set()
    counts = Counter()
    for s, o in edges:
        a = labels.get(s)
        b = "Concepts" if o.startswith(vocab) else labels.get(o)
        if not a or not b or a == b:
            continue
        pair = (s, o) if s < o else (o, s)
        if pair not in seen:
            seen.add(pair)
            counts[tuple(sorted((a, b), key=rank.get))] += 1
    return counts


def graph_links(graph):
    return count_links(
        ((str(s), str(t)) for s, t in graph.subject_objects(RDF.type)),
        ((str(s), str(o)) for s, p, o in graph
         if isinstance(o, URIRef) and str(p).startswith(str(ALIME))),
    )


def turtle_links(path):
    """Use two streaming passes when the optional Oxigraph parser is installed."""
    try:
        import pyoxigraph as ox
    except ImportError:
        from rdflib import Graph
        return graph_links(Graph().parse(str(path), format="turtle"))

    def triples():
        return ox.parse(path=str(path), format=ox.RdfFormat.TURTLE)

    rdf_type = ox.NamedNode(str(RDF.type))
    ns = str(ALIME)
    return count_links(
        ((q.subject.value, q.object.value) for q in triples() if q.predicate == rdf_type),
        ((q.subject.value, q.object.value) for q in triples()
         if isinstance(q.object, ox.NamedNode) and q.predicate.value.startswith(ns)),
    )


def draw(counts, out, title):
    """Allocate equal angular width at both ends of each ribbon."""
    import matplotlib as mpl
    from matplotlib.figure import Figure
    from matplotlib.patches import PathPatch, Wedge
    from matplotlib.path import Path as Curve

    degree = Counter()
    for (a, b), n in counts.items():
        degree[a] += n
        degree[b] += n
    names = [k for k in GROUPS if degree[k]]
    gap = 0.055
    scale = (2 * pi - gap * len(names)) / sum(degree.values())
    fig = Figure(figsize=(8, 8.4), facecolor="white")
    ax = fig.add_axes([0, 0, 1, 1], aspect="equal", xlim=(-1.39, 1.39), ylim=(-1.50, 1.42))
    ax.set_axis_off()
    ink = "#1c3042"
    ax.text(0, 1.30, title, ha="center", va="center", fontsize=16, weight="bold", color=ink)
    ax.text(0, -1.42, f"{sum(counts.values()):,} distinct links between groups",
            ha="center", va="center", fontsize=12, color=ink)

    def xy(t, r=1):
        return r*cos(t), r*sin(t)

    ends = {}
    cursor = 1.13
    for i, name in enumerate(names):
        start = cursor
        # Reverse cyclic order avoids crossings between ribbons sharing a sector.
        for step in range(1, len(names)):
            other = names[i-step]
            n = counts.get((name, other), 0) + counts.get((other, name), 0)
            if n:
                ends[name, other] = cursor, cursor - n*scale
                cursor -= n*scale
        ax.add_patch(Wedge((0, 0), 1, degrees(cursor), degrees(start), width=.094,
                           facecolor=GROUPS[name][0], edgecolor="white", lw=.65))
        mid = (cursor+start)/2
        if start-cursor < .32:
            left = cos(mid) < 0
            angle = degrees(mid) + (180 if left else 0)
            ax.text(*xy(mid, 1.026), name, ha="right" if left else "left",
                    va="center", rotation=angle, rotation_mode="anchor", color=ink, fontsize=11)
        else:
            angle = (degrees(mid) % 180) - 90
            ax.text(*xy(mid, 1.066), name, ha="center", va="center", rotation=angle,
                    color=ink, fontsize=12)
        cursor -= gap

    def arc(start, end):
        # Approximate the rim to subpixel accuracy, including very wide ribbons.
        steps = int(abs(end-start)*55)+1
        return [xy(start+(end-start)*j/steps, .889) for j in range(steps+1)]

    for a, b in sorted(counts, key=lambda pair: -counts[pair]):
        u, v = ends[a, b]
        w, z = ends[b, a]
        first, second = arc(u, v), arc(w, z)
        points = first + [xy(v, .39), xy(w, .39)] + second + [xy(z, .39), xy(u, .39), first[0]]
        codes = ([Curve.MOVETO] + [Curve.LINETO]*(len(first)-1) + [Curve.CURVE4]*3
                 + [Curve.LINETO]*(len(second)-1) + [Curve.CURVE4]*3)
        color = GROUPS[min((a, b), key=degree.get)][0]
        ax.add_patch(PathPatch(Curve(points, codes), facecolor=color, alpha=.56, lw=0))
    with mpl.rc_context({"svg.fonttype": "none", "pdf.fonttype": 42}):
        fig.savefig(out, dpi=300)


def write_chord(counts, out, title):
    out = Path(out)
    if not counts:
        raise ValueError("No links between supported A-LiME groups in this graph.")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".csv":
        with out.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["group_a", "group_b", "distinct_pairs"])
            for (a, b), n in sorted(counts.items()):
                writer.writerow([a, b, n])
    elif out.suffix.lower() in {".pdf", ".svg", ".png"}:
        draw(counts, out, title)
    else:
        raise ValueError("Choose .pdf, .svg, .png or .csv for the chord diagram.")
