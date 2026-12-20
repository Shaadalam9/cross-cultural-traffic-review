"""Build every count, table, figure and bibliography entry used in the review from the data files.

Inputs
  data/records_consensus.csv        records returned by the database search
  data/screening_title_abstract.csv title/abstract screening decision per record
  data/screening_resolutions.csv    decisions on MAYBE records and duplicate pairs
  data/records_other_sources.csv    records found outside the database search, with decisions
  data/charting.csv                 charted data for every included source

Outputs
  figures/*.pdf                     figures (more folders with --figures)
  data/included_sources.bib         BibTeX entries of the included sources
  data/citation_keys.csv            the citation key of each included source
  The log prints every value and table, with its name.

Options
  --latex FILE ...                  LaTeX or BibTeX files with blocks marked '% >>> generated:<name>' and
                                    '% <<< generated:<name>'; each block is rewritten with the values (as LaTeX
                                    macros), tables or bibliography of that name
  --figures DIR ...                 folders to write the figures to (default: figures)

Run:  uv run --with matplotlib python analysis.py
"""

import argparse

import csv
import html
import json
import logging
import re
import statistics
import unicodedata
from collections import Counter
from pathlib import Path

import matplotlib
import numpy as np
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
LATEX = []  # files with generated blocks (--latex)
FIGS = [ROOT / "figures"]  # figure folders (--figures)

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("analysis")

METHODS = ["survey", "online experiment", "simulator/VR", "observation/video", "naturalistic data",
           "modelling", "qualitative", "mixed", "review"]
ROAD_USERS = ["driver", "pedestrian", "cyclist", "motorcyclist", "AV-interaction"]
CONSTRUCTS = ["nationality", "cultural dimensions", "values/norms", "traffic safety culture", "traffic climate",
              "socio-economic proxies", "within-country groups", "conceptual"]

# Countries and territories to world regions (UN-style groupings used in the review)
REGION = {}
for region, names in {
    "Europe": "UK;Ireland;France;Germany;Netherlands;Belgium;Luxembourg;Austria;Switzerland;Italy;Spain;Portugal;"
              "Czechoslovakia;Greece;Sweden;Norway;Denmark;Finland;Iceland;Poland;Czechia;Czech Republic;Slovakia;Hungary;"
              "Romania;Bulgaria;Serbia;Croatia;Slovenia;Bosnia and Herzegovina;Montenegro;North Macedonia;"
              "Albania;Estonia;Latvia;Lithuania;Ukraine;Belarus;Moldova;Russia;Cyprus;Malta;Kosovo;Georgia;"
              "Armenia;Azerbaijan;Turkey",
    "North America": "USA;Canada",
    "Latin America": "Mexico;Brazil;Argentina;Chile;Colombia;Peru;Ecuador;Uruguay;Venezuela;Bolivia;Paraguay;"
                     "Panama;Costa Rica;Guatemala;Cuba;Dominican Republic",
    "East Asia": "China;Hong Kong;Macao;Taiwan;Japan;South Korea;Mongolia",
    "South and Southeast Asia": "India;Pakistan;Bangladesh;Sri Lanka;Nepal;Indonesia;Malaysia;Singapore;Thailand;"
                                "Vietnam;Philippines;Cambodia;Myanmar",
    "Middle East and North Africa": "Iran;Iraq;Israel;Jordan;Lebanon;Saudi Arabia;Qatar;UAE;Oman;Kuwait;Bahrain;"
                                    "Egypt;Morocco;Tunisia;Algeria;Libya",
    "Sub-Saharan Africa": "Nigeria;Ghana;Kenya;South Africa;Tanzania;Uganda;Ethiopia;Rwanda;Cameroon;Zimbabwe;"
                         "Zambia;Senegal;Malawi;Mozambique",
    "Oceania": "Australia;New Zealand",
    "Central Asia": "Kazakhstan;Uzbekistan;Kyrgyzstan;Tajikistan;Turkmenistan",
}.items():
    for name in names.split(";"):
        REGION[name] = region
REGIONS = ["Europe", "North America", "East Asia", "Middle East and North Africa", "South and Southeast Asia",
           "Oceania", "Latin America", "Sub-Saharan Africa", "Central Asia"]
REGION.update({"Afghanistan": "South and Southeast Asia", "Bhutan": "South and Southeast Asia",
               "Timor-Leste": "South and Southeast Asia", "Barbados": "Latin America", "Haiti": "Latin America",
               "Jamaica": "Latin America", "Kiribati": "Oceania", "Papua New Guinea": "Oceania",
               "Botswana": "Sub-Saharan Africa", "Burkina Faso": "Sub-Saharan Africa", "Seychelles": "Sub-Saharan Africa",
               "Sudan": "Sub-Saharan Africa", "Syria": "Middle East and North Africa"})
REGION.update({"Puerto Rico": "Latin America", "Vanuatu": "Oceania", "Gambia": "Sub-Saharan Africa", "Laos": "South and Southeast Asia", "Nicaragua": "Latin America",
               "Palestine": "Middle East and North Africa"})

plt.rcParams.update({"font.size": 8, "axes.spines.top": False, "axes.spines.right": False})
COL_W = 3.5  # inches, one column of the double-column layout
TEXT_W = 7.2  # inches, the full text width


# ---------------------------------------------------------------- loading

def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def split(value):
    return [v.strip() for v in (value or "").split(";") if v.strip()]


# Database and chasing sets: (name, records file, title/abstract decisions file, raw export)
SEARCHES = [
    ("consensus", "records_consensus.csv", "screening_title_abstract.csv", None),
    ("openalex", "records_openalex.csv", "screening_title_abstract_openalex.csv", "openalex_search_*.json"),
    ("chasing", "records_chasing.csv", "screening_title_abstract_chasing.csv", "openalex_chasing_*.json"),
    ("scopus", "records_scopus.csv", "screening_title_abstract_scopus.csv", "scopus_search_*.json"),
    ("wos", "records_wos.csv", "screening_title_abstract_wos.csv", "wos_search_*.json"),
    ("supplement", "records_supplement.csv", "screening_title_abstract_supplement.csv", "openalex_supplement_*.json"),
    ("ieee", "records_ieee.csv", "screening_title_abstract_ieee.csv", "ieee_search_*.json"),
    ("acm", "records_acm.csv", "screening_title_abstract_acm.csv", "acm_search_*.json"),
    ("crowd", "records_crowdsourcing.csv", "screening_title_abstract_crowdsourcing.csv", "openalex_crowd_*.json"),
]


def raw_count(pattern, fallback):
    """Number of records in the newest raw export matching pattern (before duplicates were removed)."""
    if not pattern:
        return fallback
    files = sorted((DATA / "search_exports").glob(pattern))
    return len(json.loads(files[-1].read_text(encoding="utf-8"))["results"]) if files else fallback


