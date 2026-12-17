# A-LiME

A-LiME (Autonomous Literature Mining Engine) turns battery research papers into
structured measurements. Give it a DOI or a PDF and it reads the paper's
figures, tables and text, and returns one JSON file per paper. It also builds a
knowledge graph so you can query results across papers.

```mermaid
flowchart LR
    A["DOI or PDF"] --> B["Acquire manuscript<br/>and SI"]
    B --> C["Read figures,<br/>tables, text"]
    C --> D["Normalise names,<br/>units, structures"]
    D --> E["extracted_data.json"]
    E --> F["Knowledge graph<br/>and observations"]
```

## Run your first paper

After [installing A-LiME](installation.md) and [choosing a model
backend](model_backends.md), run this from the repository root:

```bash
uv run python download_and_extract.py 10.1002/adma.202515906 \
    --digitization-method vlm --sources all
```

To use a PDF you already have, pass `--pdf path/to/paper.pdf` in place of
the DOI. The results go to `<provider>_LMB_image/<paper>/extracted_data.json`.
[Extract one paper](extract_paper.md) explains each option, and
[extracted_data.json](output_format.md) describes the output.

## Find your way

| If you want to… | Read |
|---|---|
| See what the corpus holds right now | [Extracted data summary](corpus-summary/index.md) |
| Extract data from one paper by giving an LLM chatbot a single prompt | [Extract with an LLM chatbot](chat_extraction.md) |
| Process many papers from a literature search | [Search and extract in bulk](bulk_search.md) |
| Keep a corpus growing without supervision | [Schedule extraction runs](automation.md) |
| Ask an agent to run extractions for you | [Use from Claude Code (MCP)](mcp.md) |
| Query results across papers | [Knowledge graph](knowledge_graph.md), [Unified observations](unified_observations.md) |
| Understand what happens to a paper | [Pipeline architecture](architecture.md) |
| Check how accurate figure digitization is | [Source-data benchmark](benchmark.md) |
| Bring older results up to the current schema | [Upgrade existing extractions](upgrading.md) |
| Work on the code | [Developer guide](development.md) |
