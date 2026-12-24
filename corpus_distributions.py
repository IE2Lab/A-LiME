"""Plot comparable figures of merit from the extracted corpus, offline.

    python corpus_distributions.py
    python corpus_distributions.py --plot bar+swarm --properties areal_capacity capacity_retention
    python corpus_distributions.py --group-by chemistry --level paper --format svg pdf
    python corpus_distributions.py --chemistries lithium-ion sodium-ion zinc-metal
    python corpus_distributions.py --group-by cation --properties ionic_conductivity viscosity --ions Li Na Zn
    python corpus_distributions.py --recipe volume_ratio weight_ratio molarity molality
    python corpus_distributions.py --conditions temperature current_density C_rate n_p_ratio
    python corpus_distributions.py path/to/extracted_data.json --plot violin

By default each measurement, categorical bar or numeric curve (median y)
contributes once. Use --level point for every y or --level paper for one
median of these records per DOI, property and group. Repeated reports across
figures, tables and text need not be independent experiments.
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import astuple, dataclass, fields
from itertools import chain
from pathlib import Path
from statistics import median

import numpy as np

import corpus_stats as cs
from libs.figure.property_names import normalize_property_fom
from libs.figure.property_units import CANONICAL_UNITS, canonical_measurement, normalize_property_unit
from libs.records.distribution_fields import (
    CONDITION_ALIASES, CONDITION_UNITS, RECIPE_ALIASES, RECIPE_UNITS, TITLES,
    can_inherit_cell, condition_readings, ingredients, recipe_readings,
)
from libs.records.validate import PLAUSIBLE_RANGES

DEFAULTS = ("ionic_conductivity", "viscosity", "specific_capacity", "coulombic_efficiency")
UNITS = {**CANONICAL_UNITS, "solubility": "mole fraction", "capacity": "mAh"}
EXTRA_UNITS = {**RECIPE_UNITS, **CONDITION_UNITS}
# Resolve a generic "capacity" by its physical dimension only.
CAPACITY = {"mAh/g": "specific_capacity", "Ah/g": "specific_capacity",
            "mAh/cm2": "areal_capacity", "mAh/cm3": "volumetric_capacity"}
TRANSFORMED = re.compile(r"(?<![a-z])(?:log|ln)(?![a-z])", re.I)
BOUND = re.compile(r"^\s*[<>≤≥⩽⩾]")
COLORS = ("#2175A5", "#C15C22", "#008370", "#815698", "#A47A13", "#637383")
ION_GROUPS = ("cation", "anion")


@dataclass(frozen=True)
class Value:
    property_fom: str
    group: str
    value: float
    unit: str
    doi: str
    origin: str
    source: str
    block: str
    record_index: int | None
    value_index: int | None
    n_raw: int
    field_path: str = ""
    component: str = ""
    extracted_value: object = None
    extracted_unit: str | None = None
    field_source: str = ""


def number(raw):
    if isinstance(raw, bool) or not isinstance(raw, (float, int, str)):
        return None
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def series_data(block, series):
    """Read the selected y axis, including series overrides, legacy VLM and OCR layouts."""
    panel = (block.get("panels") or {}).get(series.get("panel")) or block.get("axes") or {}
    axis = "y2" if series.get("y_axis") == "right" else "y"
    ocr = block.get("y_axis") if isinstance(block.get("y_axis"), dict) else {}
    label = panel.get(axis + "_label") or ocr.get("label")
    unit = series.get("y_unit") or panel.get(axis + "_unit") or ocr.get("unit")
    props = series.get("property_fom")
    if not props:
        props = panel.get("property_fom" if axis == "y" else "y2_property_fom")
    category = (series.get("x_quantity") or panel.get("x_quantity")) == "category"
    points = series.get("data_points") or series.get("points") or []
    return props, label, unit, category, points


def salt_group(group_by, row, block, doi):
    """Classify the electrolyte salts, without inferring a carrier from the cell."""
    salts, _ = ingredients(row, block, "salts")
    classify = cs.salt_cation if group_by == "cation" else cs.classify_salt
    labels = set()
    for salt in salts or []:
        if isinstance(salt, str):
            salt = {"name": salt}
        if not isinstance(salt, dict):
            return "Unresolved"
        label = classify(salt.get("name"), salt.get("SMILES"), doi)
        if (label in {cs.UNRESOLVED, cs.UNSPECIFIED, "None (neutral)", "Neutral (not a salt)",
                      "Other", "Organic cation"} or label.startswith("Solid electrolyte")):
            return "Unresolved"
        labels.add(label)
    if len(labels) > 1:
        return "Multiple"
    return next(iter(labels), "Unspecified")


def group_name(group_by, origin, source, row, block, doi=None):
    if group_by in ION_GROUPS:
        return salt_group(group_by, row, block, doi)
    if group_by == "chemistry":
        names = row.get("battery_chemistry")
        if not names and can_inherit_cell(row):
            names = (block.get("shared") or {}).get("battery_chemistry")
        if isinstance(names, str):
            names = [names]
        labels = sorted({s.strip() for s in names or [] if isinstance(s, str) and s.strip()})
        if len(labels) > 1:
            return "Multiple"
        return labels[0] if labels else "Unspecified"
    return {"origin": origin.title(), "source": source.title(), "none": "All"}[group_by]


def read_value(point, prop, unit, figure, include_flagged):
    if isinstance(point, (list, tuple)) and len(point) >= 2:
        point = {"y": point[1]}
    if not isinstance(point, dict):
        return None, "invalid point"
    if BOUND.match(str(point.get("value_as_stated"))):
        return None, "inequality"
    raw = number(point.get("y" if figure else "value"))
    field = "canonical_y" if figure else "canonical_value"
    # A stored conversion can incorporate extra information, e.g. solubility
    # converted using composition. Only accept the expected canonical unit.
    y = number(point.get(field)) if point.get("canonical_unit") == UNITS[prop] else None
    if y is None:
        if raw is None:
            return None, "invalid value"
        if prop == "capacity":
            factor = {"Ah": 1000, "mAh": 1}.get(normalize_property_unit(unit))
            y = raw * factor if factor else None
        elif unit or UNITS[prop] == "":
            y, _ = canonical_measurement(prop, raw, unit)
    if y is None or not math.isfinite(y):
        return None, "missing or incompatible unit"
    lo, hi = PLAUSIBLE_RANGES.get(prop, (-math.inf, math.inf))
    if not include_flagged and not lo <= y <= hi:
        return None, "outside plausibility range"
    return y, None


def batches(kind, block, row):
    """One series or one scalar measurement per batch. Preserve original indices."""
    if kind == "figure":
        yield None, series_data(block, row)
    else:
        for j, m in enumerate(row.get("measurements") or []):
            if isinstance(m, dict):
                yield j, (m.get("property_fom"), m.get("property_as_stated"), m.get("unit"), True, [m])


def records(papers, origin, exclude_cited):
    for paper in papers:
        for kind, blocks in paper["units"].items():
            if origin and origin != kind:
                continue
            for key, block in blocks.items():
                source = paper["unit_kinds"][kind][key]
                for i, row in enumerate(cs._unit_items(kind, block)):
                    if isinstance(row, dict) and not (exclude_cited and row.get("is_this_work") is False):
                        yield paper["doi"], kind, source, key, block, i, row


def collect(papers, properties, *, level="record", group_by="origin", origin=None,
            exclude_cited=False, include_flagged=False, chemistries=None, ions=None):
    """Return observations and an audit of rejected raw values before aggregation."""
    values, excluded = [], Counter()
    chemistries = {s.casefold() for s in chemistries or []}
    selected = chemistries if group_by == "chemistry" else {s.casefold() for s in ions or []}
    extra = set(properties).intersection(EXTRA_UNITS)
    foms = set(properties).intersection(UNITS)
    for doi, kind, source, key, block, i, row in records(papers, origin, exclude_cited):
        if chemistries and group_by != "chemistry":
            chemistry = group_name("chemistry", kind, source, row, block)
            if chemistry.casefold() not in chemistries:
                continue
        group = group_name(group_by, kind, source, row, block, doi)
        missing = group.casefold() in {"other", "unspecified", "multiple", "unresolved", "unknown"}
        if selected and not missing and group.casefold() not in selected:
            continue
        if extra:
            for reading in chain(recipe_readings(row, block, extra), condition_readings(row, block, extra)):
                reason = reading.reason or (f"{group.lower()} {group_by}" if missing else "")
                if reason:
                    excluded[doi, kind, key, i, reading.prop, str(reading.unit or ""), reason] += 1
                    continue
                values.append(Value(reading.prop, group, reading.value, EXTRA_UNITS[reading.prop],
                                    doi, kind, source, key, i, None, 1, reading.path, reading.component,
                                    reading.raw, reading.unit, reading.source))
        if not foms:
            continue
        for j, (raw_prop, label, unit, categorical, points) in batches(kind, block, row):
            # Allow caret exponents such as cm^-1 without removing scale factors.
            if isinstance(unit, str):
                unit = re.sub(r"(?<=[a-zA-Z])\^(?=[−-]?\d)", "", unit)
            props, _ = normalize_property_fom(raw_prop, label, unit)
            if props == ["capacity"]:
                props = [CAPACITY.get(normalize_property_unit(unit), "capacity")]
            if not any(p in foms for p in props):
                continue
            audit = (doi, kind, key, i, "+".join(props), unit)
            if missing:
                excluded[audit + (f"{group.lower()} {group_by}",)] += len(points)
                continue
            if len(props) != 1 or TRANSFORMED.search(str(label)) or TRANSFORMED.search(str(unit)):
                reason = "ambiguous property" if len(props) != 1 else "transformed axis or property"
                excluded[audit + (reason,)] += len(points)
                continue
            prop = props[0]
            curve = kind == "figure" and not categorical and level != "point"
            ys = []
            for k, point in enumerate(points):
                y, reason = read_value(point, prop, unit, kind == "figure", include_flagged)
                if reason:
                    excluded[audit + (reason,)] += 1
                elif curve:
                    ys.append(y)
                else:
                    index = k if kind == "figure" else j
                    values.append(Value(prop, group, y, UNITS[prop], doi, kind, source, key, i, index, 1))
            if ys:
                values.append(Value(prop, group, median(ys), UNITS[prop], doi, kind, source,
                                    key, i, None, len(ys)))
    return values, excluded


def aggregate(values, group_by, level, selected=None):
    if level == "paper":
        by_doi = defaultdict(list)
        for v in values:
            by_doi[v.property_fom, v.group, v.doi].append(v)
        values = [Value(prop, group, median(v.value for v in rows), rows[0].unit, doi,
                        "", "", "", None, None, sum(v.n_raw for v in rows))
                  for (prop, group, doi), rows in by_doi.items()]
    present = {v.group for v in values}
    if selected:
        available = {g.casefold(): g for g in present}
        selected = dict.fromkeys(g.casefold() for g in selected)
        order = [available[g] for g in selected if g in available]
        for g in selected:
            if g not in available:
                print(f"No comparable data for {group_by} '{g}'.", file=sys.stderr)
    elif group_by in ("chemistry", *ION_GROUPS):
        counts = Counter(v.group for v in values)
        order = sorted(present, key=lambda g: (-counts[g], g))
    else:
        order = ["Figure", "Table", "Text", "Main", "Supplementary", "All"]
    return values, [g for g in order if g in present]


def swarm_positions(y, width, height):
    """Pack dots in display points, preserving every y including ties."""
    # Place each dot as close as possible to the centre, tangential to
    # neighbours within one diameter. In saturated rows reuse the
    # oldest occupied position. Limit the active set for very large point clouds.
    size = max(1.2, min(3.6, 39 / math.sqrt(len(y))))
    limit = max(0, (width - size) / 2)
    xs = np.empty(len(y))
    recent = []
    for i in np.argsort(y, kind="stable"):
        pos = y[i] * height
        recent = [(x, py) for x, py in recent if pos - py < size]
        intervals = []
        for x, py in recent:
            radius = math.sqrt(max(0, size**2 - (pos - py)**2))
            intervals.append((x - radius, x + radius))
        left = right = 0.0
        for a, b in sorted(intervals):
            if a < right < b:
                right = b
        for a, b in sorted(intervals, key=lambda pair: -pair[1]):
            if a < left < b:
                left = a
        x = left if abs(left) < right else right
        if abs(x) > limit:
            # All lanes occupied. Recycle the oldest position, keeping
            # exact duplicates spread over the available horizontal span.
            x = recent.pop(0)[0]
        recent.append((x, pos))
        xs[i] = x
    return xs, size


def draw_group(ax, x, data, color, layers, log):
    from scipy.stats import gaussian_kde

    q1, mid, q3 = np.percentile(data, [25, 50, 75])
    split = "violin" in layers and len(layers) > 1
    z = np.log10(data) if log else data
    if "violin" in layers:
        if len(z) >= 3 and np.ptp(z) > 0:
            grid = np.linspace(z.min(), z.max(), 256)
            density = gaussian_kde(z)(grid)
            half = density / density.max() * 0.36
            ax.fill_betweenx(10**grid if log else grid, x - half, x if split else x + half,
                             facecolor=color + "48", edgecolor=color, linewidth=0.75)
        elif "swarm" not in layers:
            ax.scatter(np.full(len(z), x), data, color=color, s=10)
    if "bar" in layers:
        ax.bar(x + (0.17 if split else 0), mid, width=0.34 if split else 0.56,
               facecolor=color + "55", edgecolor=color, linewidth=0.75)
    if "swarm" in layers:
        low, high = np.log10(ax.get_ylim()) if log else ax.get_ylim()
        pts = 72 / ax.figure.dpi
        slot = ax.bbox.width * pts / np.ptp(ax.get_xlim())
        dx, size = swarm_positions((z - low) / (high - low), slot * (0.34 if split else 0.76),
                                   ax.bbox.height * pts)
        ax.scatter(x + (0.23 if split else 0) + dx / slot, data, s=(size * 0.91)**2,
                   color=color, alpha=0.72, linewidths=0, zorder=2, rasterized=len(data) > 2000)
    ax.plot([x, x], [q1, q3], color="#172732", lw=2.2, solid_capstyle="round", zorder=3)
    ax.scatter(x, mid, s=12, facecolor="white", edgecolor="#172732", linewidth=0.9, zorder=4)
    return q1, mid, q3


def unit_label(unit):
    return {"v:v": "Parts by volume", "w:w": "Parts by weight", "mol:mol": "Parts by mole",
            "M": "mol L⁻¹", "m": "mol kg⁻¹", "mg/cm2": "mg cm⁻²", "mA/g": "mA g⁻¹",
            "µL/cm2": "µL cm⁻²", "g/Ah": "g Ah⁻¹", "µL/mAh": "µL mAh⁻¹", "µL/mg": "µL mg⁻¹",
            "S/cm": "S cm⁻¹", "mPa.s": "mPa s", "mAh/g": "mAh g⁻¹", "mAh/cm2": "mAh cm⁻²",
            "mAh/cm3": "mAh cm⁻³", "cm2/s": "cm² s⁻¹", "ohm": "Ω", "mA/cm2": "mA cm⁻²",
            "Wh/kg": "Wh kg⁻¹", "W/kg": "W kg⁻¹"}.get(unit, unit)


def set_scale(ax, data, scale, layers):
    from matplotlib.ticker import MaxNLocator, NullLocator, ScalarFormatter

    lo, hi = min(d.min() for d in data), max(d.max() for d in data)
    log = scale == "log" or (scale == "auto" and "bar" not in layers and lo > 0 and hi / lo >= 100)
    if log:
        ax.set_yscale("log")
        ax.yaxis.set_minor_locator(NullLocator())
        pad = 10**max(0.08, 0.06 * (math.log10(hi) - math.log10(lo)))
        ax.set_ylim(lo / pad, hi * pad)
        # A forced log scale can span less than a decade with no major tick.
        if hi / lo < 10:
            ticks = MaxNLocator(nbins=4).tick_values(lo / pad, hi * pad)
            ax.set_yticks([t for t in ticks if lo / pad <= t <= hi * pad])
            ax.yaxis.set_major_formatter(ScalarFormatter(useOffset=False))
    else:
        if "bar" in layers:
            lo, hi = min(lo, 0), max(hi, 0)
        pad = (hi - lo or abs(hi) or 1) * 0.07
        ax.set_ylim(0 if "bar" in layers and lo == 0 and hi else lo - pad,
                    0 if "bar" in layers and hi == 0 and lo else hi + pad)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, min_n_ticks=3))
    return log


def plot(grouped, groups, props, layers, scale, level, group_by, output, formats):
    import matplotlib as mpl
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D

    summary = []
    cols = min(2, len(props))
    rows = math.ceil(len(props) / cols)
    angled = group_by in ("chemistry", "anion")
    ion_label = {"cation": "Electrolyte salt cation", "anion": "Electrolyte salt anion family"}.get(group_by)
    width = 183 if cols == 2 else 89
    height = rows * ((82 if angled else 73) + (5 if ion_label else 0)) + 7
    style = {"font.family": "DejaVu Sans", "font.size": 7, "pdf.fonttype": 42, "svg.fonttype": "none",
             "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6,
             "axes.edgecolor": "#293946", "text.color": "#172732", "axes.labelcolor": "#172732",
             "xtick.color": "#293946", "ytick.color": "#293946", "xtick.major.size": 0,
             "ytick.major.width": 0.55, "ytick.major.size": 2.5, "axes.unicode_minus": True}
    with mpl.rc_context(style):
        fig = Figure(figsize=(width / 25.4, height / 25.4))
        fig.subplots_adjust(left=16 / width, right=1 - 4 / width, top=1 - 10 / height,
                            bottom=((29 if angled else 19) + (5 if ion_label else 0)) / height,
                            wspace=0.32, hspace=(0.60 if angled else 0.40) + (0.1 if ion_label else 0))
        for idx, prop in enumerate(props):
            ax = fig.add_subplot(rows, cols, idx + 1)
            active = [g for g in groups if grouped[prop, g]]
            data = [np.array([v.value for v in grouped[prop, g]]) for g in active]
            log = set_scale(ax, data, scale, layers)
            ax.set_xlim(-0.5, len(active) - 0.5)
            ax.set_axisbelow(True)
            ax.grid(axis="y", color="#DFE5E9", linewidth=0.45)
            title = TITLES.get(prop, prop.replace("_", " ").capitalize())
            ax.set_title(title, loc="left", fontsize=8.5, weight="bold", pad=7)
            ax.yaxis.set_offset_position("right")
            if len(props) > 1:
                ax.text(-0.19, 1.05, chr(97 + idx), transform=ax.transAxes, weight="bold", fontsize=10)
            unit = grouped[prop, active[0]][0].unit
            ax.set_ylabel(unit_label(unit), labelpad=3, rotation=0 if unit == "%" else 90)
            labels = []
            for x, (g, d) in enumerate(zip(active, data)):
                q1, mid, q3 = draw_group(ax, x, d, COLORS[groups.index(g)], layers, log)
                label = {"Oxalatoborate (BOB/DFOB)": "BOB/DFOB",
                         "Difluorophosphate (PO2F2)": "PO₂F₂", "Triflate (OTf)": "OTf"}.get(g, g)
                labels.append(f"{label}\nn = {len(d):,}")
                records = grouped[prop, g]
                summary.append((prop, unit, g, level, len(d), len({v.doi for v in records}),
                                sum(v.n_raw for v in records), q1, mid, q3, ax.get_yscale()))
            ax.set_xticks(range(len(active)), labels, rotation=45 if angled else 0,
                          ha="right" if angled else "center")
            if ion_label:
                ax.set_xlabel(ion_label)
        note = {"record": "observations" if any(p in EXTRA_UNITS for p in props) else "records",
                "point": "values", "paper": "papers"}[level]
        handles = [Line2D([], [], color="#172732", marker="o", markerfacecolor="white",
                          markersize=3.5, linestyle="none"),
                   Line2D([], [], color="#172732", linewidth=2.2),
                   Line2D([], [], color="#172732", marker="$n$", markersize=5, linestyle="none")]
        fig.legend(handles, ["Median", "Interquartile range", f"Number of {note}"],
                   loc="lower center", bbox_to_anchor=(0.5, 1.5 / height), frameon=False,
                   handlelength=1, handletextpad=0.45, columnspacing=1.5, ncol=3, fontsize=6.5)
        for fmt in formats:
            fig.savefig(output.with_suffix(f".{fmt}"), dpi=600, facecolor="white")
    return summary


def write_csv(path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        writer.writerows(rows)


def expand_fields(names, units, aliases):
    if names is None:
        return []
    return [prop for name in (names or units) for prop in aliases.get(name, (name,))]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="extracted_data.json files (default: main articles and SI)")
    parser.add_argument("--out", type=Path, default=Path("reports/corpus_distributions"))
    parser.add_argument("--properties", nargs="+", choices=sorted(UNITS), metavar="FOM",
                        help=f"one panel per property, default: {' '.join(DEFAULTS)}")
    parser.add_argument("--recipe", nargs="*", type=str.lower, metavar="FIELD",
                        choices=sorted(RECIPE_UNITS.keys() | RECIPE_ALIASES.keys()),
                        help="reported recipe amounts, e.g. molarity molality additive_amount (no names: all)")
    parser.add_argument("--conditions", nargs="*", type=str.lower, metavar="FIELD",
                        choices=sorted(CONDITION_UNITS.keys() | CONDITION_ALIASES.keys()),
                        help="reported settings, e.g. temperature current_density C_rate n_p_ratio (no names: all)")
    parser.add_argument("--list-properties", action="store_true", help="print supported fields and units")
    parser.add_argument("--plot", default="violin+swarm", help="violin, bar, swarm or any + combination")
    parser.add_argument("--group-by", choices=("origin", "source", "chemistry", "ion", *ION_GROUPS, "none"),
                        help="default: origin. ion is an alias for electrolyte salt cation")
    parser.add_argument("--chemistries", nargs="+", metavar="NAME",
                        help="select battery chemistries in order, e.g. lithium-metal sodium-ion")
    parser.add_argument("--ions", nargs="+", metavar="ION",
                        help="select salt cations (Li Na Zn) or --group-by anion families (FSI TFSI)")
    parser.add_argument("--list-groups", action="store_true",
                        help="list group counts by property for this selection without writing plots")
    parser.add_argument("--level", choices=("record", "point", "paper"), default="record")
    parser.add_argument("--origin", choices=cs.ORIGINS, help="restrict to one extraction type")
    parser.add_argument("--exclude-cited", action="store_true", help="skip rows marked as citing other work")
    parser.add_argument("--include-flagged", action="store_true", help="retain values outside plausibility ranges")
    parser.add_argument("--scale", choices=("auto", "linear", "log"), default="auto",
                        help="auto uses log for positive ranges spanning at least two decades, except bars")
    parser.add_argument("--format", nargs="+", choices=("pdf", "svg", "png"), default=["pdf", "png"])
    args = parser.parse_args(argv)
    if args.list_properties:
        for flag, units, aliases in (("--properties", UNITS, {}), ("--recipe", RECIPE_UNITS, RECIPE_ALIASES),
                                     ("--conditions", CONDITION_UNITS, CONDITION_ALIASES)):
            print(flag)
            for prop, unit in sorted(units.items()):
                print(prop, unit or "dimensionless", sep="\t")
            for name, targets in aliases.items():
                if name not in units:
                    print(name, ", ".join(targets), sep="\t")
        return 0
    requested = list(args.properties or [])
    requested.extend(expand_fields(args.recipe, RECIPE_UNITS, RECIPE_ALIASES))
    requested.extend(expand_fields(args.conditions, CONDITION_UNITS, CONDITION_ALIASES))
    args.properties = list(dict.fromkeys(requested or DEFAULTS))
    layers = set(args.plot.split("+"))
    if not layers <= {"violin", "bar", "swarm"}:
        parser.error("--plot accepts violin, bar, swarm or a + combination")
    if "bar" in layers and args.scale == "log":
        parser.error("bars require a linear scale for their zero baseline")
    if not args.group_by:
        args.group_by = "cation" if args.ions else "chemistry" if args.chemistries else "origin"
    if args.group_by == "ion":
        args.group_by = "cation"
    if args.ions and args.group_by not in ION_GROUPS:
        parser.error("--ions requires grouping by cation or anion")
    paths = args.files or cs.discover_paths(benchmark_run=None)
    papers = cs.load_papers(paths, cs.db_status()[1], include_benchmarks=False)
    if not papers:
        print("No readable main or supplementary extractions found.", file=sys.stderr)
        return 1
    values, excluded = collect(papers, args.properties, level=args.level, group_by=args.group_by,
                               origin=args.origin, exclude_cited=args.exclude_cited,
                               include_flagged=args.include_flagged, chemistries=args.chemistries, ions=args.ions)
    selected = args.chemistries if args.group_by == "chemistry" else args.ions
    values, groups = aggregate(values, args.group_by, args.level, selected)
    if args.list_groups:
        counts = Counter((v.group, v.property_fom) for v in values)
        print(args.group_by, *args.properties, sep="\t")
        for group in groups:
            print(group, *(counts[group, p] for p in args.properties), sep="\t")
        return 0 if groups else 1
    if args.scale == "log" and any(v.value <= 0 for v in values):
        parser.error("log scale requires positive values throughout; use --scale auto or linear")
    present = {v.property_fom for v in values}
    props = [p for p in dict.fromkeys(args.properties) if p in present]
    for prop in sorted(set(args.properties) - present):
        print(f"No comparable data for {prop}.", file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "exclusions.csv",
              ("doi", "origin", "block", "record_index", "property_fom", "unit", "reason", "n_raw"),
              ((*k, n) for k, n in excluded.items()))
    if not props:
        print(f"No observations to plot. See {args.out / 'exclusions.csv'}.", file=sys.stderr)
        return 1
    grouped = defaultdict(list)
    for v in values:
        grouped[v.property_fom, v.group].append(v)
    summary = []
    page = 0
    for offset in range(0, len(groups), len(COLORS)):
        batch = groups[offset:offset + len(COLORS)]
        available = [p for p in props if any(grouped[p, g] for g in batch)]
        for start in range(0, len(available), 4):
            page += 1
            name = "distributions" if page == 1 else f"distributions_{page}"
            summary.extend(plot(grouped, batch, available[start:start + 4], layers, args.scale,
                                args.level, args.group_by, args.out / name, args.format))
    write_csv(args.out / "values.csv", [f.name for f in fields(Value)], map(astuple, values))
    write_csv(args.out / "summary.csv",
              ("property_fom", "unit", "group", "level", "n", "papers", "n_raw", "q1", "median", "q3", "scale"),
              summary)
    print(f"Wrote {page} figure(s) and {len(values):,} observations to {args.out} "
          f"({sum(excluded.values()):,} raw values excluded; see exclusions.csv).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