def load():
    """Return the number of records per search, title/abstract decisions, final decisions and other sources.

    Final decisions = title/abstract decisions, overridden by data/screening_resolutions.csv
    (MAYBE records and duplicate pairs). Included sources get the fields of data/charting.csv.
    """
    resolutions = {r["n"]: r for r in read_csv(DATA / "screening_resolutions.csv")}
    identified, ta, final = {}, [], []
    for name, rec_file, dec_file, export in SEARCHES:
        if not (DATA / rec_file).exists():  # a search that has not been run yet
            log.info("Search '%s' not run yet (no %s)", name, rec_file)
            identified[name] = (0, 0)
            continue
        if not (DATA / dec_file).exists():
            raise SystemExit(f"{name}: records found but not screened yet (no {dec_file})")
        records = {r["n"]: r for r in read_csv(DATA / rec_file)}
        decisions = read_csv(DATA / dec_file)
        missing = set(records) - {d["n"] for d in decisions}
        if missing:
            raise SystemExit(f"{name}: records without a screening decision: {sorted(missing)[:10]}")
        identified[name] = (raw_count(export, len(records)), len(records))
        for d in decisions:
            row = dict(d, **{k: v for k, v in records[d["n"]].items() if k not in d})
            row.update(search=name, ta_decision=d["decision"], needs_full_text_check="no")
            if d["n"] in resolutions:
                res = resolutions[d["n"]]
                row.update(decision=res["decision"], reason=res["reason"],
                           needs_full_text_check=res["needs_full_text_check"],
                           checked_against=res.get("checked_against", ""))
            ta.append(row)
            final.append(row)
    unresolved = [r["n"] for r in final if r["decision"] == "MAYBE"]
    if unresolved:
        raise SystemExit(f"MAYBE records without a resolution: {unresolved}")
    other = read_csv(DATA / "records_other_sources.csv")
    for r in other:
        r.update(search="other", ta_decision=r["decision"])
    charting = {c["n"]: c for c in read_csv(DATA / "charting.csv")}
    for row in final + other:
        if row["decision"] == "INCLUDE":
            if row["n"] not in charting:
                raise SystemExit(f"Included source {row['n']} has not been charted")
            row.update(charting[row["n"]])
    return identified, ta, final, other


# ---------------------------------------------------------------- bibliography

CYRILLIC = dict(zip("абвгдезийклмнопрстуфхцы", "abvgdezijklmnoprstufhcy")) | {
    "ё": "e", "ж": "zh", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ь": "", "э": "e", "ю": "yu", "я": "ya"}


def ascii_lower(text):
    for a, b in {"æ": "ae", "Æ": "ae", "ø": "o", "Ø": "o", "ß": "ss", "ı": "i", "İ": "i"}.items():
        text = text.replace(a, b)
    text = "".join(CYRILLIC.get(ch, ch) for ch in text.lower())
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower())


def split_author(authors):
    """'Gaye Solmazer et al.' -> ('Solmazer', 'Gaye', True). Particles such as 'de' stay with the surname."""
    etal = "et al" in authors
    name = authors.replace("et al.", "").replace("et al", "").strip().strip(",")
    if re.match(r"^[^,\s]+, [^,]+$", name):  # 'Surname, Given'
        surname, given = name.split(", ")
        return surname, given, etal
    parts = name.split()
    while len(parts) > 1 and parts[-1].strip(",.").lower() in {"jr", "sr", "ii", "iii"}:
        parts = parts[:-1]
    if len(parts) >= 2 and re.fullmatch(r"(?:[A-Z]\.-?){1,4}", parts[-1]):  # 'Huang Y.-H.', 'Van den Berghe W.'
        return " ".join(parts[:-1]), parts[-1], etal
    if len(parts) == 1:
        return parts[0], "", etal
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in {"de", "van", "der", "von", "den", "da", "del", "la"}:
        i -= 1
    return " ".join(parts[i:]), " ".join(parts[:i]), etal


def tex_escape(text):
    return (text.replace("\\", "").replace("&", r"\&").replace("%", r"\%").replace("_", r"\_")
            .replace("#", r"\#").replace("$", r"\$"))


ACCENTS = {"\u0301": "'", "\u0300": "`", "\u0308": '"', "\u0302": "^", "\u0303": "~", "\u0327": "c",
           "\u030c": "v", "\u0306": "u", "\u030a": "r", "\u0304": "=", "\u0307": ".", "\u0328": "k",
           "\u030b": "H"}
SPECIAL = {"\u2010": "-", "\u2011": "-", "ı": "{\\i}", "ø": "{\\o}", "Ø": "{\\O}", "æ": "{\\ae}", "Æ": "{\\AE}", "ß": "{\\ss}",
           "ł": "{\\l}", "Ł": "{\\L}", "đ": "{\\dj}", "’": "'", "‘": "`", "“": "``", "”": "''",
           "–": "--", "—": "---", "\u00a0": " "}


def latex_ascii(text):
    """Write non-ASCII characters as LaTeX commands, so BibTeX cannot split a multi-byte character."""
    out = []
    for ch in text:
        if ord(ch) < 128:
            out.append(ch)
        elif ch in SPECIAL:
            out.append(SPECIAL[ch])
        else:
            base, *marks = unicodedata.normalize("NFD", ch)
            if marks and marks[0] in ACCENTS and ord(base) < 128:
                cmd = ACCENTS[marks[0]]
                out.append(f"{{\\{cmd}{{{base}}}}}" if cmd.isalpha() else f"{{\\{cmd}{base}}}")
            else:
                log.warning("Dropped character %r from bibliography", ch)
    return "".join(out)


ACRONYMS = {"UK", "USA", "US", "EU", "AV", "AVS", "ADAS", "HMI", "EHMI", "DBQ", "VR", "GPS", "ITS", "WHO", "SARTRE",
            "ESRA", "DUI", "BAC", "II", "III", "IV", "TSC", "UAE", "GCC", "OECD", "TRB", "IATSS", "SAE",
            "IEEE", "ACM", "ICCASSICE"}


def mostly_upper(text):
    letters = [c for c in text if c.isalpha()]
    return len(letters) > 3 and sum(c.isupper() for c in letters) > 0.6 * len(letters)


# Place and group names kept capitalised when a title stored in capitals is put in sentence case
PROPER_NOUNS = {"africa", "african", "america", "american", "arab", "asia", "asian", "austria", "britain", "british",
                "california", "china", "chinese", "europe", "european", "germany", "german", "greece", "greek",
                "hispanic", "korea", "korean", "mexican", "monica", "norway", "norwegian", "russia", "russian",
                "santa", "turkey", "turkish", "zagreb"}


