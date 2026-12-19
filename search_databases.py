"""Scopus, Web of Science, IEEE Xplore and ACM Digital Library searches with the review's Boolean string.

Scopus and Web of Science need a subscription, so there are two ways to get their records:

1. API (needs a key in the environment; never stored in this repository)
     SCOPUS_API_KEY=... python3 search_databases.py api scopus
         Scopus Search API (dev.elsevier.com). Works from a subscribing institution's network
         (TU/e, or eduVPN); an institutional token, if you have one, goes in SCOPUS_INSTTOKEN.
     WOS_API_KEY=... python3 search_databases.py api wos
         Web of Science Starter API (developer.clarivate.com).
2. Export files from the web interfaces
     python3 search_databases.py import scopus data/search_exports/scopus_export.csv
         Scopus: run the query printed by `query scopus` in Advanced search, select all, Export → CSV,
         with "Citation information" and "Abstract & keywords".
     python3 search_databases.py import wos data/search_exports/wos_1.txt data/search_exports/wos_2.txt
         Web of Science Core Collection: run the query printed by `query wos` in Advanced search,
         Export → Tab delimited file, "Full record" (at most 1,000 records per file, so give all files).
     python3 search_databases.py import ieee data/search_exports/ieee_export.csv
         IEEE Xplore: paste the query printed by `query ieee` in Command Search (it searches all metadata),
         Export → Search Results → CSV.
     python3 search_databases.py import acm data/search_exports/acm_export.bib
         ACM Digital Library (The ACM Guide to Computing Literature): paste the query printed by `query acm`
         in the search box, select all results on each page (50 per page), Export Citations → BibTeX;
         give all files.

     python3 search_databases.py query scopus|wos|ieee|acm     prints the query string

Abstracts missing from the API results (the Scopus STANDARD view and the WoS Starter API give none) are taken
from OpenAlex by DOI.

Outputs
  data/search_exports/<db>_search_<date>.json   all records found, in a common format
  data/records_<db>.csv                         records not already in an earlier set (prefix S, W, E or M)
"""

import csv
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from search_openalex import CULTURE, ROAD, USERS, abstract, norm_title

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
EXPORTS = DATA / "search_exports"
HEADERS = {"User-Agent": "scoping-review-search/1.0 (python urllib)", "Accept": "application/json"}

QUERIES = {
    "scopus": f"TITLE-ABS-KEY{CULTURE} AND TITLE-ABS-KEY{USERS} AND TITLE-ABS-KEY{ROAD}",
    "wos": f"TS={CULTURE} AND TS={USERS} AND TS={ROAD}",
    "ieee": f"{CULTURE} AND {USERS} AND {ROAD}",
    "acm": " AND ".join(f"(Title:{t} OR Abstract:{t} OR Keyword:{t})" for t in (CULTURE, USERS, ROAD)),
}
PREFIX = {"scopus": "S", "wos": "W", "ieee": "E", "acm": "M"}
# Earlier sets, in the order they were searched; a record already in one of them is a duplicate
EARLIER = ["records_consensus.csv", "records_other_sources.csv", "records_openalex.csv", "records_chasing.csv",
           "records_wos.csv", "records_supplement.csv", "records_scopus.csv", "records_ieee.csv",
           "records_acm.csv"]
LANG = {"english": "en", "eng": "en"}


def request(url, headers, retries=5):
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit(f"HTTP {exc.code} from {url.split('?')[0]}: {exc.read()[:300]!r}")
    raise SystemExit(f"Request failed: {url.split('?')[0]}")


# ---------------------------------------------------------------- API searches

def api_scopus():
    key = os.environ.get("SCOPUS_API_KEY") or sys.exit("Set SCOPUS_API_KEY (from dev.elsevier.com).")
    headers = dict(HEADERS, **{"X-ELS-APIKey": key})
    if os.environ.get("SCOPUS_INSTTOKEN"):
        headers["X-ELS-Insttoken"] = os.environ["SCOPUS_INSTTOKEN"]
    records, cursor = [], "*"
    while True:
        params = {"query": QUERIES["scopus"], "count": 25, "cursor": cursor,
                  "field": "dc:title,dc:creator,prism:coverDate,prism:publicationName,prism:doi,dc:description,"
                           "subtypeDescription,eid"}
        page = request(f"https://api.elsevier.com/content/search/scopus?{urllib.parse.urlencode(params)}", headers)
        res = page["search-results"]
        entries = [e for e in res.get("entry", []) if "error" not in e]
        for e in entries:
            records.append({"title": e.get("dc:title", ""), "authors": e.get("dc:creator", ""),
                            "year": (e.get("prism:coverDate") or "")[:4], "venue": e.get("prism:publicationName", ""),
                            "doi": e.get("prism:doi", ""), "abstract": e.get("dc:description", ""),
                            "type": e.get("subtypeDescription", ""), "language": "",
                            "url": f"https://www.scopus.com/record/display.uri?eid={e.get('eid', '')}"})
        total = int(res["opensearch:totalResults"])
        print(f"  {len(records)} of {total}", flush=True)
        nxt = res.get("cursor", {}).get("@next")
        if not entries or len(records) >= total or not nxt:
            return records
        cursor = nxt
        time.sleep(0.5)


