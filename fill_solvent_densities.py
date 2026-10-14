"""Fill density_g_mL / temperature_C / ref_density in solvent_salt_list.csv.

Densities come from solvent_salt_dict.json (the "Solvents" and "Salts"
sections). Rows are matched on RDKit canonical SMILES computed for both
files, so different SMILES spellings of the same molecule still match.
The JSON carries no temperatures, so every filled row gets 25 °C.

The CSV lists ions separately, so every JSON salt not yet in it is first
appended as a ``salt`` row; libs/unit uses salt densities for the
ideal-mixing solution volume.

Usage:
    python fill_solvent_densities.py [--csv data/solvent_salt_list.csv]
                                     [--json data/solvent_salt_dict.json]
                                     [--overwrite] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import pandas as pd
from rdkit import Chem, RDLogger

RDLogger.DisableLog("rdApp.*")

DEFAULT_TEMPERATURE_C = 25
DEFAULT_CSV = Path("data/solvent_salt_list.csv")
DEFAULT_JSON = Path("data/solvent_salt_dict.json")


def canonical_smiles(smiles: str | None) -> str | None:
    """Return RDKit canonical SMILES, or None if it cannot be parsed."""
    if not isinstance(smiles, str) or not smiles.strip():
        return None
    mol = Chem.MolFromSmiles(smiles.strip())
    if mol is None:
        return None
    return Chem.MolToSmiles(mol)


def _valid_density(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) else value


def load_density_table(json_path: Path) -> tuple[dict[str, dict], list[str]]:
    """Map canonical SMILES -> {density, ref, temperature, name, section}.

    When several JSON entries share a canonical SMILES (e.g. TMS/SL), the
    first one with a density is kept, upgraded to a later entry only if
    that one has a reference and the kept one doesn't.
    """
    # The file uses bare NaN literals, which json.loads accepts.
    data = json.loads(json_path.read_text())
    table: dict[str, dict] = {}
    notes: list[str] = []

    for section in ("Solvents", "Salts"):
        for name, entry in data.get(section, {}).items():
            canon = canonical_smiles(entry.get("SMILES"))
            if canon is None:
                notes.append(f"unparseable SMILES in JSON: {section}/{name} {entry.get('SMILES')!r}")
                continue
            density = _valid_density(entry.get("Density (g/ML)"))
            if density is None:
                continue
            record = {
                "density": density,
                "ref": entry.get("ref_density") or None,
                "temperature": entry.get("temperature_C", DEFAULT_TEMPERATURE_C),
                "name": name,
                "section": section,
            }
            existing = table.get(canon)
            if existing is None:
                table[canon] = record
                continue
            notes.append(
                f"duplicate SMILES {canon}: {existing['name']} ({existing['density']}) "
                f"vs {name} ({density})"
            )
            if existing["ref"] is None and record["ref"] is not None:
                table[canon] = record
    return table, notes


def add_missing_salts(df: pd.DataFrame, json_path: Path) -> tuple[pd.DataFrame, list[str]]:
    """Append each JSON salt whose structure has no CSV row (category "salt")."""
    salts = json.loads(json_path.read_text()).get("Salts", {})
    present = {canonical_smiles(s) for s in df["smiles"]}
    rows, added = [], []
    for name, entry in salts.items():
        canon = canonical_smiles(entry.get("SMILES"))
        if canon is None or canon in present:
            continue
        present.add(canon)
        rows.append({"abbr": name, "name": entry.get("IUPAC", pd.NA), "category": "salt",
                     "smiles": entry["SMILES"]})
        added.append(name)
    if rows:
        df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
    return df, added


def fill(df: pd.DataFrame, table: dict[str, dict], overwrite: bool) -> tuple[pd.DataFrame, list[dict]]:
    df = df.copy()
    for col in ("density_g_mL", "temperature_C", "ref_density"):
        if col not in df.columns:
            df[col] = pd.NA
        df[col] = df[col].astype(object)

    matches = []
    for idx, row in df.iterrows():
        if not overwrite and pd.notna(row["density_g_mL"]):
            continue
        canon = canonical_smiles(row["smiles"])
        record = table.get(canon) if canon else None
        if record is None:
            continue
        df.at[idx, "density_g_mL"] = record["density"]
        df.at[idx, "temperature_C"] = record["temperature"]
        df.at[idx, "ref_density"] = record["ref"] if record["ref"] else pd.NA
        matches.append({"csv_abbr": row["abbr"], "json_name": record["name"], **record})
    # pandas reads a column with blanks as float; keep "25", not "25.0".
    df["temperature_C"] = pd.Series(
        [int(v) if isinstance(v, float) and v.is_integer() else v for v in df["temperature_C"]],
        index=df.index, dtype=object)
    return df, matches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--overwrite", action="store_true", help="replace densities already in the CSV")
    parser.add_argument("--dry-run", action="store_true", help="report matches without writing")
    args = parser.parse_args()

    table, notes = load_density_table(args.json)
    df = pd.read_csv(args.csv)
    df, added_salts = add_missing_salts(df, args.json)
    filled, matches = fill(df, table, args.overwrite)

    for note in notes:
        print(f"[note] {note}")
    print(f"salt rows added ({len(added_salts)}): {', '.join(added_salts)}")
    print(f"JSON entries with a density: {len(table)} unique SMILES")
    print(f"CSV rows filled: {len(matches)} / {len(df)}")
    for m in matches:
        print(f"  {str(m['csv_abbr']):<12} <- {m['json_name']:<12} {m['density']:<8} ref={'yes' if m['ref'] else 'no'}")

    matched_canon = {canonical_smiles(s) for s in df["smiles"]}
    unmatched = sorted(r["name"] for c, r in table.items() if c not in matched_canon)
    print(f"JSON entries with no CSV row ({len(unmatched)}): {', '.join(unmatched)}")

    if not args.dry_run:
        # Keep the input's line endings (the tracked file is CRLF).
        lineterminator = "\r\n" if b"\r\n" in args.csv.read_bytes()[:4096] else "\n"
        filled.to_csv(args.csv, index=False, lineterminator=lineterminator)
        print(f"wrote {args.csv}")


if __name__ == "__main__":
    main()