def sentence_case(text):
    """'TRAFFIC LAW KNOWLEDGE IN THE USA' -> 'Traffic law knowledge in the USA' (titles stored in capitals)."""
    if not mostly_upper(text):
        return text
    def case(w):
        bare = re.sub(r"[^A-Za-z]", "", w)
        if bare.upper() in ACRONYMS:
            return w
        return w.capitalize() if bare.lower() in PROPER_NOUNS else w.lower()
    out = " ".join(case(w) for w in text.split())
    out = re.sub(r"\bnew (zealand|york)\b", lambda m: "New " + m.group(1).capitalize(), out)
    return out[:1].upper() + out[1:]


def title_case(text):
    """Journal or conference names stored in capitals."""
    if not mostly_upper(text):
        return text
    small = {"of", "and", "in", "on", "for", "the", "a", "an", "to", "at"}
    words = [w if re.sub(r"[^A-Za-z]", "", w).upper() in ACRONYMS else
             (w.lower() if i and w.lower() in small else w.capitalize()) for i, w in enumerate(text.split())]
    return " ".join(words)


def fix_name_case(authors):
    """'MATTHEWS, G. and Chattaraj, U.' -> 'Matthews, G. and ...': surnames stored in capitals."""
    def fix(token):
        return "-".join(p.capitalize() for p in token.split("-")) if len(token) > 2 and token.isupper() else token
    return re.sub(r"[A-Za-z\u00C0-\u024F'-]+", lambda m: fix(m.group(0)), authors)


def key_base(d):
    """Surname of the first author and the year; the first title word when no author is known."""
    surname, _, _ = split_author(d["authors"])
    word = surname.split()[-1] if surname.split() else re.findall(r"[A-Za-z]+", d["title"])[0]
    return ascii_lower(word) + d["year"]


def assign_keys(included):
    seen = Counter()
    for d in included:
        base = key_base(d)
        seen[base] += 1
    used = Counter()
    for d in sorted(included, key=lambda r: (r["year"], r["title"])):
        base = key_base(d)
        if seen[base] > 1:
            d["key"] = base + "abcdefghij"[used[base]]
            used[base] += 1
        else:
            d["key"] = base