def api_wos():
    key = os.environ.get("WOS_API_KEY") or sys.exit("Set WOS_API_KEY (Web of Science Starter API).")
    headers = dict(HEADERS, **{"X-ApiKey": key})
    records, page_no = [], 1
    while True:
        params = {"db": "WOS", "q": QUERIES["wos"], "limit": 50, "page": page_no}
        page = request(f"https://api.clarivate.com/apis/wos-starter/v1/documents?{urllib.parse.urlencode(params)}",
                       headers)
        hits = page.get("hits", [])
        for h in hits:
            authors = (h.get("names") or {}).get("authors") or []
            src = h.get("source") or {}
            records.append({"title": h.get("title", ""),
                            "authors": (authors[0].get("displayName", "") if authors else "")
                            + (" et al." if len(authors) > 1 else ""),
                            "year": str(src.get("publishYear", "")), "venue": src.get("sourceTitle", ""),
                            "doi": (h.get("identifiers") or {}).get("doi", ""), "abstract": "",
                            "type": ";".join(h.get("types") or []), "language": "",
                            "url": (h.get("links") or {}).get("record", "")})
        total = page.get("metadata", {}).get("total", 0)
        print(f"  {len(records)} of {total}", flush=True)
        if not hits or len(records) >= total:
            return records
        page_no += 1
        time.sleep(0.5)


# ---------------------------------------------------------------- export files

def read_scopus_csv(paths):
    records = []
    for path in paths:
        for r in csv.DictReader(open(path, encoding="utf-8-sig")):
            names = r.get("Authors", "")  # 'Surname I.; ...' or, in newer exports, 'Surname I., Surname I.'
            authors = [a for a in re.split(r";\s*" if ";" in names else r"(?<=\.),\s*", names) if a]
            records.append({"title": r.get("Title", ""), "authors": (authors[0] if authors else "")
                            + (" et al." if len(authors) > 1 else ""),
                            "year": r.get("Year", ""), "venue": r.get("Source title", ""), "doi": r.get("DOI", ""),
                            "abstract": "" if r.get("Abstract", "").startswith("[No abstract") else r.get("Abstract", ""),
                            "type": r.get("Document Type", ""),
                            "language": r.get("Language of Original Document", ""), "url": r.get("Link", "")})
    return records


def read_wos_txt(paths):
    records = []
    for path in paths:
        text = open(path, encoding="utf-8-sig").read()
        for r in csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE):
            authors = [a for a in re.split(r";\s*", r.get("AF") or r.get("AU") or "") if a]
            records.append({"title": r.get("TI", ""), "authors": (authors[0] if authors else "")
                            + (" et al." if len(authors) > 1 else ""),
                            "year": r.get("PY", ""), "venue": r.get("SO", ""), "doi": r.get("DI", ""),
                            "abstract": r.get("AB", ""), "type": r.get("DT", ""), "language": r.get("LA", ""),
                            "url": f"https://www.webofscience.com/wos/woscc/full-record/{r.get('UT', '')}"})
    return records


def first_author(authors):
    return (authors[0] if authors else "") + (" et al." if len(authors) > 1 else "")


def read_ieee_csv(paths):
    records = []
    for path in paths:
        for r in csv.DictReader(open(path, encoding="utf-8-sig")):
            records.append({"title": r.get("Document Title", ""),
                            "authors": first_author([a for a in re.split(r";\s*", r.get("Authors", "")) if a]),
                            "year": r.get("Publication Year", ""), "venue": r.get("Publication Title", ""),
                            "doi": r.get("DOI", ""), "abstract": r.get("Abstract", ""),
                            "type": r.get("Document Identifier", ""), "language": "en",
                            "url": r.get("PDF Link", "") or (f"https://doi.org/{r['DOI']}" if r.get("DOI") else "")})
    return records


