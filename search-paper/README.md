# Academic Paper Fetcher

A Python script to extract academic papers from specific journals for given research topics using the Crossref API.

## 📋 Overview

This tool:
- ✅ Searches the Crossref API for papers on specified topics
- ✅ Filters results to **only include papers from your specified journals**
- ✅ Filters by publication year range
- ✅ Extracts paper metadata (title, authors, DOI, year, publisher)
- ✅ Saves results to a CSV file
- ✅ Provides detailed logging and summary statistics

## 📁 Files

1. **config.py** - Configuration file (edit this to customize your search)
2. **fetch_papers.py** - Main script (run this to fetch papers)

## 🚀 Quick Start

### Step 1: Edit `config.py`

Modify these sections:

```python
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

### Step 2: Run the Script

```bash
python fetch_papers.py
```

### Step 3: Check Results

- **CSV Output**: `processed/research_papers.csv`
- **Raw JSON**: `raw_json/` folder (for debugging)

## 📊 Output Format

The CSV file contains these columns:

| Column | Description |
|--------|-------------|
| topic | Research topic searched |
| title | Paper title |
| journal | Journal name |
| year | Publication year |
| doi | Digital Object Identifier |
| publisher | Publisher name |
| authors | First 3 authors (semicolon separated) |

## ⚙️ Configuration Options

```python
CONFIG = {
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

1. **API Search**: Sends each topic to Crossref API
2. **Filtering**: Keeps only papers from your journal list + year range
3. **Extraction**: Extracts metadata (title, authors, DOI, etc.)
4. **Storage**: Saves raw JSON responses + final CSV
5. **Reporting**: Shows summary statistics

## ⚠️ Important Notes

### Journal Names Must Match Exactly
The journal names in your config must match the Crossref database exactly:
- ❌ "Nature" ≠ "Nature Medicine" (these are different)
- ❌ "IEEE" ≠ "IEEE Transactions on Pattern Analysis"
- ✅ Use full journal names for accuracy

### API Rate Limiting
- Crossref is free but has rate limits
- The script includes a delay between requests (configurable)
- Don't set `rows_per_topic` too high

### Sample Sizes
- If you get 0 results, the journal name might not match exactly
- Try searching Crossref directly: https://crossref.org/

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
- Test API: https://api.crossref.org/works?query=machine+learning

## 📄 License

Free to use and modify for research purposes.
