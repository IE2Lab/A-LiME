#!/bin/bash

for dir in benchmarks/source_data/data/*/pred/ollama_qwen4_latest_panel; do
  slug=$(basename "$(dirname "$(dirname "$dir")")")   # 10.1038_s41467-026-74094-w
  [[ "$slug" == "10.1038_s41467-026-76381-y" ]] && continue   # already done as the test run
  doi="${slug/_//}"                                    # 10.1038/s41467-026-74094-w
  echo $slug
  uv run python download_and_extract.py "$doi" --figures-from "$dir" \
    --sources tables,text --supplementary extract \
    --llm-backend ollama --llm-model qwen4:latest --vlm-model ollama/qwen4:latest \
    --repair llm --repair-units llm 2>&1 | tee "reports/benchmark_rerun/$slug.log"
done