def bibtex_entries(text):
    """Split a BibTeX file into (type, {field: value}) pairs; values keep their inner braces stripped."""
    for m in re.finditer(r"@(\w+)\s*\{", text):
        i, depth = m.end(), 1
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body, fields = text[m.end():i - 1], {}
        for f in re.finditer(r"(\w+)\s*=\s*", body):
            j = f.end()
            if j < len(body) and body[j] == "{":
                k, d = j + 1, 1
                while k < len(body) and d:
                    d += {"{": 1, "}": -1}.get(body[k], 0)
                    k += 1
                value = body[j + 1:k - 1]
            else:
                value = re.match(r'"([^"]*)"|([^,\n]*)', body[j:]).group(0).strip('"')
            fields.setdefault(f.group(1).lower(), re.sub(r"\s+", " ", value.replace("{", "").replace("}", "")).strip())
        yield m.group(1).lower(), fields


def read_acm_bib(paths):
    records = []
    for path in paths:
        for kind, f in bibtex_entries(open(path, encoding="utf-8-sig").read()):
            records.append({"title": f.get("title", ""),
                            "authors": first_author([a for a in re.split(r"\s+and\s+", f.get("author", "")) if a]),
                            "year": f.get("year", ""), "venue": f.get("booktitle") or f.get("journal", ""),
                            "doi": f.get("doi", ""), "abstract": f.get("abstract", ""), "type": kind,
                            "language": "en", "url": f.get("url", "")})
    return records


READERS = {"scopus": read_scopus_csv, "wos": read_wos_txt, "ieee": read_ieee_csv, "acm": read_acm_bib}


# ---------------------------------------------------------------- common

def add_openalex_abstracts(records):
    """Fill in missing abstracts from OpenAlex, by DOI."""
    todo = [r for r in records if not r["abstract"] and r["doi"]]
    found = {}
    for i in range(0, len(todo), 40):
        batch = "|".join(f"https://doi.org/{r['doi']}" for r in todo[i:i + 40])
        q = urllib.parse.urlencode({"filter": f"doi:{batch}", "per-page": 50,
                                    "select": "doi,abstract_inverted_index,language"})
        for w in request(f"https://api.openalex.org/works?{q}", HEADERS)["results"]:
            found[(w.get("doi") or "").replace("https://doi.org/", "").lower()] = w
        time.sleep(1.0)
    for r in todo:
        w = found.get(r["doi"].lower())
        if w:
            r["abstract"] = abstract(w)
            r["language"] = r["language"] or w.get("language") or ""
    print(f"abstracts from OpenAlex: {sum(bool(found.get(r['doi'].lower())) for r in todo)} of {len(todo)} missing")


def known_records(db):
    titles, dois = set(), set()
    for name in EARLIER:
        if name == f"records_{db}.csv":
            break
        path = DATA / name
        if path.exists():
            for r in csv.DictReader(open(path, encoding="utf-8")):
                titles.add(norm_title(r["title"]))
                if r.get("doi"):
                    dois.add(r["doi"].lower())
    return titles, dois


def save(db, records, source):
    today = datetime.date.today().isoformat()
    for r in records:
        r["doi"] = r["doi"].strip().lower().replace("https://doi.org/", "")
        r["language"] = LANG.get(r["language"].strip().lower(), r["language"].strip().lower())
    # the same record exported twice (result pages that shifted between exports) counts once
    unique = {}
    for r in records:
        unique.setdefault(r["doi"] or id(r), r)
    records = list(unique.values())
    add_openalex_abstracts(records)
    (EXPORTS / f"{db}_search_{today}.json").write_text(
        json.dumps({"query": QUERIES[db], "date": today, "source": source, "results": records}), encoding="utf-8")
    titles, dois = known_records(db)
    rows, seen = [], set()
    for r in records:
        t = norm_title(r["title"])
        if not t or t in titles or t in seen or (r["doi"] and r["doi"] in dois):
            continue
        seen.add(t)
        rows.append({"n": f"{PREFIX[db]}{len(rows) + 1}", "title": r["title"], "authors": r["authors"],
                     "year": r["year"], "venue": r["venue"], "citations": "", "url": r["url"], "doi": r["doi"],
                     "type": r["type"], "language": r["language"], "abstract": r["abstract"]})
    path = DATA / f"records_{db}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["n", "title", "authors", "year", "venue", "citations", "url", "doi", "type",
                                          "language", "abstract"])
        w.writeheader()
        w.writerows(rows)
    print(f"{db}: {len(records)} records, {len(rows)} new after removing duplicates -> {path.name}")


def main():
    mode, db, *files = sys.argv[1:] + [""] * (2 - len(sys.argv[1:]))
    if db not in QUERIES:
        sys.exit(__doc__)
    if mode == "query":
        print(QUERIES[db])
    elif mode == "api" and db in ("scopus", "wos"):
        print(f"{db} query: {QUERIES[db]}")
        save(db, api_scopus() if db == "scopus" else api_wos(), "api")
    elif mode == "import" and files:
        save(db, READERS[db](files), "export: " + ", ".join(
            Path(f).name for f in files))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
