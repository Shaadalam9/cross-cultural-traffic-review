"""Download the WHO estimate of the road traffic death rate per country.

Source: WHO Global Health Observatory, indicator RS_198 "Estimated road traffic death rate (per 100 000
population)", both sexes, latest year available. Country names are converted to the short names used in the
charted data (for example 'United States of America' -> 'USA').

Output
  data/who_road_death_rates.csv    iso3, country, year, deaths_per_100k

Run:  python3 fetch_who.py
"""

import csv
import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "who_road_death_rates.csv"
API = "https://ghoapi.azureedge.net/api"
HEADERS = {"User-Agent": "scoping-review-who/1.0 (python urllib)"}

SHORT = {
    "United States of America": "USA", "United Kingdom of Great Britain and Northern Ireland": "UK",
    "Russian Federation": "Russia", "Iran (Islamic Republic of)": "Iran", "Republic of Korea": "South Korea",
    "Democratic People's Republic of Korea": "North Korea", "Türkiye": "Turkey", "Viet Nam": "Vietnam",
    "Lao People's Democratic Republic": "Laos", "United Republic of Tanzania": "Tanzania",
    "Bolivia (Plurinational State of)": "Bolivia", "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Republic of Moldova": "Moldova", "Syrian Arab Republic": "Syria", "United Arab Emirates": "UAE",
    "Netherlands (Kingdom of the)": "Netherlands", "Czech Republic": "Czechia", "occupied Palestinian territory":
    "Palestine", "Côte d’Ivoire": "Ivory Coast", "Democratic Republic of the Congo": "DR Congo",
    "Micronesia (Federated States of)": "Micronesia", "Brunei Darussalam": "Brunei",
}


def get(path):
    req = urllib.request.Request(f"{API}/{path}", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["value"]


def main():
    names = {v["Code"]: v["Title"] for v in get("DIMENSION/COUNTRY/DimensionValues")}
    flt = urllib.parse.quote("SpatialDimType eq 'COUNTRY' and Dim1 eq 'SEX_BTSX'")
    rows = get(f"RS_198?$filter={flt}")
    latest = {}
    for r in rows:
        if r["NumericValue"] is None:
            continue
        if r["SpatialDim"] not in latest or r["TimeDim"] > latest[r["SpatialDim"]]["TimeDim"]:
            latest[r["SpatialDim"]] = r
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iso3", "country", "year", "deaths_per_100k"])
        for iso, r in sorted(latest.items()):
            name = names.get(iso, iso)
            w.writerow([iso, SHORT.get(name, name), r["TimeDim"], r["NumericValue"]])
    print(f"{len(latest)} countries written to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
