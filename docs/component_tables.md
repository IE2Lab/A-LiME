# Component lookup tables: decisions and sources

Papers name the same separator, binder, current collector or conductive carbon
in many ways. Four curated tables in `data/` give each material one name and
hold its reference properties. This page records the choices behind them, the
assumptions made when filling in property values, and what is still missing. For
how matching and the review list work, see
[Separators, binders, current collectors and carbons](chemical_identity.md#separators-binders-current-collectors-and-carbons).

The tables, the first correction of extracted papers and the property values all
date from 29 December 2026.

## Name and product

| Column | Holds | Example |
|---|---|---|
| `name` | The material family | `glass-fiber`, `Celgard`, `CMC` |
| `product` | One commercial grade, only when the paper states it | `Whatman GF/D`, `Celgard 2400`, `CMC 2200` |
| `aliases` | Other spellings of that row | `GF/D 1823` |

**The charts use `name`, never `product`.** Celgard 2400 and Celgard 2500 both
count under `Celgard`. The grade is kept in the extracted records, the database
and the knowledge graph. Names that are not in the tables keep a bar of their
own, as reported.

## Naming decisions

- **Glass fiber:** a bare "glass", "glass filter" or "Whatman" given as the
  separator means `glass-fiber`, with no grade.
- **PVDF-HFP** is a copolymer and is kept apart from PVDF.
- **Carbon-coated aluminium** (`Al@C`, `CCAl`) counts as `Al`. The coating is
  recorded in `product`.
- **Solid electrolytes** reported as the separator (SPE, LPSC and others) share
  one bar, "solid electrolyte".
- **Blends** such as CMC/SBR count once under each material.
- **CMC 2200 and SBR 307** were added as grades. The seller, Canrd, does not name
  the manufacturer, so that cell is blank.
- **Ten names were marked `paper_only`** and stay out of the tables: HONLC, PL,
  PTL, L-Zr0, PNT-SPE, SPE(5k-60), PE/LATP, m-Cu, bitumen/starch and W-Scope. The
  first nine are specific to one paper or research group. W-Scope is a supplier,
  and the paper does not state the material.

The tables do not grow on their own. Extraction puts unknown names in
`data/component_review.csv` for a person to decide.

## How property values were chosen

- Each measured value was read on a page that was opened, and is linked in the
  `references` column. Values seen only in a search result were not used.
- They are typical values for a product or material. They are not measurements
  from the extracted papers, and they are not copied into extracted records, the
  database or the knowledge graph.
- A family row stays blank where the property depends on the grade. A bare
  `Celgard` has no thickness.
- Repeat units, polymer classes and the fluorinated flag follow from the chemical
  structure and have no reference.

## Assumptions to check

### Separators

- **Celgard grades:** Celgard's own datasheets were not found. Values for 2400
  and 2500 come from a University of Washington thesis, and those for 2320 and
  2325 from a supplier. The 2325 pore size also comes from the thesis.
- **Celgard 2325 Gurley number:** the supplier gives 620 s and the thesis 645 s.
  The table uses 620.
- **Celgard 3501:** a patent calls it a 1 mil polypropylene film with surfactants.
  1 mil was entered as 25 µm.
- **Gurley units:** Celgard values are JIS seconds. Whatman values are Cytiva's
  nominal air flow in s/100 mL/in². Compare the two with care.
- **Whatman particle retention** is a filtration rating at 98% efficiency, not a
  pore size, so it has its own column.
- **PP and PE melting points** are ranges for the polymers in general, not for a
  particular separator film.

### Binders

- **Kureha KF9700:** the molecular weight is the one Kureha lists for "W#9700",
  assumed to be the same product.
- **Solef 5130:** values come from a distributor's copy of the datasheet, because
  Solvay's site could not be read.
- **CMC 2200:** Canrd gives a weight average of about 1.6 million without a unit.
  It was entered as g/mol.
- **PEO:** density and melting point are for film made from POLYOX resin, and the
  stated specific gravity of 1.2 was entered as 1.2 g/cm³.
- **Sources that disagree:** NETZSCH was preferred to Wikipedia for the melting
  points of PVDF (170 to 175 °C, against 177 °C) and PVA (220 to 260 °C, against
  200 °C). For PAN, Wikipedia gives both 300 °C and 322 °C; the table uses 322.
- **PVP:** Wikipedia lists 150 to 180 °C as a melting point but labels it a glass
  temperature. It was entered as the glass transition.
- **Lithium and sodium polyacrylate:** the repeat units assume full
  neutralization.

### Current collectors

- **Metals:** values are for the bulk element, from Wikipedia. A thin foil can
  differ.
- **Conductivity** was calculated as 1/resistivity at 20 °C and rounded to three
  significant figures.
- **Stainless steel:** SS316 and SS316L share one Cleveland-Cliffs bulletin. The
  `fcc` structure was inferred from "austenitic".
- **Glassy carbon:** the ranges span two commercial grades, Sigradur K and G.

### Conductive additives

- **Super P:** values are for Super P Li, from a Timcal brochure. The 40 nm
  particle size is an average from TEM images.
- **Super C65 and C45:** surface areas come from a supplier's pages.
- **Ketjenblack:** surface areas are the approximate figures in the datasheets.
- **Vulcan:** the oil absorption is for XC72. The same row also covers XC-72R.

## What is still blank

| Gap | Reason |
|---|---|
| Celgard 2300 and 2340; porosity and pore size of 3501 | No readable source |
| Porosity of the Whatman grades | Not in Cytiva's product guide |
| Denka Black | The manufacturer's page was unavailable |
| Surface area of Tuball | The manufacturer's documents range from ≥300 to ≥1,200 m²/g |
| Thermal data for PVDF-HFP and SBR | Depend on the composition |
| Glass transition of PTFE | Several transitions are reported |
| CAS number of sodium alginate | The page read gives the number of alginic acid |
| Separator shutdown temperature | No values found, so there is no column |

Before using these values in a publication, replace the supplier, distributor and
Wikipedia references with primary ones.

## Effect on the corpus and charts

Names were corrected in 55 extraction files, main articles and supplementary
information combined. The reported wording in `as_stated` was not changed, no
model was run, and each file has a `*.pre-components.json` backup. Only component
names, grades and categories changed.

Both chart pages were rebuilt on 29 December 2026:

- **[Extracted data summary](corpus-summary/index.md):** the separator chart went
  from 26 labels to 12, with glass fiber in 30 papers. A conductive additive chart
  was added.
- **[Dataset growth](corpus-growth/index.md):** earlier snapshots are kept as they
  were recorded, so old labels such as `Whatman GF` still appear before that date.
  The jump in glass fiber on 29 December is mostly relabelling, not new papers.

Small differences between the two pages are expected. The summary includes
benchmark predictions, which replace the normal extraction of the same paper, and
the growth page leaves them out. `PDOL-PE` and `PDOL-PLMT` appear only in the
summary for this reason.
