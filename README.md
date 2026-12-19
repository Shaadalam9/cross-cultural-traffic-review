# Cross-cultural differences in road user behaviour: scoping review

Data and code of a scoping review (PRISMA-ScR) of research on how road user behaviour differs between countries and cultures, and what this means for automated vehicles. The review covers drivers, pedestrians, cyclists, motorcyclists and interaction with automated vehicles, with no limit on publication year.

The code runs the searches, keeps every screening and charting decision, and produces all counts, tables and figures from these files. `analysis.py` prints every value and table with a descriptive name, so each result can be checked.

## Layout

| Path | Content |
|---|---|
| `review_protocol.md` | research questions, eligibility criteria, search, charting form |
| `analysis.py` | builds all counts, tables, figures and the bibliography of the included sources from `data/` |
| `search_openalex.py` | runs the OpenAlex search (`search`), the backward and forward citation chasing (`chase`) and the supplementary search with further culture terms (`supplement`) |
| `search_databases.py` | the same Boolean string in Scopus and Web of Science, through their APIs (key in the environment) or from export files; `query scopus` or `query wos` prints the string |
| `fetch_metadata.py` | looks up DOI and full author lists on Crossref, and a link and authors in OpenAlex for sources without a DOI (needs network; cached in `data/crossref_metadata.csv`) |
| `fetch_who.py` | downloads the WHO road traffic death rates per country (Global Health Observatory, indicator RS_198) into `data/who_road_death_rates.csv` |
| `figures/` | figures written by `analysis.py` |
| `data/records_consensus.csv` | records from the exploratory Consensus search |
| `data/records_openalex.csv` | new records from the OpenAlex search |
| `data/records_wos.csv` | new records from the Web of Science search (from the exports `data/search_exports/wos_*.txt`) |
| `data/records_chasing.csv` | new records from citation chasing |
| `data/records_supplement.csv` | new records from the supplementary OpenAlex search (IDs A1, A2, ...) |
| `data/records_other_sources.csv` | records found outside these searches, with decisions |
| `data/screening_title_abstract*.csv` | title/abstract decision per record, one file per search, with road user, method, countries and culture construct |
| `data/screening_resolutions.csv` | decisions that override the title/abstract decision: undecided records, duplicate reports, records judged on their title alone |
| `data/charting.csv` | charted data for each included source (countries, road users, method, culture construct, sample, outcome, direction, main finding, implication for automated vehicles) |
| `data/crossref_metadata.csv` | Crossref match, DOI, publication details and link per included source |
| `data/citation_keys.csv` | the citation key `analysis.py` gives each included source |
| `data/included_sources.bib` | BibTeX entries of the included sources, written by `analysis.py` |
| `data/who_road_death_rates.csv` | WHO estimated road traffic deaths per 100,000 population, latest year per country |
| `data/screening_batches_raw/` | screening batches and decisions, as screened |
| `data/search_exports/` | raw exports of the searches (2026-12-18 and 2026-12-19); the Web of Science export files are not shared, because Clarivate's licence does not allow it, so `data/records_wos.csv` holds the records taken from them |

## Run

The analysis needs Python 3.10 or later and matplotlib:

```bash
uv run --with matplotlib python analysis.py
```

It reads `data/`, writes the figures to `figures/` and the bibliography to `data/included_sources.bib`, and prints every value and table. Options:

- `--figures DIR ...` writes the figures to other folders as well.
- `--latex FILE ...` fills blocks in LaTeX or BibTeX files that are marked `% >>> generated:<name>` and `% <<< generated:<name>`: `numbers` (every value as a LaTeX macro), `bibliography`, and the tables (`tab_exclusions`, `tab_constructs`, `tab_user_method`, `tab_included`).

## Rebuild the data

These steps are needed only to repeat the searches or to refresh the metadata; they need network access.

```bash
python3 search_openalex.py search
```

```bash
python3 search_openalex.py chase
```

```bash
python3 search_openalex.py supplement
```

```bash
python3 search_databases.py import wos data/search_exports/wos_1.txt data/search_exports/wos_2.txt
```

The Web of Science step needs your own export (Web of Science Core Collection, Advanced search with the string from `python3 search_databases.py query wos`, Export, Tab delimited, Full record).

```bash
python3 fetch_metadata.py
```

```bash
python3 fetch_who.py
```
