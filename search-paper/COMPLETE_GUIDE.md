# 🎓 Open Access Paper Pipeline

**Complete solution to find Open Access papers from Crossref + Unpaywall**

```
Search Crossref (any journal)
    ↓ Get DOIs
    ↓ Check with Unpaywall API
    ↓ Filter: Year, OA Status
    ↓ Output: OA DOIs + metadata
```

## 📋 What This Does

1. **Searches Crossref** for papers on your topics
2. **Filters by journals** and year range
3. **Checks each paper's OA status** using Unpaywall API
4. **Outputs 3 files:**
   - ✅ `open_access_papers.csv` - Full OA papers with metadata
   - ✅ `oa_dois_only.txt` - Just the DOIs (one per line)
   - ✅ `all_papers_checked.csv` - All papers + OA status

---

## 🚀 Quick Start

### Step 1: Get Unpaywall Email API Key

**The Unpaywall API requires your email address:**

1. Visit: https://unpaywall.org/products/api
2. Enter your email address
3. They'll send you confirmation (check spam folder too!)
4. You now have access to the free API

**Why email?** Unpaywall uses it to track usage and ensure fair use.

### Step 2: Update `config_complete.py`

```python
CONFIG = {
    "topics": [
        "machine learning",
        "deep learning",
        "neural networks"
    ],
    
    "journals": [
        "Neural Networks",
        "Machine Learning",
        "Deep Learning"
        # Leave empty [] to search ALL journals
    ],
    
    "start_year": 2018,
    "end_year": 2024,
    
    # 🔴 IMPORTANT: Add your email here!
    "unpaywall_email": "your.email@example.com",
    
    "filter_only_oa": True  # Only output OA papers
}
```

### Step 3: Run the Pipeline

```bash
# Use the complete config
cp config_complete.py config.py

# Run the pipeline
python3 oa_pipeline.py
```

### Step 4: Check Results

```bash
# View OA papers
cat processed/open_access_papers.csv

# View just DOIs
cat processed/oa_dois_only.txt

# Count OA papers
wc -l processed/oa_dois_only.txt
```

---

## 📊 Output Files

### 1. `open_access_papers.csv`

Complete data for OA papers:

```
topic,title,journal,year,doi,publisher,authors,is_oa,oa_status,oa_url
machine learning,Paper Title,Neural Networks,2022,10.1234/xyz,Publisher,Author1; Author2,true,gold,https://...
```

### 2. `oa_dois_only.txt`

Just the DOIs (great for bulk downloads):

```
10.1234/abc
10.1234/def
10.1234/ghi
```

Use with:
```bash
# Download using Unpaywall URLs
while read doi; do
    curl -s "https://api.unpaywall.org/v2/$doi?email=YOUR_EMAIL" | jq '.best_oa_location.url'
done < oa_dois_only.txt
```

### 3. `all_papers_checked.csv`

All papers including closed access:

```
is_oa,oa_status
true,gold
false,closed
true,hybrid
```

---

## 🔍 Understanding OA Status

Unpaywall returns these statuses:

| Status | Meaning | Free? |
|--------|---------|-------|
| `gold` | In open access journal | ✅ Yes |
| `hybrid` | Open access in subscription journal | ✅ Yes |
| `bronze` | Free but may have restrictions | ⚠️ Maybe |
| `green` | Free via preprint/repository | ✅ Yes |
| `closed` | Behind paywall | ❌ No |

---

## 📈 Example Results

```
[2024-06-12 14:00:00] OPEN ACCESS PAPER PIPELINE

STEP 1: Search Crossref for papers
STEP 2: Check Unpaywall for Open Access status
STEP 3: Filter and output results

================================================================================
OPEN ACCESS STATUS
================================================================================
✓ Open Access: 28 papers (57%)
✗ Closed Access: 15 papers (31%)
? Unknown/Error: 5 papers (12%)

================================================================================
SAVING RESULTS
================================================================================
✓ All papers CSV: processed/all_papers_checked.csv
✓ OA papers CSV: processed/open_access_papers.csv
✓ OA DOIs list: processed/oa_dois_only.txt

================================================================================
STATISTICS
================================================================================

OA Status Summary:
  gold: 15
  hybrid: 8
  green: 5
  closed: 15
  unknown: 5

OA Papers by Journal:
  Neural Networks: 8
  Machine Learning: 6
  Deep Learning: 5
  Natural Language Processing: 4

OA Papers by Year:
  2024: 7
  2023: 6
  2022: 8
  2021: 4
  2020: 3
```

---

## 🎯 Use Cases

### Find OA papers in top journals
```python
"journals": [
    "Nature",
    "Science",
    "Neural Networks",
    "Machine Learning"
]
```

### Search all journals for a topic
```python
"journals": []  # Empty = search all journals
```

### Find recent OA papers only
```python
"start_year": 2023,
"end_year": 2024
```

### Exclude closed access papers
```python
"filter_only_oa": True
```

---

## ⚙️ Advanced Options

### Rate Limiting
Adjust the delay between API calls:
```python
"request_delay": 1.0  # More delay = safer
```

### Timeout
Increase if API is slow:
```python
"api_timeout": 60  # Seconds
```

### Number of Results
Get more papers per topic:
```python
"rows_per_topic": 200  # Max is usually 1000
```

---

## 🐛 Troubleshooting

### "Unpaywall check failed"
- Make sure you added your email to config
- Check your internet connection
- Unpaywall API might be temporarily down

### "No papers found"
- Check journal names match Crossref exactly
- Try with `"journals": []` (all journals)
- Increase `rows_per_topic`

### Slow performance
- Too many papers? Reduce `rows_per_topic`
- Too many topics? Remove some
- Increase `request_delay` slightly if API rate limits

### DOI not in Unpaywall
- Not all DOIs in Crossref are in Unpaywall database
- These show as `oa_status: not_found`

---

## 📚 References

### APIs Used
- **Crossref API**: https://github.com/CrossRef/rest-api-doc
- **Unpaywall API**: https://unpaywall.org/products/api

### Test Commands
```bash
# Test Crossref
curl "https://api.crossref.org/works?query=machine+learning&rows=1"

# Test Unpaywall
curl "https://api.unpaywall.org/v2/10.1371/journal.pone.0000000?email=your@email.com"
```

---

## 💡 Tips & Tricks

### Combine with Other Tools

**Download all OA PDFs:**
```bash
# Using Unpaywall OA URLs
while read doi; do
    url=$(curl -s "https://api.unpaywall.org/v2/$doi?email=YOUR_EMAIL" | jq -r '.best_oa_location.url')
    if [ ! -z "$url" ]; then
        curl -o "$doi.pdf" "$url"
    fi
done < oa_dois_only.txt
```

**Search OA papers offline:**
```bash
grep "machine learning" processed/open_access_papers.csv
```

**Get statistics:**
```bash
python3 << 'PYTHON'
import pandas as pd
df = pd.read_csv('processed/open_access_papers.csv')
print(df.groupby('oa_status')['doi'].count())
print(f"\nTotal OA papers: {len(df)}")
PYTHON
```

---

## 📝 License

Free to use for research and educational purposes.

---

## 🤝 Support

If you find issues:
1. Check the API documentation links
2. Run `find_journals.py` to verify journal names
3. Test Unpaywall API directly with your email
4. Check log messages for error details

Happy researching! 🎓