def write_bib(included):
    """Bibliography of the included sources: Crossref metadata (data/crossref_metadata.csv, written by
    fetch_metadata.py) where a DOI was matched, otherwise the search-engine metadata (first author only)."""
    crossref = {r["n"]: {k: html.unescape(v) for k, v in r.items()}
                for r in read_csv(DATA / "crossref_metadata.csv")} \
        if (DATA / "crossref_metadata.csv").exists() else {}
    corrections = {r["n"]: r["authors"] for r in read_csv(DATA / "author_corrections.csv")} \
        if (DATA / "author_corrections.csv").exists() else {}
    entries = []
    with_doi = 0
    for d in sorted(included, key=lambda r: r["key"]):
        cr = crossref.get(d["n"], {})
        has_cr = cr.get("match") == "yes"
        if d["n"] in corrections:  # authors missing in Crossref and OpenAlex, taken from the source itself
            author = corrections[d["n"]]
        elif has_cr and cr["authors"]:
            author = cr["authors"]
        elif cr.get("oa_authors"):
            author = cr["oa_authors"]
        else:
            surname, given, etal = split_author(d["authors"])
            author = (f"{{{surname}}}, {given}" if given else f"{{{surname.capitalize()}}}") \
                + (" and others" if etal else "")
        venue = cr["container"] if has_cr and cr["container"] else d["venue"]
        cr_type = cr.get("type", "")
        if cr_type == "posted-content":
            kind, field = "misc", "howpublished"
            venue = f"Preprint, {cr.get('publisher') or venue}"
        elif cr_type in ("proceedings-article", "book-chapter") or re.search(
                r"Conference|Symposium|Proceedings|Meeting|CHI|^\d{4} (IEEE|[A-Z]{3,})", venue):  # '2009 ICCAS-SICE' 
            kind, field = "inproceedings", "booktitle"
        elif cr_type == "journal-article" or (not cr_type and venue.strip() and not re.search(
                r"Server|Repository|ORBi|AVESIS|arXiv|University|elib|^\d|^Spain$|Unknown", venue)):
            kind, field = "article", "journal"
        else:
            kind, field = "misc", "howpublished"
        fields = [("author", tex_escape(fix_name_case(author))),
                  ("title", "{" + tex_escape(sentence_case(d["title"])) + "}"),
                  (field, tex_escape(title_case(venue))), ("year", d["year"])]
        if has_cr:
            fields += [(k, tex_escape(cr[k])) for k in ("volume", "pages") if cr[k]]
            if cr["issue"]:
                fields.append(("number", tex_escape(cr["issue"])))
            fields.append(("doi", cr["doi"]))
            with_doi += 1
        elif cr.get("url"):
            fields.append(("url", cr["url"]))
        elif d.get("doi"):  # DOI or link from the search record itself
            fields.append(("doi", re.sub(r"^https?://(dx\.)?doi\.org/", "", d["doi"])))
        elif d.get("url", "").startswith("http"):
            fields.append(("url", d["url"]))
        link = dict(fields).get("url") or (f"https://doi.org/{dict(fields)['doi']}" if "doi" in dict(fields) else "")
        names = [re.sub(r"[{}]", "", a.split(",")[0]).strip() for a in fix_name_case(author).split(" and ")]
        label = names[0] + (" et al." if len(names) > 2 or "others" in names else
                            f" and {names[1]}" if len(names) == 2 else "")
        d["table_source"] = (f"\\href{{{link}}}{{{tex_escape(label)} ({d['year']})}}" if link
                             else f"{tex_escape(label)} ({d['year']})") + f": {tex_escape(sentence_case(d['title']).rstrip('. '))}"
        body = ",\n".join(f"  {k} = {{{latex_ascii(v)}}}" for k, v in fields)
        entries.append(f"@{kind}{{{d['key']},\n{body}\n}}")
    bib = "\n\n".join(entries)
    (DATA / "included_sources.bib").write_text(bib + "\n", encoding="utf-8")
    log.info("Bibliography of the included sources written: data/included_sources.bib")
    inject("bibliography", bib)
    log.info("Included sources with a DOI: %d of %d", with_doi, len(included))
    with open(DATA / "citation_keys.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["n", "key", "authors", "year", "title"])
        for d in sorted(included, key=lambda r: r["key"]):
            w.writerow([d["n"], d["key"], d["authors"], d["year"], d["title"]])
    log.info("Included sources in the bibliography: %d", len(included))


# ---------------------------------------------------------------- counts

def macro_name(prefix, label):
    return prefix + "".join(w.capitalize() for w in re.findall(r"[A-Za-z]+", label))


PERIODS = [("before 2010", 0, 2009), ("2010--2014", 2010, 2014), ("2015--2019", 2015, 2019),
           ("2020 onwards", 2020, 9999)]


PERIOD_MACROS = {"before 2010": "NumPeriodEarly", "2010--2014": "NumPeriodTens", "2015--2019": "NumPeriodLateTens",
                 "2020 onwards": "NumPeriodRecent"}


def period(year):
    return next(p for p, lo, hi in PERIODS if lo <= int(year) <= hi)


def counts(identified, ta, final, other):
    ta_dec = Counter(d["ta_decision"] for d in ta)
    sources = final + other
    included = [d for d in sources if d["decision"] == "INCLUDE"]
    excluded = [d for d in sources if d["decision"] == "EXCLUDE"]
    maybe = [d for d in final if d["ta_decision"] == "MAYBE"]
    excl_reason = Counter(d["reason"] for d in excluded)
    ncountries = [int(d["n_countries"]) for d in included if d["n_countries"].strip().isdigit()]
    countries = Counter(c for d in included for c in split(d["countries"]))
    unknown = sorted(c for c in countries if c not in REGION)
    if unknown:
        log.warning("Countries without a region (add to REGION): %s", unknown)
    # The most studied countries, in words for the text
    def named(c):
        return f"the {c}" if c in ("USA", "UK", "Netherlands") else c
    top = [c for c, _ in countries.most_common(7)]
    ranked_text = {}
    ranked_text["TopCountriesFirst"] = ", ".join(named(c) for c in top[:3]) + " and " + named(top[3])
    ranked_text["TopCountriesFirst"] = ranked_text["TopCountriesFirst"][0].upper() + ranked_text["TopCountriesFirst"][1:]
    ranked_text["TopCountriesNext"] = ", ".join(named(c) for c in top[4:6]) + " and " + named(top[6])
    ranked_text["NumCountryGreece"] = countries["Greece"]
    ranked_text["NumCountryFrance"] = countries["France"]
    values = {
        **ranked_text,
        "NumRecordsConsensus": identified["consensus"][0],
        "NumRecordsOpenAlex": identified["openalex"][0],
        "NumRecordsChasing": identified["chasing"][0],
        "NumRecordsScopus": identified["scopus"][0],
        "NumRecordsWos": identified["wos"][0],
        "NumRecordsSupplement": identified["supplement"][0],
        "NumRecordsIeee": identified["ieee"][0],
        "NumRecordsAcm": identified["acm"][0],
        "NumRecordsCrowd": identified["crowd"][0],
        "NumRecordsIdentified": sum(v[0] for v in identified.values()) + len(other),
        "NumDuplicatesRemoved": sum(v[0] - v[1] for v in identified.values()),
        "NumOtherSources": len(other),
        "NumRecordsScreened": sum(v[1] for v in identified.values()) + len(other),
        "NumDuplicates": excl_reason.get("duplicate/supplement", 0),
        "NumExcludedTitleAbstract": ta_dec["EXCLUDE"],
        "NumMaybe": ta_dec["MAYBE"],
        "NumMaybeIncluded": sum(d["decision"] == "INCLUDE" for d in maybe),
        "NumMaybeExcluded": sum(d["decision"] == "EXCLUDE" for d in maybe),
        "NumExcludedTotal": len(excluded),
        "NumExcludedOther": len(excluded) - excl_reason.get("duplicate/supplement", 0),
        "NumIncluded": len(included),
        "NumIncNeedFullText": sum(d["needs_full_text_check"] == "yes" for d in included),
        "NumNotRetrieved": excl_reason.get("full text not retrieved", 0),
        "NumIncSince": sum(int(d["year"]) >= 2019 for d in included),
        "NumIncFromChasing": sum(d["search"] == "chasing" for d in included),
        "NumIncFromOpenAlex": sum(d["search"] == "openalex" for d in included),
        "NumIncFromSupplement": sum(d["search"] == "supplement" for d in included),
        "NumIncFromCrowd": sum(d["search"] == "crowd" for d in included),
        "YearFirst": min(int(d["year"]) for d in included),
        "YearLast": max(int(d["year"]) for d in included),
        "NumIncKnownCountries": len(ncountries),
        "NumIncTwoCountries": sum(n == 2 for n in ncountries),
        "NumIncUpToFiveCountries": sum(n <= 5 for n in ncountries),
        "NumIncTenPlusCountries": sum(n >= 10 for n in ncountries),
        "MedianCountries": f"{statistics.median(ncountries):g}" if ncountries else "--",
        "NumCountriesCovered": len(countries),
        "NumIncDifferences": sum(d["direction"] == "differences" for d in included),
        "NumIncMostlySimilar": sum(d["direction"] == "mostly similar" for d in included),
        "NumIncMixedDirection": sum(d["direction"] == "mixed" for d in included),
        "NumIncAVImplication": sum(bool(d["av_implication"].strip()) for d in included),
    }
    values["NumMethodNotStated"] = sum(not d["method"].strip() for d in included)
    # Sources that recorded behaviour in real traffic (video or field observation, naturalistic driving data)
    values["NumObservedReal"] = sum(d["method"] in ("observation/video", "naturalistic data") for d in included)
    values["NumSingleCountry"] = sum(d["n_countries"].strip() == "1" for d in included)
    # Reviews summarise other sources, so the direction of findings is counted for primary studies only
    primary = [d for d in included if d["method"] != "review"]
    values["NumReviews"] = len(included) - len(primary)
    values["NumPrimary"] = len(primary)
    values["NumPrimaryDifferences"] = sum(d["direction"] == "differences" for d in primary)
    values["NumPrimaryMixed"] = sum(d["direction"] == "mixed" for d in primary)
    values["NumPrimarySimilar"] = sum(d["direction"] == "mostly similar" for d in primary)
    values["NumPrimaryNotReported"] = sum(d["direction"] not in ("differences", "mixed", "mostly similar")
                                          for d in primary)
    # A source counts as judged on its title alone if the index had no abstract and it was not checked later
    # against an abstract or the full text found elsewhere (column checked_against of screening_resolutions.csv)
    def has_text(d):
        return bool(d.get("abstract", "").strip() or d.get("checked_against", "").strip())
    values["NumIncNoAbstract"] = sum(not has_text(d) for d in included)
    values["NumIncCheckedFullText"] = sum(d.get("checked_against") == "full text" for d in included)
    values["NumIncCheckedAbstract"] = sum(d.get("checked_against") == "abstract" for d in included)
    checked = [d for d in included + excluded if d.get("checked_against", "").strip()]
    values["NumCheckedLater"] = len(checked)
    values["NumCheckedLaterExcluded"] = sum(d["decision"] == "EXCLUDE" for d in checked)
    log.info("Sources checked later against the full text or an abstract found elsewhere: %d, of which excluded %s",
             len(checked), sorted(d["n"] for d in checked if d["decision"] == "EXCLUDE"))
    log.info("Included sources whose full text is still to be checked (record IDs): %s",
             sorted(d["n"] for d in included if d["needs_full_text_check"] == "yes"))
    # The same counts without the sources judged on their title alone, to show how much these depend on them
    with_abs = [d for d in primary if has_text(d)]
    values["NumPrimaryWithAbstract"] = len(with_abs)
    values["NumPrimaryWithAbstractDifferences"] = sum(d["direction"] == "differences" for d in with_abs)
    values["NumPrimaryWithAbstractMixed"] = sum(d["direction"] == "mixed" for d in with_abs)
    values["NumPrimaryWithAbstractSimilar"] = sum(d["direction"] == "mostly similar" for d in with_abs)
    values["NumPrimaryCompared"] = sum(d["direction"] in ("differences", "mixed", "mostly similar") for d in primary)
    values["NumPrimaryWithAbstractCompared"] = sum(d["direction"] in ("differences", "mixed", "mostly similar")
                                                   for d in with_abs)
    values["NumPrimaryTitleOnlyCompared"] = sum(d["direction"] in ("differences", "mixed", "mostly similar")
                                                for d in primary if not has_text(d))
    no_abs = [d for d in included if not has_text(d)]
    values["NumNoAbstractMethodNotStated"] = sum(not d["method"].strip() for d in no_abs)
    values["NumNationalityWithAbstract"] = sum("nationality" in split(d["culture_construct"]) for d in included
                                               if has_text(d))
    values["NumIncWithAbstract"] = len(included) - len(no_abs)
    # Study sets behind the two AV claims; their directions are counted and the sources are logged
    def multi_country(d):
        n = d["n_countries"].strip()
        return (n.isdigit() and int(n) >= 2) or len(split(d["countries"])) >= 2
    users = lambda d: set(split(d["road_user"]))
    # eHMI studies: AVs communicating with pedestrians or cyclists (not studies of drivers alone)
    ehmi = [d for d in included if multi_country(d) and "AV-interaction" in users(d)
            and users(d) - {"AV-interaction"} != {"driver"}
            and (re.search(r"eHMI|external|interface|communicat|display|graphic|smart pole",
                           d.get("title", "") + " " + d["outcome"], re.I)
                 or re.search(r"eHMI|external", d["key_finding"], re.I))]
    transfer = [d for d in included if multi_country(d)
                and d["method"] in ("modelling", "naturalistic data", "simulator/VR", "observation/video", "mixed")
                and re.search(r"\b(model|models|policy|policies)\b.*\b(transfer|generali[sz]|calibrat|recalibrat|"
                              r"fitted|reproduced)|\b(transfer|calibrat)\w*\b.*\bmodel", d["key_finding"], re.I)]
    for name, group in (("Ehmi", ehmi), ("ModelTransfer", transfer)):
        values[f"Num{name}Studies"] = len(group)
        for label, direction in (("Similar", "mostly similar"), ("Mixed", "mixed"), ("Differences", "differences")):
            values[f"Num{name}{label}"] = sum(d["direction"] == direction for d in group)
        values[f"Num{name}NotReported"] = sum(d["direction"] not in ("differences", "mixed", "mostly similar")
                                              for d in group)
        values[f"Num{name}Reported"] = values[f"Num{name}Studies"] - values[f"Num{name}NotReported"]
        log.info("%s studies comparing countries (record IDs): %s", name, sorted(d["n"] for d in group))
    # Sources that recruited participants by crowdsourcing or used crowd-collected video or images (YouTube, Mapillary)
    crowd = [d for d in included
             if re.search(r"crowd-?sourc|crowdflower|mechanical turk|mturk|prolific|\bappen\b|figure eight|"
                          r"youtube|street view|mapillary",
                          " ".join(d.get(k, "") for k in ("title", "key_finding", "evidence_note", "outcome")), re.I)]
    values["NumCrowdsourced"] = len(crowd)
    values["NumCrowdsourcedVideo"] = sum(d["method"] == "observation/video" for d in crowd)
    values["NumCrowdsourcedParticipants"] = len(crowd) - values["NumCrowdsourcedVideo"]
    log.info("Crowdsourced sources (record IDs): %s; with participants recruited online %d, "
             "with crowd-collected video or images %d", sorted(d["n"] for d in crowd),
             values["NumCrowdsourcedParticipants"], values["NumCrowdsourcedVideo"])
    for m in METHODS:
        values[macro_name("NumMethod", m)] = sum(d["method"] == m for d in included)
    for u in ROAD_USERS:
        values[macro_name("NumUser", u)] = sum(u in split(d["road_user"]) for d in included)
    for c in CONSTRUCTS:
        values[macro_name("NumConstruct", c)] = sum(c in split(d["culture_construct"]) for d in included)
    region_studies = {r: sum(any(REGION.get(c) == r for c in split(d["countries"])) for d in included)
                      for r in REGIONS}
    for r, n in region_studies.items():
        values[macro_name("NumRegion", r)] = n
    values.update(mortality(countries))
    for p, lo, hi in PERIODS:
        values[PERIOD_MACROS[p]] = sum(period(d["year"]) == p for d in included)
    # percentage of the sources of a period with a given value (multi-valued fields: share of sources)
    for p in ("before 2010", "2020 onwards"):
        rows = [d for d in included if period(d["year"]) == p]
        tag = PERIOD_MACROS[p].replace("NumPeriod", "")
        for field, value, name in [("culture_construct", "nationality", "Nationality"),
                                   ("culture_construct", "traffic safety culture", "SafetyCulture"),
                                   ("culture_construct", "traffic climate", "TrafficClimate"),
                                   ("road_user", "driver", "Driver"), ("road_user", "AV-interaction", "AvInteraction"),
                                   ("method", "survey", "Survey")]:
            hits = sum(value in split(d[field]) for d in rows)
            values[f"Pct{name}{tag}"] = round(100 * hits / len(rows)) if rows else 0
        values[f"PctVulnerable{tag}"] = round(100 * sum(bool({"pedestrian", "cyclist", "motorcyclist"}
                                                              & set(split(d["road_user"]))) for d in rows) / len(rows))
        values[f"PctNewMethods{tag}"] = round(100 * sum(d["method"] in {"simulator/VR", "observation/video",
                                                                       "naturalistic data", "modelling",
                                                                       "online experiment"} for d in rows) / len(rows))
    values["YearFirstAV"] = min(int(d["year"]) for d in included if "AV-interaction" in split(d["road_user"]))
    values["YearFirstSafetyCulture"] = min(int(d["year"]) for d in included
                                           if "traffic safety culture" in split(d["culture_construct"]))
    values["YearFirstTrafficClimate"] = min(int(d["year"]) for d in included
                                            if "traffic climate" in split(d["culture_construct"]))
    for reason, n in sorted(excl_reason.items()):
        log.info("Excluded sources, reason '%s': %d", reason, n)
    log.info("Countries studied (number of included sources): %s", dict(countries.most_common()))
    return values, included, excl_reason, countries, region_studies, ncountries


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def mortality(countries):
    """Road deaths per 100,000 (WHO, data/who_road_death_rates.csv from fetch_who.py) against research effort."""
    path = DATA / "who_road_death_rates.csv"
    if not path.exists():
        raise SystemExit("data/who_road_death_rates.csv missing: run fetch_who.py")
    who = {r["country"]: float(r["deaths_per_100k"]) for r in read_csv(path)}
    year = read_csv(path)[0]["year"]
    log.info("WHO road traffic death rates read from %s (year %s, %d countries)", path.relative_to(ROOT), year, len(who))
    values = {"WhoYear": year, "NumWhoCountries": len(who)}
    for r in REGIONS:
        rates = sorted(v for c, v in who.items() if REGION.get(c) == r)
        values[macro_name("RateRegion", r)] = f"{statistics.median(rates):.1f}" if rates else "--"
        log.info("  %-30s median deaths per 100,000: %s (%d countries)", r, values[macro_name("RateRegion", r)],
                 len(rates))
    names = sorted(who)
    effort = [countries.get(c, 0) for c in names]
    rate = [who[c] for c in names]
    rx, ry = ranks(effort), ranks(rate)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    rho = cov / (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    values["RhoEffortMortality"] = f"{rho:.2f}".replace("-", "$-$")
    # two-sided p from the large-sample normal approximation of Spearman's rho, z = rho * sqrt(n - 1)
    p_value = 2 * (1 - statistics.NormalDist().cdf(abs(rho) * (len(names) - 1) ** 0.5))
    values["PEffortMortality"] = "p < .001" if p_value < 0.001 else f"p = {p_value:.3f}".replace("0.", ".", 1)
    values["NumWhoCountriesUnstudied"] = sum(e == 0 for e in effort)
    high = [c for c in names if who[c] >= 20]
    values["NumHighMortality"] = len(high)
    values["NumHighMortalityUnstudied"] = sum(countries.get(c, 0) == 0 for c in high)
    missing = sorted(c for c in countries if c not in who)
    log.info("Spearman correlation, sources per country vs road death rate (%d WHO countries): %.2f, %s; "
             "countries studied but without a WHO estimate: %s", len(who), rho, values["PEffortMortality"], missing)
    return values


def inject(name, text):
    """Replace the block between '% >>> generated:<name>' and '% <<< generated:<name>' in every --latex file
    that has one."""
    pattern = re.compile(rf"(% >>> generated:{re.escape(name)}[^\n]*\n).*?(% <<< generated:{re.escape(name)})", re.S)
    for path in LATEX:
        doc = path.read_text(encoding="utf-8")
        if pattern.search(doc):
            doc = pattern.sub(lambda m: m.group(1) + text.rstrip("\n") + "\n" + m.group(2), doc)
            path.write_text(doc, encoding="utf-8")
            log.info("Block '%s' written into %s", name, path)


def write_macros(values):
    lines = []
    for name, value in values.items():
        lines.append(f"\\newcommand{{\\{name}}}{{{value}}}")
        log.info("%s = %s", name, value)
    inject("numbers", "\n".join(lines))
    check_highlights(values)


def check_highlights(values):
    """Highlights (the items of a --latex file named highlights.tex) may have at most 85 characters each."""
    for path in (p for p in LATEX if p.name == "highlights.tex"):
        for item in re.findall(r"\\item (.+)", path.read_text(encoding="utf-8")):
            text = re.sub(r"\\([A-Za-z]+)\{\}", lambda m: str(values.get(m.group(1), m.group(0))), item).strip()
            log.info("Highlight (%d characters): %s", len(text), text)
            if len(text) > 85:
                log.warning("Highlight longer than 85 characters: %s", text)


# ---------------------------------------------------------------- tables

def write_table(name, text):
    inject(name, text)
    log.info("Table (%s):\n%s", name, text)


def table_exclusions(excl_reason):
    label = {"duplicate/supplement": "further report of an included study"}
    rows = "\n".join(f"{tex_escape(label.get(r, r)[0].upper() + label.get(r, r)[1:])} & {n} \\\\"
                     for r, n in excl_reason.most_common())
    write_table("tab_exclusions", "\\begin{tabular}{@{}lr@{}}\n\\toprule\nReason & Sources \\\\\n\\midrule\n"
                f"{rows}\n\\midrule\nTotal & {sum(excl_reason.values())} \\\\\n\\bottomrule\n\\end{{tabular}}\n")


def table_constructs(included):
    desc = {
        "nationality": "Country of residence or nationality as the grouping variable",
        "cultural dimensions": "Hofstede, GLOBE or Schwartz dimensions; individualism--collectivism",
        "values/norms": "Personal values, social or informal norms",
        "traffic safety culture": "Shared beliefs, attitudes and norms about road safety",
        "traffic climate": "Road users' perception of the traffic system",
        "socio-economic proxies": "GDP, inequality (Gini), governance, road mortality",
        "within-country groups": "Regions or ethnic groups within one country",
        "conceptual": "Definition or framework, no measurement",
    }
    rows, used = [], set()
    for c in CONSTRUCTS:
        hits = [d for d in included if c in split(d["culture_construct"])]
        # Examples: empirical sources centred on this construct (fewest other constructs), most recent first,
        # each source used in one row only
        pick = sorted((d for d in hits if d["key"] not in used), key=lambda d: (
            d["method"] == "review", len(split(d["culture_construct"])), -int(d["year"]), d["key"]))[:2]
        used |= {d["key"] for d in pick}
        if hits:
            ex = ",".join(d["key"] for d in pick)
            rows.append(f"{c[0].upper() + c[1:]} & {desc[c]} & {len(hits)} & \\citet{{{ex}}} \\\\")
    write_table("tab_constructs",
                "\\begin{tabularx}{\\textwidth}{@{}l X r p{0.3\\textwidth}@{}}\n\\toprule\n"
                "Construct & Operationalisation & Sources & Examples \\\\\n\\midrule\n"
                + "\n".join(rows) + "\n\\bottomrule\n\\end{tabularx}\n")


def table_user_method(included):
    methods = [m for m in METHODS if any(d["method"] == m for d in included)]
    short = {"survey": "Surv.", "online experiment": "Online", "simulator/VR": "Sim./VR",
             "observation/video": "Obs.", "naturalistic data": "Nat.", "modelling": "Model.",
             "qualitative": "Qual.", "mixed": "Mixed", "review": "Rev."}
    head = " & ".join(short[m] for m in methods)
    rows = []
    for u in ROAD_USERS:
        cells = [sum(d["method"] == m and u in split(d["road_user"]) for d in included) for m in methods]
        label = "Interaction with AVs" if u == "AV-interaction" else u.capitalize()
        rows.append(f"{label} & " + " & ".join(str(c) if c else "--" for c in cells) + " \\\\")
    totals = [sum(d["method"] == m for d in included) for m in methods]
    write_table("tab_user_method",
                f"\\begin{{tabular}}{{@{{}}l{'r' * len(methods)}@{{}}}}\n\\toprule\nRoad user & {head} \\\\\n"
                "\\midrule\n" + "\n".join(rows) + "\n\\midrule\nSources & " + " & ".join(map(str, totals))
                + " \\\\\n\\bottomrule\n\\end{tabular}\n")


def table_included(included):
    rows = []
    for d in sorted(included, key=lambda r: (r["year"], r["key"])):
        cs = split(d["countries"])
        if len(cs) > 5:
            where = f"{len(cs)} countries"
        elif cs:
            where = ", ".join(cs)
        else:
            n = d["n_countries"].strip()
            where = (f"{n} country" if n == "1" else f"{n} countries") if n else "--"
        users = ", ".join("AV interaction" if u == "AV-interaction" else u for u in split(d["road_user"]))
        flag = "$^{\\dagger}$" if d["needs_full_text_check"] == "yes" else ""
        rows.append(f"{d['table_source']}{flag} & {tex_escape(where)} & {users} & {tex_escape(d['method']).replace('/', '/\\allowbreak ')} & "
                    f"{tex_escape(d['key_finding'])} \\\\")
    write_table("tab_included",
                "\\begin{longtable}{@{}>{\\raggedright\\arraybackslash}p{0.27\\textwidth}"
                ">{\\raggedright\\arraybackslash}p{0.11\\textwidth}>{\\raggedright\\arraybackslash}p{0.09\\textwidth}"
                ">{\\raggedright\\arraybackslash}p{0.09\\textwidth}>{\\raggedright\\arraybackslash}p{0.33\\textwidth}@{}}\n"
                "\\caption{Included sources, ordered by year. Each source links to its DOI or web address."
                + (" $^{\\dagger}$Full text still to be checked." if any(d["needs_full_text_check"] == "yes"
                                                                    for d in included) else "") + "}"
                "\\label{tab:included}\\\\\n\\toprule\nSource & Countries & Road users & Method & Main finding \\\\\n"
                "\\midrule\n\\endfirsthead\n\\toprule\nSource & Countries & Road users & Method & Main finding \\\\\n"
                "\\midrule\n\\endhead\n\\bottomrule\n\\endfoot\n" + "\n".join(rows) + "\n\\end{longtable}\n")


# ---------------------------------------------------------------- figures

def save(fig, name):
    fig.tight_layout()
    for folder in FIGS:
        out = folder / f"{name}.pdf"
        fig.savefig(out)
        log.info("Figure written: %s", out)
    plt.close(fig)


# Categorical colours in a fixed order (checked for colour-vision deficiency); grey for "not stated".
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
GREY = "#c8c8c8"
METHOD_GROUPS = {"Survey": ["survey"], "Experiment (online, simulator/VR)": ["online experiment", "simulator/VR"],
                 "Observation or naturalistic data": ["observation/video", "naturalistic data"],
                 "Modelling": ["modelling"], "Qualitative": ["qualitative"], "Mixed": ["mixed"],
                 "Review": ["review"], "Not stated": [""]}
EDGE = {"edgecolor": "white", "linewidth": 0.4}


def method_group(d):
    m = d["method"].strip()
    return next(g for g, ms in METHOD_GROUPS.items() if m in ms)


def group_colour(i, name):
    return GREY if name in ("Not stated", "not stated") else PALETTE[i % len(PALETTE)]


def figure_year_method(included):
    years = list(range(min(int(d["year"]) for d in included), max(int(d["year"]) for d in included) + 1))
    table = {g: [sum(1 for d in included if d["year"] == str(y) and method_group(d) == g) for y in years]
             for g in METHOD_GROUPS}
    fig, ax = plt.subplots(figsize=(COL_W, 2.8))
    bottom = [0] * len(years)
    for i, (g, vals) in enumerate(table.items()):
        ax.bar(years, vals, bottom=bottom, label=g, width=0.85, color=group_colour(i, g), **EDGE)
        bottom = [b + v for b, v in zip(bottom, vals)]
    ax.set_xlabel("Publication year")
    ax.set_ylabel("Included sources")
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    ax.set_xticks(range(years[0] - years[0] % 10, years[-1] + 1, 10))
    ax.set_xlim(years[0] - 1, years[-1] + 1)
    ax.grid(axis="y", color="0.9", linewidth=0.5)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=6.5, loc="upper left", handlelength=1, labelspacing=0.3)
    log.info("Included sources per year and method group:")
    for g, vals in table.items():
        log.info("  %-34s %s", g, {y: v for y, v in zip(years, vals) if v})
    save(fig, "included_by_year_method")


def barh_labelled(ax, labels, values, colour):
    ax.barh(labels, values, color=colour, height=0.7)
    for i, v in enumerate(values):
        ax.text(v + max(values) * 0.015, i, str(v), va="center", fontsize=6.5)
    ax.set_xlim(0, max(values) * 1.12)
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=4, integer=True))
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)


