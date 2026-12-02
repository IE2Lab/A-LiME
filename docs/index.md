# Getting started with A-LiME

A-LiME turns battery research papers into structured measurements. Give it a DOI
or a local PDF to extract data from figures, tables, and text. Each run produces
a per-paper JSON file, and the knowledge graph lets you query across papers.

## Run your first paper

From the repository root, install the Python 3.10 environment with `uv sync`.
Follow the [installation guide](https://github.com/IE2Lab/A-LiME#installation)
to configure your model provider and any publisher credentials. To process a
PDF you already have, replace the example path with your own.

```bash
uv run python download_and_extract.py --pdf path/to/paper.pdf
```

Open `local_LMB_image/paper/extracted_data.json` to inspect the results.
The [output reference](https://github.com/IE2Lab/A-LiME#output-format) describes
the fields in each record.

## Follow the data

The [extracted data summary](corpus-summary/index.md) shows how many papers
contributed data and which chemistries, solvents, and salts they cover.

1. [Collect supplementary materials](supplementary_materials.md) alongside the manuscript. The [validation report](supplementary_validation.md) shows which attachments the collector found in a ten-paper pilot.
2. [Interpret a solubility record](solubility.md), then [query unified observations](unified_observations.md) to compare measurements across sources.
3. [Schedule extraction runs](automation.md) to find new papers and add them to your corpus.

The [pipeline walkthroughs](walkthrough_wiley.md) trace how publisher downloads,
figure filtering, and electrolyte extraction were implemented. The
[implementation plans](implementation_plan_wiley.md) record design decisions
and earlier proposals.
