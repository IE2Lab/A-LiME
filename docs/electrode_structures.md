# Electrode crystal structures

A formula, phase and space group can still leave lattice dimensions, atomic
positions and occupancies undetermined. Keep the electrode lookup compact and
link a material to any number of coordinate models. Separate polymorphs,
charge states, coatings and hosts. Mixed occupancies describe an average
structure. Hard carbon has no single periodic model.

Prefer the original sample's deposited CIF or a complete published refinement.
If these are missing, look for experimental references in COD, ICSD or other
papers, followed by calculated models from Materials Project or DFT studies.
Check composition, phase, site ordering, state of charge and measurement
conditions before reusing a structure. A reference cannot establish what a
different paper measured.

## Collect and inspect

Supplementary extraction indexes CIF and VASP 5+ POSCAR, CONTCAR and
`.vasp` files, including members of ordinary ZIP attachments. Download-only
runs retain the files for later indexing. To scan previously collected SI or
import a local reference, run from the project root after installing dependencies.

```bash
python -m libs.structures --scan data/supplementary
python -m libs.structures 9011577.cif --doi 10.1038/258136a0 \
    --kind experimental_reference --accession "COD 9011577"
```

Local imports require a publication DOI or a database accession. Use
`--kind computational_reference` for DFT models. Optional `--state`, `--sample`
and `--license` values travel with the source. Structure files are limited to
16 MiB and 10,000 expanded sites. ZIP scans stop at 128 MiB of model data.

The default registry is `data/structures/registry.json`. Each entry points to
the original bytes and a JSON model with lattice vectors in Å, fractional
coordinates, site occupancies, cell composition and symmetry. The lookup key
is the file checksum plus CIF block name. Repeated imports retain distinct
sources. Different exports of the same model can have separate IDs.
The generated directory is local and ignored by Git. With a custom SI root,
automatic indexing writes to its sibling `structures/`. Use `--root` to select
that directory for manual imports.

## Review links

The registry screens for identical element sets and atomic fractions within
0.001 per element. A supplied lookup group must match the computed group.
It flags disagreements between the reported and computed groups and withholds
candidates in that case. Review the evidence before
adding a link in `data/electrode_structure_sources.json`. Copy the exact
`sha256` and `block` from the registry, identify the lookup rows and preserve
the source, method, sample and license. Reimport the file to refresh its links.
Two examples are the [NMC811 refinement](https://doi.org/10.1021/acsenergylett.5c03296.s001)
and [2H graphite](https://www.crystallography.net/cod/9011577.html).

On normalization, compatible electrodes carry reviewed IDs under
`electrode_lookup.structure_references`. These citations remain available
without a local copy. Resolve the ID in the registry's `structures` mapping to
open the model. SI files appear in `supplementary_summary.extraction.assets`
with `structure_ids`. The pipeline does not automatically assign these files
to samples, reconstruct missing coordinates or query external databases.