def figure_geography(countries, region_studies):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(TEXT_W, 2.9), gridspec_kw={"width_ratios": [1, 1]})
    top = countries.most_common(15)[::-1]
    barh_labelled(ax1, [c for c, _ in top], [n for _, n in top], PALETTE[0])
    ax1.set_xlabel("Included sources")
    ax1.set_title("(a) Most studied countries", loc="left", fontsize=8, x=-0.25)
    regions = sorted(region_studies.items(), key=lambda kv: kv[1])
    barh_labelled(ax2, [r for r, _ in regions], [n for _, n in regions], PALETTE[1])
    ax2.set_xlabel("Included sources")
    ax2.set_title("(b) World regions (sources with a country there)", loc="left", fontsize=8, x=-0.62)
    for ax in (ax1, ax2):
        ax.tick_params(axis="y", labelsize=7)
        ax.tick_params(axis="x", labelsize=7)
    fig.subplots_adjust(wspace=0.55)
    log.info("Included sources per country (top 15): %s", dict(top[::-1]))
    log.info("Included sources per world region: %s", dict(regions[::-1]))
    save(fig, "geography")


def figure_country_pairs(included, countries, k=12):
    """How often the most studied countries are compared with each other in the same source."""
    top = [c for c, _ in countries.most_common(k)]
    pairs = Counter()
    for d in included:
        cs = sorted(set(split(d["countries"])) & set(top))
        for i, a in enumerate(cs):
            for b in cs[i + 1:]:
                pairs[(a, b)] += 1
                pairs[(b, a)] += 1
    grid = [[pairs[(a, b)] if j < i else None for j, b in enumerate(top)] for i, a in enumerate(top)]
    vmax = max(v for row in grid for v in row if v is not None)
    fig, ax = plt.subplots(figsize=(COL_W, 3.3))
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list("blue", ["#ffffff", "#cfe2f8", "#257de0", "#0d3c73"])
    masked = np.ma.masked_invalid([[float("nan") if v is None else v for v in row] for row in grid])
    im = ax.pcolormesh(np.arange(k + 1) - 0.5, np.arange(k + 1) - 0.5, masked, cmap=cmap, vmin=0, vmax=vmax,
                       edgecolors="white", linewidth=0.6)
    ax.set_aspect("equal")
    for i, row in enumerate(grid):
        for j, v in enumerate(row):
            if v:
                ax.text(j, i, str(v), ha="center", va="center", fontsize=5.5,
                        color="white" if v > 0.55 * vmax else "#191919")
    ax.set_xticks(range(k - 1))
    ax.set_xticklabels(top[:-1], rotation=60, ha="right", fontsize=6.5)
    ax.set_yticks(range(1, k))
    ax.set_yticklabels(top[1:], fontsize=6.5)
    ax.set_xlim(-0.5, k - 1.5)
    ax.set_ylim(k - 0.5, 0.5)
    ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_label("Sources comparing both countries", fontsize=6.5)
    cb.ax.tick_params(labelsize=6)
    cb.ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    cb.outline.set_visible(False)
    log.info("Most frequent country pairs among the %d most studied countries:", k)
    ranked = sorted(((ab, n) for ab, n in pairs.items() if ab[0] < ab[1]), key=lambda x: (-x[1], x[0]))
    for (a, b), n in ranked[:10]:
        log.info("  %s -- %s: %d", a, b, n)
    save(fig, "country_pairs")
    return ranked


