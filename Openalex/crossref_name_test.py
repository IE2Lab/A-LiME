import requests
from concurrent.futures import ThreadPoolExecutor

def test_journal_match(journal_name):
    url = "https://api.crossref.org/works"

    params = {
        "query.container-title": journal_name,
        "rows": 20
    }

    data = requests.get(url, params=params).json()

    journals = set()

    for item in data["message"]["items"]:
        title = item.get("container-title", [])
        if title:
            journals.add(title[0])

    return journals

journals = [
    "Nature Materials",
    "Nature Physics",
    "Nature Nanotechnology",
    "Nature Energy",
    "Nature Communications",
    "Science",
    "Science Advances",
    "Cell Reports Physical Science",

    "Advanced Materials",
    "Advanced Functional Materials",
    "Advanced Energy Materials",
    "Advanced Electronic Materials",
    "Advanced Science",
    "Small",
    "Nano Letters",
    "ACS Nano",
    "Nano Energy",
    "Materials Today",
    "Materials Horizons",
    "Matter",

    "Energy & Environmental Science",
    "Joule",
    "ChemSusChem",
    "Chemistry of Materials",
    "Journal of Materials Chemistry A",
    "Journal of Materials Chemistry C",
    "Materials Chemistry Frontiers",
    "Chemical Communications",

    "Solar Energy Materials and Solar Cells",
    "Progress in Photovoltaics",
    "Applied Energy",
    "Energy Storage Materials",
    "Journal of Power Sources",
    "Batteries & Supercaps",
    "Advanced Sustainable Systems",

    "Physical Review Letters",
    "Physical Review B",
    "Physical Review Materials",
    "Physical Review Applied",
    "Reviews of Modern Physics",
    "Applied Physics Letters",
    "Journal of Applied Physics",
    "AIP Advances",

    "2D Materials",
    "Nanotechnology",
    "Nanoscale",
    "Nanoscale Horizons",

    "Acta Materialia",
    "Scripta Materialia",
    "Materials Research Letters",
    "Journal of Alloys and Compounds",
    "Materials Science and Engineering A",
    "Materials Science and Engineering B",

    "Applied Surface Science",
    "Surface Science Reports",
    "Thin Solid Films",
    "Crystal Growth & Design"              ,
    "CrystEngComm",

    "Journal of Physical Chemistry C",
    "Journal of Physical Chemistry Letters",
    "ACS Applied Materials & Interfaces",
    "ACS Applied Energy Materials",

    "Semiconductor Science and Technology",
    "IEEE Transactions on Electron Devices"
]

# Trying to increase the result time taken
# with ThreadPoolExecutor(max_workers=1) as executor:
#     results = list(executor.map(test_journal_match,journals))




# for journal in journals:
#     print(f"\nSearching: {journal}")
#     matches = test_journal_match(journal)

#     if matches:
#         for m in matches:
#             print("->", m)
    
#     else:
#         print(" No match")

