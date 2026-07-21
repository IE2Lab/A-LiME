# A-LiME Workflow Mind Map

```mermaid
mindmap
  root((A-LiME Workflow))
    Inputs
      Research topics / queries
      DOI lists
      Journal / year filters
      API keys
        Elsevier API
        OpenAI API
    Discovery
      Crossref search
      OpenAlex search
      Elsevier search
      Springer / Wiley download paths
    Candidate Selection
      Filter by journal
      Filter by year
      Filter by OA / citations / language
      Save raw JSON results
    Acquisition
      Download XML / HTML / PDF
      Download figures and images
      Save publisher-specific outputs
        elsevier_LMB_xml
        elsevier_LMB_image
        springer_LMB_html
        wiley_LMB_image
    Processing
      Parse paper structure
      Extract metadata
      Extract captions
      Preprocess text and tables
      Normalize figure files
    Mining / Extraction
      CaptionMiner
      ResultMiner
      ExperimentalMiner
      Merge modules
      Generate structured summaries
    Outputs
      extracted_data.json
      metadata.json
      captions.json
      downloaded.json
      failed.json
      CSV reports
      logs
```

## What this workspace is doing in plain English

1. It searches for scientific papers from multiple sources.
2. It filters and selects papers that match the research criteria.
3. It downloads the paper content and associated figures.
4. It parses the text, captions, and experimental sections.
5. It uses mining modules to extract useful structured information.
6. It saves the results as JSON, CSV, and logs for downstream use.
