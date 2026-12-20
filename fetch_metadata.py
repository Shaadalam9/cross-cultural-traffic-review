"""Look up DOI, full author list and publication details on Crossref for every included source.

Matches on title; a match is accepted when the Crossref title is identical (similarity >= 0.97), or
near-identical (>= 0.9) with the year differing by at most one. Results are cached in
data/crossref_metadata.csv; rows already there are not fetched again.
For sources that Crossref does not match, or where Crossref lists no authors, the full author list and a
landing-page link are taken from OpenAlex (columns oa_authors and url).
analysis.py reads that file to write the bibliography.

Run:  python fetch_metadata.py
      python fetch_metadata.py --new-only   (only sources not yet in the cache; skips retrying OpenAlex for cached rows)
"""

import csv
import difflib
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
OUT = DATA / "crossref_metadata.csv"
FIELDS = ["n", "title", "year", "match", "similarity", "doi", "authors", "container", "volume", "issue",
          "pages", "type", "publisher", "crossref_title", "crossref_year", "url", "oa_authors"]
HEADERS = {"User-Agent": "scoping-review-metadata/1.0 (python urllib)"}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


SETS = [("records_consensus.csv", "screening_title_abstract.csv"),
        ("records_openalex.csv", "screening_title_abstract_openalex.csv"),
        ("records_chasing.csv", "screening_title_abstract_chasing.csv"),
        ("records_scopus.csv", "screening_title_abstract_scopus.csv"),
        ("records_wos.csv", "screening_title_abstract_wos.csv"),
        ("records_supplement.csv", "screening_title_abstract_supplement.csv"),
        ("records_ieee.csv", "screening_title_abstract_ieee.csv"),
        ("records_acm.csv", "screening_title_abstract_acm.csv"),
        ("records_crowdsourcing.csv", "screening_title_abstract_crowdsourcing.csv")]


def included_sources():
    res = {r["n"]: r["decision"] for r in read_csv(DATA / "screening_resolutions.csv")}
    rows, consensus = [], {}
    for rec_file, dec_file in SETS:
        if not (DATA / dec_file).exists():
            continue
        records = {r["n"]: r for r in read_csv(DATA / rec_file)}
        if rec_file == "records_consensus.csv":
            consensus = records
        for d in read_csv(DATA / dec_file):
            if res.get(d["n"], d["decision"]) == "INCLUDE":
                rows.append(records[d["n"]])
    records = consensus
    rows += [r for r in read_csv(DATA / "records_other_sources.csv") if r["decision"] == "INCLUDE"]
    # excluded records that the text still cites
    rows += [records[n] for n in ("14",)]
    return rows


def norm(text):
    return re.sub(r"\W+", " ", text.lower()).strip()


def item_fields(it, sim, ok):
    ct = (it.get("title") or [""])[0]
    cy = ((it.get("issued") or {}).get("date-parts") or [[None]])[0][0]
    authors = " and ".join(
        f"{a.get('family', '')}, {a.get('given', '')}".strip(", ") if a.get("family") else a.get("name", "")
        for a in it.get("author", []))
    return {"match": "yes" if ok else "no", "similarity": f"{sim:.3f}", "doi": it.get("DOI", "") if ok else "",
            "authors": authors if ok else "", "container": (it.get("container-title") or [""])[0] if ok else "",
            "volume": it.get("volume", "") if ok else "", "issue": it.get("issue", "") if ok else "",
            "pages": it.get("page", "") if ok else "", "type": it.get("type", "") if ok else "",
            "publisher": it.get("publisher", "") if ok else "", "crossref_title": ct, "crossref_year": cy or ""}


