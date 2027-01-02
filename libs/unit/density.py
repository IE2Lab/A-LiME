"""Pure-component densities (g/mL) for electrolyte conversions.

A volume ratio, a vol% or a molar concentration can only become moles once
densities are known. A density the paper or its SI reports for a component
always wins (``libs.unit.annotate`` checks those first); this lookup is the
fallback, consulted in order:

1. ``overrides`` passed by the caller (name or SMILES -> g/mL);
2. ``data/solvent_salt_list.csv``, the curated solvent/salt list
   (``density_g_mL`` column, matched by structure, then by name or
   abbreviation unless that row is another compound: TM is trimethyl
   phosphate in one paper and trifluoroethyl methanesulfonate in the
   next) — add or fix densities there rather than in code;
3. ``data/density_cache.json``, every earlier PubChem answer (including
   "no density on record", so a miss is not re-queried);
4. PubChem's "Density" section (PUG View), whose free-text entries are
   parsed by :func:`parse_density_text` and reduced to the value closest to
   25 °C by :func:`choose_density`;
5. For solvent-role organic molecules only, the SI additive-volume model in
   ``ie6b03809_si_002.py`` (DOI: 10.1021/acs.iecr.6b03809). Saved predictions
   keep this last priority, even when they are read back from the CSV. An
   additive may use a saved prediction too, if the CSV lists the same
   structure as a solvent; none is calculated for it.

PubChem results and predictions fill missing CSV densities or append unseen
structures. Curated densities and alias rows are preserved. Empirical values
are labeled explicitly and are never used for salts.

Electrolyte (solution) densities are not looked up here: a paper either
reports one (:func:`parse_reported_density`) or ``molar.py`` approximates it.
"""

from __future__ import annotations

import csv
import json
import math
import logging
import re
import os
import statistics
import threading
import time
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path

from libs.SMILES.registry import EMPIRICAL_DENSITY_SOURCE, EMPIRICAL_DENSITY_REFERENCE

logger = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_TABLE = _DATA_DIR / "solvent_salt_list.csv"
DEFAULT_CACHE = _DATA_DIR / "density_cache.json"
PUG_VIEW_URL = "https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/{cid}/JSON?heading=Density"
REFERENCE_TEMPERATURE_C = 25.0
# Liquids and molten salts in electrolytes fall well inside this; anything
# outside is a misparsed number (a year, a pressure, a vapour density).
_PLAUSIBLE = (0.3, 3.5)
_REQUEST_INTERVAL_S = 0.25  # PubChem asks for at most 5 requests/s

# ── Parsing PubChem's free text ────────────────────────────────────────────

_UNICODE = str.maketrans({"−": "-", "–": "-", "º": "°", "˚": "°", "³": "3"})
_SKIP = re.compile(r"vapou?r|air\s*=\s*1|bulk|packing|tap\s+density|lb\s*/\s*cu\s*ft|sea\s*water|\bice\b", re.I)
_REFERENCE_PAREN = re.compile(r"\(\s*(?:water|air)\s*=?\s*1?\s*\)", re.I)
_NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?|\.\d+)")
_AFTER_TEMPERATURE = re.compile(r"\s*(?:°|deg\b|degrees?\b|K\b)", re.I)
_TEMPERATURE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:°\s*|deg(?:rees?)?\s*)([CF])\b", re.I)
_KG_PER_M3 = re.compile(r"kg\s*(?:/\s*|per\s*)(?:m3|cu\s*m)\b|kg\s*m-3", re.I)
_LB_PER_GAL = re.compile(r"lb\s*/\s*gal", re.I)


