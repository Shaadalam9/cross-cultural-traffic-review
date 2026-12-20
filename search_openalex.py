"""Database search and citation chasing in OpenAlex.

1. search:  runs the review's Boolean string over titles and abstracts in OpenAlex and saves every record.
2. supplement: runs a second string with culture terms the first one lacked (international comparison,
            nationality, immigrants, ethnic groups and similar) and keeps the records the earlier searches missed.
3. crowd: runs a third string for studies that used crowdsourcing (crowdsourcing platforms, YouTube or dashcam
            video, street-level imagery) to compare road users across countries, and keeps the records the earlier
            searches missed. Added on 2026-12-19, because such studies often describe a multi-country sample
            without the culture terms of the main string.
4. chase:   for every included source, collects the works it cites (backward) and the works citing it
            (forward), keeps those whose title or abstract matches the same culture and road-user terms,
            and saves them.

Outputs
  data/search_exports/openalex_search_<date>.json      raw OpenAlex records of the search
  data/search_exports/openalex_chasing_<date>.json     raw OpenAlex records found by citation chasing
  data/records_openalex.csv                             search records not already in an earlier set
  data/records_chasing.csv                              chasing records not already in an earlier set
  data/search_exports/openalex_supplement_<date>.json  raw OpenAlex records of the supplementary search
  data/records_supplement.csv                           supplementary records not already in an earlier set
  data/search_exports/openalex_crowd_<date>.json       raw OpenAlex records of the crowdsourcing search
  data/records_crowdsourcing.csv                        crowdsourcing records not already in an earlier set

Run:  python3 search_openalex.py search
      python3 search_openalex.py chase      (after the included sources are known)
      python3 search_openalex.py supplement
      python3 search_openalex.py crowd
"""

import csv
import datetime
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
EXPORTS = DATA / "search_exports"
HEADERS = {"User-Agent": "scoping-review-search/1.0 (python urllib)"}
API = "https://api.openalex.org/works"

CULTURE = ('("cross-cultural" OR "cross-national" OR intercultural OR "between countries" OR "multi-country" OR '
           '"national culture" OR "traffic safety culture" OR "road safety culture" OR "traffic climate" OR '
           '"cultural differences" OR "cultural dimensions")')
USERS = ('(pedestrian OR pedestrians OR driver OR drivers OR cyclist OR cyclists OR motorcyclist OR motorcyclists OR '
         '"road user" OR "road users" OR "automated vehicle" OR "automated vehicles" OR "autonomous vehicle" OR '
         '"autonomous vehicles")')
ROAD = '(traffic OR road OR crossing OR driving OR "road safety")'
QUERY = f"{CULTURE} AND {USERS} AND {ROAD}"
# Culture terms added after the first searches, so that comparisons described without the words "cross-cultural"
# or "culture" (for example nationality, immigrant drivers or ethnic groups) are also found
CULTURE_EXTRA = ('("international comparison" OR "country differences" OR "differences between countries" OR '
                 '"across countries" OR "cross-country" OR nationality OR "cultural factors" OR "cultural background" OR '
                 'immigrant OR migrant OR (ethnic AND (behaviour OR behavior OR attitudes OR norms OR perception)))')
QUERY_SUPPLEMENT = f"{CULTURE_EXTRA} AND {USERS} AND {ROAD} AND NOT {CULTURE}"
# Crowdsourced participants or data, combined with the road-user and road blocks and a block for countries
CROWD = ('(crowdsourcing OR crowdsourced OR "crowd-sourced" OR "Mechanical Turk" OR MTurk OR Prolific OR Appen OR '
         'CrowdFlower OR "Figure Eight" OR YouTube OR dashcam OR "dash cam" OR "dashboard camera" OR "Street View" OR '
         'Mapillary)')
COUNTRIES = "(countries OR nationality OR nationalities OR worldwide OR international OR cultural OR culture)"
QUERY_CROWD = f"{CROWD} AND {USERS} AND {ROAD} AND {COUNTRIES}"
FIELDS = ("id,doi,title,display_name,publication_year,type,language,authorships,primary_location,"
          "abstract_inverted_index,referenced_works,cited_by_count")

# The same concepts as regular expressions, to filter records found by citation chasing
RE_CULTURE = re.compile(r"cross[- ]cultur|cross[- ]national|intercultur|between countries|multi[- ]country|"
                        r"national culture|safety culture|traffic climate|cultural differen|cultural dimension|"
                        r"\bcountries\b", re.I)
RE_USERS = re.compile(r"pedestrian|driver|cyclist|motorcycl|road user|automated vehicle|autonomous vehicle|"
                      r"self-driving", re.I)
RE_ROAD = re.compile(r"traffic|road|crossing|driving", re.I)


def get(params, retries=6):
    url = f"{API}?{urllib.parse.urlencode(params)}"
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            # OpenAlex limits heavy Boolean searches to one request a second (429, sometimes 401)
            if exc.code in (401, 429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise
        except urllib.error.URLError:
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"OpenAlex request failed: {url}")


def fetch_all(filter_str):
    works, number = [], 1
    while True:
        page = get({"filter": filter_str, "per-page": 200, "page": number, "select": FIELDS})
        works += page["results"]
        print(f"  {len(works)} of {page['meta']['count']}", flush=True)
        time.sleep(1.5)
        if not page["results"] or len(works) >= page["meta"]["count"]:
            return works
        number += 1


def abstract(work):
    inv = work.get("abstract_inverted_index") or {}
    pos = {i: w for w, idx in inv.items() for i in idx}
    return " ".join(pos[i] for i in sorted(pos))


