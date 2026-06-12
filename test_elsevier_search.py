import requests
import json
from crawling.elsevier_search import get_doi_from_elsevier_search

api_key = open('api_key.txt').read().strip()

# Get list of DOIs
doi_list = get_doi_from_elsevier_search(api_key, query='KEY(metal organic framework)')

# Make request
response = requests.get(
    'https://api.elsevier.com/content/search/scopus',
    headers={'X-ELS-APIKey': api_key},
    params={'query': 'particle physics', 'count': 10}
)

# Convert to readable format
data = response.json()
papers = data['search-results']['entry']

print(f"Found {data['search-results']['opensearch:totalResults']} papers\n")

for i, paper in enumerate(papers, 1):
    print(f"{i}. {paper['dc:title']}")
    print(f"   Author: {paper['dc:creator']}")
    print(f"   DOI: {paper['prism:doi']}")
    print()

print(doi_list)