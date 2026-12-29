"""The review list: material names the tables of ``names.py`` do not know.

Extraction and ``update_component_names.py`` add names here instead of to the
tables, because a name alone cannot show whether it is a new material or a new
spelling. Each row has the papers and a sentence using the name. To settle one,
fill in ``decision``:

* ``alias``: another spelling of ``table_name`` / ``table_product``;
* ``add``: a new material ``table_name`` or, with ``table_product``, a new grade;
* ``paper_only``: a lab-made material; keep it out of the tables.

``update_component_names.py --apply-review`` then edits the tables.
"""

from __future__ import annotations

import csv
import fcntl
import io
import os
import re
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from .names import (COMPONENT_ROLES, ROLES, TABLE_FILES, TABLES, apply, build_index, clear_cache, columns, key,
                    read_table, resolve, spellings, stated)

DEFAULT_LIST = Path(__file__).resolve().parents[2] / "data" / "component_review.csv"
REVIEW_COLUMNS = ("role", "name", "status", "decision", "table_name", "table_product",
                  "n_papers", "dois", "where", "quote")
DECISIONS = ("alias", "add", "paper_only")


def list_path() -> Path:
    return Path(os.getenv("A_LIME_COMPONENT_REVIEW") or DEFAULT_LIST)


# ── Walking one extraction document ────────────────────────────────────────

def located_components(data: dict, prefix=""):
    """``(where, role, holder, field)`` of every named material; ``holder[field]`` is its value."""
    def blocks():
        for name, figure in (data.get("graph_digitization") or {}).items():
            if isinstance(figure, dict):
                yield name, [figure.get("shared"), *(figure.get("series") or [])]
        tables = data.get("table_extraction")
        for i, table in enumerate(tables if isinstance(tables, list) else []):
            if isinstance(table, dict):
                source = table.get("source") if isinstance(table.get("source"), dict) else {}
                yield source.get("label") or f"Table {i + 1}", [table.get("shared"), *(table.get("rows") or [])]
        text = data.get("text_measurements")
        if isinstance(text, dict):
            yield "Text", [text.get("shared"), *(text.get("rows") or [])]

    for where, members in blocks():
        for block in members:
            components = block.get("cell_components") if isinstance(block, dict) else None
            if not isinstance(components, dict):
                continue
            for role in COMPONENT_ROLES:
                if components.get(role):
                    yield prefix + where, role, components, role
            for electrode in ("cathode", "anode"):
                recipe = components.get(electrode)
                for role in ("binder", "conductive_additive") if isinstance(recipe, dict) else ():
                    if recipe.get(role):
                        yield prefix + where, role, recipe, role
    for document in data.get("supplementary_extraction") or []:
        if isinstance(document, dict):
            yield from located_components(document, prefix="SI ")


def normalize_document(data: dict) -> Counter:
    """Apply the tables to every component of a document, in place.

    Returns ``{(role, as stated, old name, new name, product): count}`` for what
    changed. Electrode recipes keep their plain-text binder and carbon.
    """
    changes: Counter = Counter()
    for _, role, holder, field in located_components(data):
        value = holder[field]
        if not isinstance(value, dict):
            continue
        before = dict(value)
        apply(role, value)
        if value != before:
            changes[role, stated(before)[0] or "", before.get("name") or "", value.get("name") or "",
                    value.get("product") or ""] += 1
    return changes


# ── Collecting names to review ─────────────────────────────────────────────

def collect(data: dict, doi: str, prefix="") -> dict:
    """``{(role, name key): row}`` of the names in one paper that need a decision."""
    found: dict = {}
    for where, role, holder, field in located_components(data, prefix):
        text, form = stated(holder[field])
        match = resolve(role, text, form)
        if match.status == "unknown":
            items = [(re.sub(r"\s+", " ", text), match.base or "", "", text)]
        else:
            items = [(product, name, product, text) for name, product in match.new_grades]
        for name, table_name, product, wording in items:
            row = found.setdefault((role, key(name) or name), {
                "role": role, "name": name, "status": match.status, "decision": "",
                "table_name": table_name, "table_product": product,
                "dois": [doi], "where": [], "quote": "", "_wording": wording})
            if where not in row["where"]:
                row["where"].append(where)
    return found


_ROLE_HINT = re.compile(r"separator|binder|current collector|foil|membrane|conductive|electrolyte|slurry", re.I)


def find_quote(wording: str, texts) -> str:
    """The sentence that says most about a name, or "" when the text lacks it."""
    pattern = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, wording.split())) + r"(?!\w)")
    best = ""
    for text in texts or []:
        for sentence in re.split(r"(?<=[.;!?])\s+(?=[A-Z0-9])", re.sub(r"\s+", " ", str(text))):
            found = pattern.search(sentence)
            if not found:
                continue
            start = max(0, found.start() - 140)
            quote = sentence[start:found.end() + 140].strip()
            if _ROLE_HINT.search(quote):
                return quote
            best = best or quote
    return best


def add_quotes(found: dict, texts) -> None:
    for row in found.values():
        row["quote"] = find_quote(row["_wording"], texts)


# ── The list on disk ───────────────────────────────────────────────────────

