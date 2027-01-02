"""Read crystallographic models without replacing fractional occupancies."""

from collections import Counter
from io import StringIO
import math

import gemmi
import numpy as np
import spglib
from ase.geometry import cell_to_cellpar
from ase.io.vasp import read_vasp_configuration

MAX_SITES = 10000
SYMPREC = 0.001  # angstrom


def _model(lattice, sites, reported=None):
    matrix = np.asarray(lattice, dtype=float)
    if not np.isfinite(matrix).all() or abs(np.linalg.det(matrix)) < 1e-8:
        raise ValueError("Invalid lattice")
    if not 0 < len(sites) <= MAX_SITES:
        raise ValueError("Empty or oversized cell")
    composition = Counter()
    types = {}
    numbers = []
    for site in sites:
        occ = site["occupancies"]
        if (not all(math.isfinite(n) and 0 < n <= 1 for n in occ.values())
                or sum(occ.values()) > 1.000001):
            raise ValueError("Invalid occupancy")
        composition.update(occ)
        # A distinct mixture is a distinct atom type for symmetry detection.
        species = tuple(sorted(occ.items()))
        numbers.append(types.setdefault(species, len(types) + 1))
    positions = [s["fractional"] for s in sites]
    if not np.isfinite(positions).all():
        raise ValueError("Invalid fractional coordinate")
    ds = spglib.get_symmetry_dataset((matrix, positions, numbers), symprec=SYMPREC)
    if ds is None:
        raise ValueError("Could not resolve symmetry or overlapping sites")
    for site, letter in zip(sites, ds.wyckoffs):
        site["wyckoff_letter"] = letter
    parameters = cell_to_cellpar(matrix)
    return {"lattice_vectors_angstrom": matrix.tolist(), "sites": sites,
            "cell_lengths_angstrom": parameters[:3].tolist(), "cell_angles_degrees": parameters[3:].tolist(),
            "cell_composition": dict(composition), "reported_symmetry": reported,
            "computed_symmetry": {"number": ds.number, "symbol": ds.international,
                                  "hall": ds.hall, "symprec_angstrom": SYMPREC},
            "symmetry_disagreement": bool(reported and reported["number"] != ds.number)}


def _cif(block):
    # Gemmi supplies defaults for omitted fields. Do not invent a unit cell,
    # missing coordinates or an unknown occupancy.
    for tag in ("length_a", "length_b", "length_c", "angle_alpha", "angle_beta", "angle_gamma"):
        value = gemmi.cif.as_number(block.find_value("_cell_" + tag) or "?")
        if not math.isfinite(value) or value <= 0 or (tag.startswith("angle") and value >= 180):
            raise ValueError("Missing or invalid cell parameter")
    crystal = gemmi.make_small_structure_from_block(block)
    for tag in ("fract_x", "fract_y", "fract_z", "occupancy"):
        column = block.find_values("_atom_site_" + tag)
        if tag == "occupancy" and not column:
            continue
        if len(column) != len(crystal.sites) or any(not math.isfinite(gemmi.cif.as_number(x)) for x in column):
            raise ValueError("Incomplete atom site data")
    group = crystal.spacegroup
    if group is None and crystal.spacegroup_number and not (
            crystal.spacegroup_hm or crystal.spacegroup_hall or crystal.symops):
        choices = [g for g in gemmi.spacegroup_table_itb() if g.number == crystal.spacegroup_number]
        if len(choices) == 1:
            group = crystal.spacegroup = choices[0]
            crystal.setup_cell_images()
    if group is None or crystal.check_spacegroup():
        raise ValueError("Missing, ambiguous or inconsistent space group")
    if len(crystal.sites) * len(group.operations()) > MAX_SITES * 8:
        raise ValueError("Oversized cell")
    sites = {}
    for atom in crystal.get_all_unit_cell_sites():
        if not atom.element.atomic_number:
            raise ValueError("Unknown atom species")
        coords = [x % 1 for x in atom.fract]
        key = tuple(round(x, 9) % 1 for x in coords)
        site = sites.setdefault(key, {"fractional": coords, "occupancies": {}, "labels": []})
        if not 0 < atom.occ <= 1:
            raise ValueError("Invalid site occupancy")
        name = atom.element.name
        site["occupancies"][name] = site["occupancies"].get(name, 0) + atom.occ
        site["labels"].append(atom.label)
    return _model(np.asarray(crystal.cell.orth.mat).T, list(sites.values()),
                  {"number": group.number, "symbol": group.xhm(), "hall": group.hall})


def _vasp(text):
    lines = text.splitlines()
    if len(lines) < 9 or any(len(line.split()) < 3 for line in lines[2:5]):
        raise ValueError("Incomplete VASP header or lattice")
    species = lines[5].split()
    counts = [int(n) for n in lines[6].split("!")[0].split()]
    if (not counts or len(counts) != len(species) or min(counts) < 0
            or not 0 < sum(counts) <= MAX_SITES or species[0].isdigit()):
        raise ValueError("Expected VASP 5+ element names and counts")
    start = 7 + int(lines[7].strip().lower().startswith("s"))
    if (not lines[start].strip().lower().startswith(("d", "c", "k"))
            or len(lines) < start + 1 + sum(counts)
            or any(len(line.split()) < 3 for line in lines[start + 1:start + 1 + sum(counts)])):
        raise ValueError("Incomplete VASP positions")
    atoms = read_vasp_configuration(StringIO(text))
    if 0 in atoms.numbers:
        raise ValueError("Unknown species")
    return _model(atoms.cell.array, [
        {"fractional": list(xyz), "occupancies": {element: 1.0}}
        for xyz, element in zip(atoms.get_scaled_positions(), atoms.get_chemical_symbols())])


def parse(data, fmt):
    """Yield a named result for every structural block, isolating bad siblings."""
    text = data.decode("utf-8-sig")
    if fmt != "cif":
        yield None, _vasp(text), None
        return
    found = False
    for block in gemmi.cif.read_string(text):
        if not any(block.find_values("_atom_site_fract_" + axis) for axis in "xyz"):
            continue  # publication header or diffraction data
        found = True
        try:
            yield block.name, _cif(block), None
        except (ValueError, RuntimeError) as exc:
            yield block.name, None, str(exc)
    if not found:
        raise ValueError("No fractional atom sites in CIF")