def parse_density_text(text: str) -> tuple[float, float | None] | None:
    """``"1.0636 g/cu cm at 25 °C"`` -> ``(1.0636, 25.0)``; ``None`` if no density.

    Handles PubChem's spellings: bare numbers ("1.3214 at 39 °C"),
    specific gravity / relative density (water = 1), °F temperatures,
    kg/m³ and lb/gal. Vapour and bulk densities are rejected.
    """
    if not isinstance(text, str) or _SKIP.search(text):
        return None
    text = _REFERENCE_PAREN.sub(" ", text.translate(_UNICODE))
    value = None
    for match in _NUMBER.finditer(text):
        if _AFTER_TEMPERATURE.match(text, match.end()):
            continue
        number = float(match.group(1))
        if _KG_PER_M3.search(text):
            number /= 1000.0
        elif _LB_PER_GAL.search(text):
            number *= 0.119826
        if _PLAUSIBLE[0] <= number <= _PLAUSIBLE[1]:
            value = number
            break
    if value is None:
        return None
    temperature = None
    t = _TEMPERATURE.search(text)
    if t:
        temperature = float(t.group(1))
        if t.group(2).upper() == "F":
            temperature = (temperature - 32.0) * 5.0 / 9.0
    return value, temperature


def choose_density(texts, target_c: float = REFERENCE_TEMPERATURE_C) -> tuple[float, float | None] | None:
    """Median of the parsed entries measured nearest ``target_c``.

    An entry without a temperature is treated as 10 °C off target: usable,
    but a stated room-temperature value wins.
    """
    # One entry can hold several readings: "0.8100 at 0 °C/4 °C; 0.7866 at 25 °C/4 °C".
    pieces = [piece for t in texts if isinstance(t, str) for piece in t.split(";")]
    parsed = [p for p in (parse_density_text(t) for t in pieces) if p]
    if not parsed:
        return None
    scored = [(abs(t - target_c) if t is not None else 10.0, v, t) for v, t in parsed]
    best = min(s for s, _, _ in scored)
    near = [(v, t) for s, v, t in scored if s <= best + 2.0]
    temperature = next((t for s, _, t in sorted(scored) if t is not None and s == best), None)
    return statistics.median(v for v, _ in near), temperature


_REPORTED_UNITS = {
    "gcm-3": 1.0, "g/cm3": 1.0, "gcm3": 1.0, "g/ml": 1.0, "gml-1": 1.0, "g/cc": 1.0,
    "gcc-1": 1.0, "kg/l": 1.0, "kgl-1": 1.0, "kgm-3": 1e-3, "kg/m3": 1e-3,
    "g/l": 1e-3, "gl-1": 1e-3, "mg/ml": 1e-3, "mgml-1": 1e-3,
}


def parse_reported_density(raw) -> float | None:
    """A paper's electrolyte density (``{"value", "unit"}`` or a number) in g/mL."""
    if isinstance(raw, dict):
        value, unit = raw.get("value"), raw.get("unit")
    else:
        value, unit = raw, None
    if isinstance(value, str):
        parsed = parse_density_text(value)
        value = parsed[0] if parsed else None
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    factor = 1.0
    if isinstance(unit, str) and unit.strip():
        key = re.sub(r"\s+|\.|\^|·", "", unit.translate(_UNICODE)).lower().replace("⁻", "-")
        factor = _REPORTED_UNITS.get(key, 1.0)
    density = float(value) * factor
    return density if _PLAUSIBLE[0] <= density <= _PLAUSIBLE[1] else None


# ── Lookup ─────────────────────────────────────────────────────────────────

# Li, Na, K, Rb, Cs, Mg, Ca, Al, Zn: the cations of the salts in the table.
_METALS = {3, 11, 19, 37, 55, 12, 20, 13, 30}


def _inchikey(smiles: str | None) -> str | None:
    if not smiles:
        return None
    try:
        from rdkit import Chem, RDLogger
        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(smiles)
        return Chem.MolToInchiKey(mol) if mol is not None else None
    except Exception:
        return None


def _norm_name(name) -> str:
    return re.sub(r"\s+", "", name).lower() if isinstance(name, str) else ""