def figure_n_countries(ncountries):
    bins = [("1", 1, 1), ("2", 2, 2), ("3--5", 3, 5), ("6--10", 6, 10), ("11--30", 11, 30), (">30", 31, 10**6)]
    labels = [b[0].replace("--", "–") for b in bins]
    vals = [sum(lo <= n <= hi for n in ncountries) for _, lo, hi in bins]
    fig, ax = plt.subplots(figsize=(COL_W, 2.0))
    ax.bar(labels, vals, color=PALETTE[2], width=0.7)
    ax.set_xlabel("Countries compared in one source")
    ax.set_ylabel("Included sources")
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=4, integer=True))
    ax.set_ylim(0, max(vals) * 1.15)
    for i, v in enumerate(vals):
        ax.text(i, v + max(vals) * 0.02, str(v), ha="center", fontsize=7)
    log.info("Included sources by number of countries compared: %s", dict(zip(labels, vals)))
    save(fig, "n_countries")


def figure_evolution(included):
    """Share of included sources per period, by method, culture construct and road user."""
    short = {"before 2010": "<2010", "2010--2014": "2010–14", "2015--2019": "2015–19", "2020 onwards": "≥2020"}
    per = {p: [d for d in included if period(d["year"]) == p] for p, _, _ in PERIODS}
    labels = [f"{short[p]}\n(n={len(per[p])})" for p, _, _ in PERIODS]
    nice = {"AV-interaction": "AV interaction"}
    groups = [("(a) Method", list(METHOD_GROUPS), lambda d, c: method_group(d) == c, False),
              ("(b) Culture construct", CONSTRUCTS, lambda d, c: c in split(d["culture_construct"]), "culture_construct"),
              ("(c) Road user", ROAD_USERS, lambda d, c: c in split(d["road_user"]), "road_user")]
    fig, axes = plt.subplots(1, 3, figsize=(7.16, 3.0), sharey=True)
    log.info("Evolution over time (share of the sources in each period, %%):")
    for ax, (title, cats, hit, multi) in zip(axes, groups):
        cats = [c for c in cats if any(hit(d, c) for d in included)]
        bottom = [0.0] * len(PERIODS)
        for i, c in enumerate(cats):
            share = []
            for p, _, _ in PERIODS:
                rows = per[p]
                total = sum(len(split(d[multi])) for d in rows) if multi else len(rows)
                share.append(100 * sum(hit(d, c) for d in rows) / total if total else 0)
            ax.bar(labels, share, bottom=bottom, color=group_colour(i, c), width=0.7, label=nice.get(c, c), **EDGE)
            bottom = [b + s for b, s in zip(bottom, share)]
            log.info("  %s, %-34s %s", title, c, [round(s) for s in share])
        ax.set_title(title, loc="left", fontsize=8)
        ax.tick_params(axis="x", labelsize=6.5, length=0)
        ax.legend(frameon=False, fontsize=6, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2,
                  handlelength=1, columnspacing=0.6, labelspacing=0.3)
        ax.set_ylim(0, 100)
    axes[0].set_ylabel("Share in period (%)")
    log.info("Included sources per period: %s", ", ".join(f"{p}: {len(per[p])}" for p, _, _ in PERIODS))
    save(fig, "evolution")


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--latex", nargs="+", default=[], type=Path, metavar="FILE")
    parser.add_argument("--figures", nargs="+", default=[ROOT / "figures"], type=Path, metavar="DIR")
    args = parser.parse_args()
    LATEX[:] = args.latex
    FIGS[:] = args.figures
    for folder in FIGS:
        folder.mkdir(parents=True, exist_ok=True)
    identified, ta, final, other = load()
    values, included, excl_reason, countries, region_studies, ncountries = counts(identified, ta, final, other)
    assign_keys(included)
    write_bib(included)
    ranked = figure_country_pairs(included, countries)
    for name, ((a, b), n) in zip(["One", "Two", "Three"], ranked):
        values[f"TopPair{name}"] = f"{a} and {b}"
        values[f"TopPair{name}N"] = n
    write_macros(values)
    table_exclusions(excl_reason)
    table_constructs(included)
    table_user_method(included)
    table_included(included)
    figure_year_method(included)
    figure_geography(countries, region_studies)
    figure_n_countries(ncountries)
    figure_evolution(included)


if __name__ == "__main__":
    main()
