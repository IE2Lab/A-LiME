# Academic Paper Fetcher

Optional supplementary-material collection is available through the end-to-end
pipeline and the standalone `python -m libs.supplementary` command. It supports
Nature attachment discovery, validated downloads, manifests and independent
backfill. See [Supplementary-material collection](../../docs/supplementary_materials.md)
for commands, policies and current coverage. It is off by default and does not
yet extract scientific measurements from the supplementary files.

A Python script to extract academic papers from specific journals for given research topics using either the Crossref or OpenAlex API.

## 📋 Overview

This tool:
- ✅ Searches Crossref or OpenAlex for papers on specified topics
- ✅ Filters results to **only include papers from your specified journals**
- ✅ Filters by publication year range
- ✅ Extracts paper metadata (title, authors, DOI, year, publisher)
- ✅ Saves results to a CSV file
- ✅ Provides detailed logging and summary statistics

## 📁 Files

1. **config.py** - Configuration file (edit this to customize your search)
2. **oa_pipeline.py** - Main script (run this to fetch papers and check OA status)

## 🚀 Quick Start

### Step 1: Edit `config.py`

Modify these sections:

```python
"search_provider": "openalex",  # or "crossref"

"topics": [
    "machine learning",
    "deep learning",
    "natural language processing"
],

"journals": [
    "Nature",
    "Science",
    "IEEE Transactions on Pattern Analysis and Machine Intelligence"
],

"start_year": 2020,
"end_year": 2024
```

OpenAlex basic search works without a key for small requests. For a larger free
daily allowance, create a free OpenAlex key and expose it without committing it:

```bash
export OPENALEX_API_KEY="your-key"
```

### Step 2: Run the Script

```bash
cd libs/search-paper
python oa_pipeline.py
```

### Step 3: Check Results

- **CSV Output**: `processed/research_papers.csv`
- **Raw JSON**: `raw_json/` folder (for debugging)

## 📊 Output Format

The CSV file contains these columns:

| Column | Description |
|--------|-------------|
| search_provider | Search index used (`crossref` or `openalex`) |
| topic | Research topic searched |
| title | Paper title |
| journal | Journal name |
| year | Publication year |
| doi | Digital Object Identifier |
| publisher | Publisher name |
| authors | First 3 authors (semicolon separated) |
| is_oa | Whether Unpaywall reports the paper as Open Access |
| oa_status | Unpaywall OA category |
| oa_url | Preferred direct OA PDF URL when available |

When the end-to-end `run_search_and_extract.py` command is used with OpenAlex,
`oa_url` is downloaded directly and processed as a PDF. Crossref results keep
the existing Elsevier, Wiley, and Springer publisher routing.

## ⚙️ Configuration Options

```python
CONFIG = {
    "search_provider": "crossref", # "crossref" or "openalex"
    "openalex_api_key": None,       # or use OPENALEX_API_KEY
    "openalex_email": "you@example.com",
    "topics": [...],              # Topics to search
    "journals": [...],            # Journals to filter by
    "start_year": 2018,           # Min year
    "end_year": 2024,             # Max year
    "rows_per_topic": 100,        # Results per API call
    "output_csv": "filename.csv", # Output file name
    "api_timeout": 30,            # API timeout (seconds)
    "request_delay": 0.5          # Delay between API calls
}
```

## 📝 Example Configuration

### Search for AI/ML papers in top journals

```python
"topics": [
    "artificial intelligence",
    "machine learning",
    "deep learning"
],

"journals": [
    "Nature",
    "Science",
    "Nature Machine Intelligence",
    "IEEE Transactions on Pattern Analysis and Machine Intelligence"
]
```

### Search for medical research

```python
"topics": [
    "cancer research",
    "drug discovery",
    "immunotherapy"
],

"journals": [
    "Nature Medicine",
    "Cell",
    "JAMA",
    "The Lancet"
]
```

## 🔍 How It Works

1. **API Search**: Sends each topic to the configured Crossref or OpenAlex API
2. **Filtering**: Keeps only papers from your journal list + year range
3. **Extraction**: Extracts metadata (title, authors, DOI, etc.)
4. **Storage**: Saves raw JSON responses + final CSV
5. **Reporting**: Shows summary statistics

## ⚠️ Important Notes

### Journal Names Must Match Exactly
The journal names in your config must match the selected provider's database exactly:
- ❌ "Nature" ≠ "Nature Medicine" (these are different)
- ❌ "IEEE" ≠ "IEEE Transactions on Pattern Analysis"
- ✅ Use full journal names for accuracy

### API Rate Limiting
- Crossref and OpenAlex have usage limits
- OpenAlex returns at most 100 results per page; pagination is automatic
- The script includes a delay between requests (configurable)
- Don't set `rows_per_topic` too high

### Sample Sizes
- If you get 0 results, the journal name might not match exactly
- Try searching Crossref directly: https://crossref.org/
- Try searching OpenAlex directly: https://openalex.org/

## 📦 Requirements

```
requests
pandas
```

Install with:
```bash
pip install requests pandas
```

## 📊 Output Example

```
[2024-01-15 14:30:22] [INFO] ================================================================================
[2024-01-15 14:30:22] [INFO] ACADEMIC PAPER FETCHER
[2024-01-15 14:30:22] [INFO] ================================================================================
[2024-01-15 14:30:22] [INFO] Topics to search: 3
[2024-01-15 14:30:22] [INFO] Journals to filter: 4
[2024-01-15 14:30:22] [INFO] Year range: 2020 - 2024

[2024-01-15 14:30:22] [INFO] Topic 1/3: 'machine learning'
[2024-01-15 14:30:25] [INFO] ✓ Found 15 matching papers
[2024-01-15 14:30:25] [INFO]   Paper 1: Deep Learning for Pattern Recognition...

✓ SUCCESS: CSV file created
  Total papers: 42
  Output file: processed/research_papers.csv
  
Papers per journal:
  Nature: 8 papers
  Science: 12 papers
  IEEE Transactions...: 15 papers
  
Papers per year:
  2024: 10 papers
  2023: 15 papers
  2022: 12 papers
  2021: 5 papers
```

## 🐛 Troubleshooting

### Getting 0 results?
- Check journal names match exactly in Crossref
- Verify year range is correct
- Try fewer/broader topics
- Increase `rows_per_topic` in config

### API timeout errors?
- Increase `api_timeout` in config
- Reduce number of topics
- Check internet connection

### CSV not created?
- Check that at least 1 paper was found
- Verify permissions in `processed/` folder
- Check available disk space

## 📚 References

- Crossref API Docs: https://github.com/CrossRef/rest-api-doc
- OpenAlex API Docs: https://developers.openalex.org/
- Test API: https://api.crossref.org/works?query=machine+learning
- Test OpenAlex API: https://api.openalex.org/works?search=machine+learning

## 📄 License

Free to use and modify for research purposes.