def norm_title(title):
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def row(work, n):
    auth = work.get("authorships") or []
    first = auth[0]["author"]["display_name"] if auth else ""
    loc = (work.get("primary_location") or {}).get("source") or {}
    return {"n": n, "title": work.get("display_name") or "", "authors": first + (" et al." if len(auth) > 1 else ""),
            "year": work.get("publication_year") or "", "venue": loc.get("display_name") or "",
            "citations": work.get("cited_by_count", 0), "url": work["id"],
            "doi": (work.get("doi") or "").replace("https://doi.org/", ""), "type": work.get("type") or "",
            "language": work.get("language") or "", "abstract": abstract(work)}


EARLIER = {"records_openalex.csv": ("records_consensus.csv", "records_other_sources.csv"),
           "records_chasing.csv": ("records_consensus.csv", "records_other_sources.csv", "records_openalex.csv"),
           "records_supplement.csv": ("records_consensus.csv", "records_other_sources.csv", "records_openalex.csv",
                                      "records_chasing.csv", "records_wos.csv", "records_scopus.csv"),
           "records_crowdsourcing.csv": ("records_consensus.csv", "records_other_sources.csv", "records_openalex.csv",
                                         "records_chasing.csv", "records_wos.csv", "records_scopus.csv",
                                         "records_supplement.csv", "records_ieee.csv", "records_acm.csv")}


def known_records(target):
    """Titles and DOIs of records in the sets searched before `target`, used to remove duplicates."""
    titles, dois = set(), set()
    for name in EARLIER[target]:
        path = DATA / name
        if path.exists():
            for r in csv.DictReader(open(path, encoding="utf-8")):
                titles.add(norm_title(r["title"]))
                if r.get("doi"):
                    dois.add(r["doi"].lower())
    cr = DATA / "crossref_metadata.csv"
    if cr.exists():
        dois |= {r["doi"].lower() for r in csv.DictReader(open(cr, encoding="utf-8")) if r["doi"]}
    return titles, dois


def write_records(path, works, prefix):
    titles, dois = known_records(path.name)
    rows, seen = [], set()
    for w in works:
        t = norm_title(w.get("display_name"))
        doi = (w.get("doi") or "").replace("https://doi.org/", "").lower()
        if not t or t in titles or t in seen or (doi and doi in dois):
            continue
        seen.add(t)
        rows.append(row(w, f"{prefix}{len(rows) + 1}"))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(works)} records, {len(rows)} new after removing duplicates -> {path.name}")


def search():
    today = datetime.date.today().isoformat()
    print(f"OpenAlex search: {QUERY}")
    works = fetch_all(f"title_and_abstract.search:{QUERY}")
    (EXPORTS / f"openalex_search_{today}.json").write_text(
        json.dumps({"query": QUERY, "date": today, "results": works}), encoding="utf-8")
    write_records(DATA / "records_openalex.csv", works, "O")


def supplement():
    today = datetime.date.today().isoformat()
    print(f"OpenAlex supplementary search: {QUERY_SUPPLEMENT}")
    works = fetch_all(f"title_and_abstract.search:{QUERY_SUPPLEMENT}")
    (EXPORTS / f"openalex_supplement_{today}.json").write_text(
        json.dumps({"query": QUERY_SUPPLEMENT, "date": today, "results": works}), encoding="utf-8")
    write_records(DATA / "records_supplement.csv", works, "A")


def crowd():
    today = datetime.date.today().isoformat()
    print(f"OpenAlex crowdsourcing search: {QUERY_CROWD}")
    works = fetch_all(f"title_and_abstract.search:{QUERY_CROWD}")
    (EXPORTS / f"openalex_crowd_{today}.json").write_text(
        json.dumps({"query": QUERY_CROWD, "date": today, "results": works}), encoding="utf-8")
    write_records(DATA / "records_crowdsourcing.csv", works, "G")


def included_dois():
    path = DATA / "crossref_metadata.csv"
    return sorted({r["doi"] for r in csv.DictReader(open(path, encoding="utf-8")) if r["doi"]})


def chase():
    today = datetime.date.today().isoformat()
    seeds = []
    dois = included_dois()
    for i in range(0, len(dois), 40):
        batch = "|".join(f"https://doi.org/{d}" for d in dois[i:i + 40])
        seeds += get({"filter": f"doi:{batch}", "per-page": 200, "select": "id,referenced_works"})["results"]
    print(f"{len(seeds)} of {len(dois)} included sources found in OpenAlex")
    backward = sorted({w for s in seeds for w in s.get("referenced_works") or []})
    found = []
    for i in range(0, len(backward), 50):
        ids = "|".join(w.rsplit("/", 1)[-1] for w in backward[i:i + 50])
        found += get({"filter": f"openalex:{ids}", "per-page": 200, "select": FIELDS})["results"]
        time.sleep(0.5)
    print(f"backward: {len(backward)} cited works fetched")
    n_back = len(found)
    for i in range(0, len(seeds), 20):
        ids = "|".join(s["id"].rsplit("/", 1)[-1] for s in seeds[i:i + 20])
        found += fetch_all(f"cites:{ids}")
    print(f"forward: {len(found) - n_back} citing works fetched")
    keep = [w for w in found
            if (text := f"{w.get('display_name') or ''} {abstract(w)}")
            and RE_CULTURE.search(text) and RE_USERS.search(text) and RE_ROAD.search(text)]
    print(f"{len(keep)} of {len(found)} chased works match the culture, road-user and road terms")
    (EXPORTS / f"openalex_chasing_{today}.json").write_text(
        json.dumps({"date": today, "seeds": [s["id"] for s in seeds], "results": keep}), encoding="utf-8")
    write_records(DATA / "records_chasing.csv", keep, "C")


if __name__ == "__main__":
    {"search": search, "chase": chase, "supplement": supplement, "crowd": crowd}[sys.argv[1]]()