def lookup_doi(doi, title):
    """Look up a DOI already known from the search; accepted when the Crossref title matches."""
    url = f"https://api.crossref.org/works/{urllib.parse.quote(doi)}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
            it = json.load(r)["message"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    ct = (it.get("title") or [""])[0]
    sim = difflib.SequenceMatcher(None, norm(title), norm(ct)).ratio()
    return item_fields(it, sim, sim >= 0.8)


def lookup(title, year):
    q = urllib.parse.urlencode({"query.bibliographic": title, "rows": 5,
                                "select": "DOI,title,author,container-title,volume,issue,page,type,publisher,issued"})
    with urllib.request.urlopen(urllib.request.Request(f"https://api.crossref.org/works?{q}", headers=HEADERS),
                                timeout=30) as r:
        items = json.load(r)["message"]["items"]
    best = None
    for it in items:
        ct = (it.get("title") or [""])[0]
        sim = difflib.SequenceMatcher(None, norm(title), norm(ct)).ratio()
        cy = ((it.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        if best is None or sim > best[0]:
            best = (sim, it, ct, cy)
    if best is None:
        return {"match": "none", "similarity": ""}
    sim, it, ct, cy = best
    ok = sim >= 0.97 or (sim >= 0.9 and (cy is None or not year or abs(int(cy) - int(year)) <= 1))
    authors = " and ".join(
        f"{a.get('family', '')}, {a.get('given', '')}".strip(", ") if a.get("family") else a.get("name", "")
        for a in it.get("author", []))
    return {"match": "yes" if ok else "no", "similarity": f"{sim:.3f}", "doi": it.get("DOI", "") if ok else "",
            "authors": authors if ok else "", "container": (it.get("container-title") or [""])[0] if ok else "",
            "volume": it.get("volume", "") if ok else "", "issue": it.get("issue", "") if ok else "",
            "pages": it.get("page", "") if ok else "", "type": it.get("type", "") if ok else "",
            "publisher": it.get("publisher", "") if ok else "", "crossref_title": ct, "crossref_year": cy or ""}


PARTICLES = {"de", "van", "der", "von", "den", "da", "del", "la", "le", "di", "dos", "das", "du"}


def oa_name(display_name):
    """'Jan van der Berg' -> 'van der Berg, Jan' (BibTeX order)."""
    parts = display_name.replace(",", " ").split()  # some repositories give 'Surname, Given,' already
    if len(parts) < 2:
        return display_name
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in PARTICLES:
        i -= 1
    return f"{' '.join(parts[i:])}, {' '.join(parts[:i])}"


def openalex_lookup(title):
    """Landing page (publisher or repository) and full author list of the work in OpenAlex."""
    q = urllib.parse.urlencode({"filter": f"title.search:{re.sub(r'[^A-Za-z0-9 ]', ' ', title)}", "per-page": 5,
                                "select": "id,display_name,primary_location,best_oa_location,authorships"})
    for wait in (2, 15, 45):  # OpenAlex rate limit (429): pace requests, wait and retry
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.openalex.org/works?{q}",
                                                               headers=HEADERS), timeout=30) as r:
                items = json.load(r)["results"]
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
    else:
        raise RuntimeError("OpenAlex rate limit")
    for it in items:
        if difflib.SequenceMatcher(None, norm(title), norm(it.get("display_name") or "")).ratio() >= 0.9:
            authors = " and ".join(oa_name(a["author"]["display_name"]) for a in it.get("authorships") or [])
            for loc in (it.get("best_oa_location"), it.get("primary_location")):
                if loc and (loc.get("landing_page_url") or loc.get("pdf_url")):
                    return loc.get("landing_page_url") or loc.get("pdf_url"), authors
            return it["id"], authors
    return "", ""


def needs_openalex(row):
    return row["match"] != "yes" or not row.get("authors")


def save(rows, cache):
    """Write the processed rows plus cached rows not processed yet, so an interrupted run loses nothing."""
    done = {r["n"] for r in rows}
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows + [r for n, r in cache.items() if n not in done])


def main():
    cache = {r["n"]: r for r in read_csv(OUT)} if OUT.exists() else {}
    rows = []
    for i, src in enumerate(included_sources()):
        if i and i % 25 == 0:
            save(rows, cache)
        if src["n"] in cache:
            row = cache[src["n"]]
            if needs_openalex(row) and not row.get("oa_authors") and "--new-only" not in sys.argv:
                try:
                    url, row["oa_authors"] = openalex_lookup(src["title"])
                    if row["match"] != "yes":
                        row["url"] = row.get("url") or url
                    time.sleep(1.0)
                except Exception as exc:
                    print(f"{src['n']}: OpenAlex lookup failed ({exc})")
            rows.append(row)
            continue
        found = None
        for wait in (0, 5, 20, 60):  # back off when Crossref rate-limits
            time.sleep(wait)
            try:
                found = None
                if src.get("doi"):
                    found = lookup_doi(src["doi"], src["title"])
                if not found or found["match"] != "yes":
                    found = lookup(src["title"], src["year"])
                break
            except Exception as exc:  # network errors: retry, then leave for the next run
                print(f"{src['n']}: lookup failed ({exc})")
        if found is None:
            continue
        row = {"n": src["n"], "title": src["title"], "year": src["year"], **found}
        if needs_openalex(row):
            try:
                url, row["oa_authors"] = openalex_lookup(src["title"])
                if row["match"] != "yes":
                    row["url"] = url
            except Exception as exc:
                print(f"{src['n']}: OpenAlex lookup failed ({exc})")
        rows.append(row)
        print(f"{src['n']:>4} {row['match']:>4} {row['similarity']:>5} {row.get('doi', '')}  {src['title'][:70]}")
        time.sleep(1.0)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"{sum(r['match'] == 'yes' for r in rows)} of {len(rows)} sources matched; written to {OUT.name}")


if __name__ == "__main__":
    main()