@lru_cache(maxsize=8192)
def _compound(smiles: str) -> tuple[str, ...] | None:
    """What a SMILES is made of, however its stereo and salt charges are drawn.

    ``[Li].FS(=O)(=O)NS(=O)(=O)F`` and ``[Li+].FS(=O)(=O)[N-]S(=O)(=O)F`` are
    one salt: metals count by element, the other fragments by the connectivity
    of their neutral form. ``None`` when the structure cannot be read.
    """
    from libs.SMILES.standardize import standardized_smiles
    standard = standardized_smiles(smiles)
    if not standard:
        return None
    from rdkit import Chem, rdBase
    from rdkit.Chem.MolStandardize import rdMolStandardize
    parts = []
    with rdBase.BlockLogs():
        for fragment in Chem.GetMolFrags(Chem.MolFromSmiles(standard), asMols=True):
            atom = fragment.GetAtomWithIdx(0)
            if fragment.GetNumAtoms() == 1 and atom.GetAtomicNum() in _METALS:
                parts.append(atom.GetSymbol())
                continue
            key = Chem.MolToInchiKey(rdMolStandardize.Uncharger().uncharge(fragment))
            if not key:
                return None
            parts.append(key.split("-")[0])
    return tuple(sorted(parts))


def _by_name(table: dict, norm: str, smiles: str | None):
    """The ``(value, source)`` a name has in ``table``, unless it is another compound's.

    A name decides alone only where a structure is missing on either side.
    """
    if not norm or norm not in table:
        return None
    value, source, structures = table[norm]
    wanted = _compound(smiles) if smiles else None
    known = {_compound(s) for s in structures if s}
    if wanted and known and None not in known and wanted not in known:
        return None
    return value, source