def read_list(path=None) -> dict:
    path = Path(path or list_path())
    if not path.is_file():
        return {}
    rows = {}
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for raw in csv.DictReader(stream):
            row = {c: (raw.get(c) or "").strip() for c in REVIEW_COLUMNS}
            for field in ("dois", "where"):
                row[field] = [v for v in row[field].split("; ") if v]
            rows[row["role"], key(row["name"]) or row["name"]] = row
    return rows


def add_found(into: dict, found: dict) -> None:
    """Combine what two documents of one paper gave."""
    for k, new in found.items():
        row = into.setdefault(k, new)
        if row is not new:
            row["where"] += [w for w in new["where"] if w not in row["where"]]
            row["quote"] = row["quote"] or new["quote"]


def merge(rows: dict, found_by_doi: dict) -> dict:
    """The list after (re)reading ``found_by_doi`` papers; decisions already made are kept."""
    merged = {}
    for k, row in rows.items():
        dois = [d for d in row["dois"] if d not in found_by_doi]
        merged[k] = {**row, "dois": dois, "where": row["where"] if dois else []}
    for doi, found in found_by_doi.items():
        for k, new in found.items():
            row = merged.setdefault(k, {**new, "dois": [], "where": []})
            row["dois"] = sorted({*row["dois"], doi})
            row["where"] = row["where"] + [w for w in new["where"] if w not in row["where"]]
            row["quote"] = row["quote"] or new["quote"]
            row["status"] = new["status"]
    # Settled by a table edit since, or no longer reported by any paper.
    return {k: r for k, r in merged.items()
            if r["decision"] or (r["dois"] and _needs_review(r))}


def _needs_review(row) -> bool:
    match = resolve(row["role"], row["name"])
    return match.status == "unknown" or bool(match.new_grades)


def _write_csv(path: Path, columns, rows) -> None:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(out.getvalue())
        os.chmod(temporary, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_list(rows: dict, path=None) -> Path:
    """Undecided first, then by number of papers."""
    path = Path(path or list_path())
    ordered = sorted(rows.values(), key=lambda r: (bool(r["decision"]), -len(r["dois"]), r["role"], r["name"].lower()))
    _write_csv(path, REVIEW_COLUMNS, [{**r, "n_papers": len(r["dois"]), "dois": "; ".join(r["dois"]),
                                       "where": "; ".join(r["where"])} for r in ordered])
    return path


@contextmanager
def locked(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def update_list(found_by_doi: dict, path=None) -> dict:
    """Merge papers into the list on disk, safely beside other workers."""
    path = Path(path or list_path())
    with locked(path):
        rows = merge(read_list(path), found_by_doi)
        if rows or path.is_file():
            write_list(rows, path)
    return rows


def register_extracted(data: dict, texts=()) -> list[str]:
    """Pipeline step: put one new paper's unknown names on the list; return them."""
    if os.getenv("A_LIME_UPDATE_COMPONENT_REVIEW", "1").lower() in ("0", "false", "off"):
        return []
    from libs.records.corrections import full_doi
    doi = full_doi(str(data.get("doi") or ""))
    if not doi:
        return []
    found = collect(data, doi)
    add_quotes(found, texts)
    if found or list_path().is_file():
        update_list({doi: found})
    return [f"{row['role']}: {row['name']}" for row in found.values()]


# ── Applying decisions ─────────────────────────────────────────────────────

def apply_decisions(rows: dict, tables=None, write=False) -> tuple[list[str], list[str]]:
    """Edit the tables as decided. Returns ``(actions, problems)``.

    All or nothing: with any problem, no table is written.
    """
    tables = Path(tables or TABLES)
    content = {role: read_table(role, tables) for role in ROLES}
    actions, problems, touched = [], [], set()
    for row in rows.values():
        role, name, decision = row["role"], row["name"], row["decision"].lower()
        label = f"{role} {name!r}"
        if not decision or decision == "paper_only":
            continue
        if decision not in DECISIONS or role not in content:
            problems.append(f"{label}: decision {decision!r} is not one of {', '.join(DECISIONS)}")
            continue
        family, product = row["table_name"], row["table_product"]
        if not family or "|" in name:
            problems.append(f"{label}: " + ("table_name is empty" if not family else "'|' separates aliases"))
            continue
        table = content[role]
        target = next((r for r in table if (r["name"], r["product"]) == (family, product)), None)
        known = target is not None and key(name) in map(key, spellings(target))
        if known:
            continue            # applied before
        if decision == "alias":
            if target is None:
                problems.append(f"{label}: no table row {family!r} / {product!r}")
                continue
            target["aliases"] = "|".join(filter(None, [target["aliases"], name]))
            actions.append(f"{label} -> alias of {product or family}")
        else:
            if target is not None:
                problems.append(f"{label}: {product or family!r} is already in the table; use alias")
                continue
            new = dict.fromkeys(columns(role), "")
            new.update(name=family, product=product)
            if key(name) != key(product or family):
                new["aliases"] = name
            # A grade goes beside its family, a family at the end.
            at = max((i for i, r in enumerate(table) if r["name"] == family), default=len(table) - 1) + 1
            table.insert(at, new)
            actions.append(f"{label} -> new {'grade ' + product + ' of' if product else 'material'} {family}")
        touched.add(role)
    for role in touched:
        problems += [f"{role}: {p}" for p in build_index(content[role])[1]]
    if write and touched and not problems:
        for role in touched:
            _write_csv(tables / TABLE_FILES[role], columns(role), content[role])
        clear_cache()
    return actions, problems