class DensityLookup:
    """``lookup(name, smiles) -> (g/mL or None, source)`` with caching.

    ``online=False`` never touches the network (tests, offline runs); the
    table, cache and optional local solvent estimator still answer.
    """

    def __init__(self, overrides: dict[str, float] | None = None, *,
                 table_path: Path | str | None = DEFAULT_TABLE,
                 cache_path: Path | str | None = DEFAULT_CACHE,
                 online: bool = True, target_c: float = REFERENCE_TEMPERATURE_C,
                 empirical: bool = True, write_back: bool | None = None):
        self.online = online
        self.empirical = empirical
        self.write_back = (os.getenv('A_LIME_UPDATE_CHEMICAL_REGISTRY', '1').lower()
                           not in ('0', 'false', 'off')) if write_back is None else write_back
        if table_path == DEFAULT_TABLE:
            table_path = os.getenv('A_LIME_CHEMICAL_TABLE') or table_path
        self.table_path = Path(table_path) if table_path else None
        self.target_c = target_c
        self.cache_path = Path(cache_path) if cache_path else None
        self._overrides_by_name = {}
        self._overrides_by_key = {}
        for label, value in (overrides or {}).items():
            key = _inchikey(label)
            if key:
                self._overrides_by_key[key] = float(value)
            self._overrides_by_name[_norm_name(label)] = float(value)
        self._table_stamp = None
        self._refresh_table()
        self._cache = self._load_cache()
        self._last_request = 0.0
        # The flow extracts papers on parallel threads that share one lookup.
        self._lock = threading.RLock()

    @staticmethod
    def _load_table(path):
        """Rows with a density, keyed by name/abbreviation and by InChIKey.

        The name entries also hold the structures of the rows using the name.

        Columns: ``smiles``, ``name``, ``abbr`` and ``density_g_mL`` (any
        case); ``source`` labels the hit, defaulting to the file name. A
        name or abbreviation that two rows give different densities (DEE:
        diethyl ether vs 1,2-diethoxyethane) is ambiguous and not used.
        """
        by_name, by_key, predicted_names, predicted_keys = {}, {}, {}, {}
        if not path or not Path(path).exists():
            return by_name, by_key, predicted_names, predicted_keys
        ambiguous = set()
        with open(path, newline="", encoding="utf-8") as fh:
            table_rows = list(csv.DictReader(fh))
        # Include additional aliases and rows archived by older registry versions
        # so name-only density lookups keep working alongside structure lookup.
        from libs.SMILES.registry import density_alias_rows
        table_rows += list(density_alias_rows(path, table_rows))
        for raw in table_rows:
            row = {(k or "").strip().lower(): v for k, v in raw.items()}
            try:
                value = float(row["density_g_ml"])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(value) or value <= 0:
                continue
            smiles = (row.get('smiles') or '').strip()
            if str(row.get('ref_density') or '').startswith(EMPIRICAL_DENSITY_SOURCE):
                entry = (value, EMPIRICAL_DENSITY_SOURCE)
                for label in (row.get('name'), row.get('abbr')):
                    if _norm_name(label):
                        predicted_names.setdefault(_norm_name(label), (*entry, set()))[2].add(smiles)
                key = _inchikey(smiles)
                if key and (row.get('category') or '').strip().lower() == 'solvent':
                    predicted_keys.setdefault(key, entry)
                continue
            entry = (value, f"table:{(row.get('source') or '').strip() or Path(path).name}")
            for label in (row.get("name"), row.get("abbr")):
                norm = _norm_name(label)
                if not norm:
                    continue
                if norm in by_name and by_name[norm][0] != value:
                    ambiguous.add(norm)
                by_name.setdefault(norm, (*entry, set()))[2].add(smiles)
            key = _inchikey(smiles)
            if key:
                by_key.setdefault(key, entry)
        for norm in ambiguous:
            del by_name[norm]
        return by_name, by_key, predicted_names, predicted_keys

    def _refresh_table(self):
        from libs.SMILES.local_lookup import _file_stamp
        from libs.SMILES.registry import identities_path
        stamp = ((_file_stamp(self.table_path), _file_stamp(identities_path(self.table_path)))
                 if self.table_path else None)
        if stamp != self._table_stamp or not hasattr(self, '_table_by_name'):
            (self._table_by_name, self._table_by_key,
             self._predicted_names, self._predicted_keys) = self._load_table(self.table_path)
            self._table_stamp = stamp

    def _remember(self, name, smiles, category, value, reference, temperature_c=None):
        if not self.write_back or self.table_path is None or category not in ('solvent', 'salt'):
            return
        from libs.SMILES.registry import remember_density
        try:
            remember_density(name, smiles, category, value, reference,
                             temperature_c=temperature_c, table=self.table_path)
            self._refresh_table()
        except (OSError, ValueError) as exc:
            logger.warning('Could not save density for %s to %s: %s', name, self.table_path, exc)

    def _load_cache(self) -> dict:
        if self.cache_path and self.cache_path.exists():
            try:
                return json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return {}
        return {}

    def _save_cache(self) -> None:
        if not self.cache_path:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            # Write-then-rename: a reader never sees half a file.
            tmp = self.cache_path.with_name(f"{self.cache_path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(self._cache, indent=1, sort_keys=True, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError:
            pass

    def lookup(self, name: str | None, smiles: str | None = None, *,
               category: str | None = None) -> tuple[float | None, str | None]:
        """Look up a pure component.

        Empirical estimates require category='solvent', or 'additive' for a
        structure whose estimate the table already holds as a solvent's.
        """
        with self._lock:
            self._refresh_table()
            category = {'solvents': 'solvent', 'salts': 'salt', 'additives': 'additive'}.get(category, category)
            return self._lookup(name, smiles, category)

    def _lookup(self, name, smiles, category):
        key = _inchikey(smiles)
        norm = _norm_name(name)
        if key and key in self._overrides_by_key:
            return self._overrides_by_key[key], "override"
        if norm and norm in self._overrides_by_name:
            return self._overrides_by_name[norm], "override"
        if key and key in self._table_by_key:
            return self._table_by_key[key]
        named = _by_name(self._table_by_name, norm, smiles)
        if named:
            return named
        cache_key = key or (f"name:{norm}" if norm else None)
        if cache_key is None:
            return None, None
        hit = self._cache.get(cache_key)
        chosen = None
        if hit is not None:
            # Re-read cached texts so parser fixes reach earlier PubChem results.
            chosen = choose_density(hit.get("texts") or [], self.target_c)
        elif self.online:
            hit = self._fetch_pubchem(name, smiles)
            if hit is not None:  # Do not cache network failures.
                self._cache[cache_key] = hit
                self._save_cache()
                if hit.get('density') is not None:
                    chosen = hit['density'], hit.get('temperature_c')
        if chosen is not None:
            value, temperature = chosen
            cid = hit.get('cid')
            reference = f'PubChem CID {cid}; {PUG_VIEW_URL.format(cid=cid)}'
            self._remember(name, smiles, category, value, reference, temperature)
            return value, f'pubchem:{cid}'
        # Pure-component liquid estimation must never be applied to salts,
        # fillers, additives of unknown role, or a whole electrolyte solution.
        if category == 'solvent' and self.empirical:
            predicted = self._predicted_keys.get(key) or _by_name(self._predicted_names, norm, smiles)
            if predicted:
                return predicted
            from libs.unit.ie6b03809_si_002 import predict_density
            value = predict_density(smiles)
            if value is not None and _PLAUSIBLE[0] <= value <= _PLAUSIBLE[1]:
                self._remember(name, smiles, category, value, EMPIRICAL_DENSITY_REFERENCE)
                return value, EMPIRICAL_DENSITY_SOURCE
        # A liquid the table lists as a solvent stays that liquid when a paper
        # adds a few vol% of it. Matched by structure only, never by name.
        if category == 'additive' and self.empirical and key in self._predicted_keys:
            return self._predicted_keys[key]
        return None, None

    # PubChem ---------------------------------------------------------------

    def _throttle(self):
        wait = _REQUEST_INTERVAL_S - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _cid(self, name, smiles) -> int | None:
        import pubchempy as pcp
        from libs.SMILES.name_class import pubchem_allowed
        for identifier, namespace in ((smiles, "smiles"), (name, "name")):
            if not identifier:
                continue
            # Abbreviations are paper-specific; a name search on one would
            # return some unrelated compound's density.
            if namespace == "name" and not pubchem_allowed(identifier):
                continue
            self._throttle()
            try:
                cids = [c for c in pcp.get_cids(identifier, namespace) if c]
            except pcp.NotFoundError:
                continue
            if cids:
                return cids[0]
        return None

    def _fetch_pubchem(self, name, smiles) -> dict | None:
        """``{"cid", "density", "temperature_c", "texts"}``; ``None`` on network errors."""
        try:
            cid = self._cid(name, smiles)
        except Exception:
            return None
        if cid is None:
            return {"cid": None, "density": None, "temperature_c": None, "texts": []}
        self._throttle()
        try:
            with urllib.request.urlopen(PUG_VIEW_URL.format(cid=cid), timeout=30) as resp:
                record = json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # compound has no Density section
                return {"cid": cid, "density": None, "temperature_c": None, "texts": []}
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return None
        texts = list(_density_texts(record))
        chosen = choose_density(texts, self.target_c)
        return {"cid": cid, "density": chosen[0] if chosen else None,
                "temperature_c": chosen[1] if chosen else None, "texts": texts}


def _density_texts(node):
    """Every string / number+unit under a PUG View record."""
    if isinstance(node, dict):
        for item in node.get("StringWithMarkup") or []:
            if isinstance(item, dict) and item.get("String"):
                yield item["String"]
        if isinstance(node.get("Number"), list):
            unit = node.get("Unit") or ""
            for number in node["Number"]:
                yield f"{number} {unit}".strip()
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from _density_texts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _density_texts(value)
