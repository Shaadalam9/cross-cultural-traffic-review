# Culture on the road: a scoping review of cross-cultural differences in road user behaviour

Working protocol, draft 1 (2026-12-18)

## Decision

**Type:** a scoping review following PRISMA-ScR.
**Angle:** a broad lens covering culture and methods across all road users, with a dedicated section on automated vehicles.

Why this suits the PhD:
- It frames the whole thesis. The global dashcam work (CROWD, *Pedestrian Planet*) answers the methods gap the review shows, rather than sitting in one narrow corner of it.
- Scoping reviews fit a field that mixes questionnaires, simulators and video, where effect sizes cannot be pooled.
- It differs from the existing reviews, which are all narrower:
  - Dong et al. (2024, ITSC): implicit driving cues, a conference paper.
  - "Towards Cross-Cultural Intelligent Vehicles: A Review" (2023): only about vehicles.
  - "Pedestrian Behavior in Japan and Germany: A Review" (2021): two countries.
  - "Cultural factors ... aberrant driving behaviours in LMICs" (2026): only drivers in low- and middle-income countries.
- The section on automated vehicles keeps the review relevant to AutomotiveUI and IV readers without narrowing its scope.

## Research questions

1. **RQ1:** How is "culture" defined and measured in traffic research? For example national identity, Hofstede or GLOBE dimensions, traffic safety culture, or proxies such as GDP, Gini and road mortality.
2. **RQ2:** Which methods are used, in which countries, and with how many countries per study? Which regions are missing?
3. **RQ3:** Which behavioural differences are consistent across studies, for drivers, pedestrians, cyclists, and their interactions?
4. **RQ4:** What do these differences imply for automated vehicles: eHMIs, behaviour models that must work across countries, and training datasets?
5. **RQ5:** What are the gaps, and what research agenda follows from them?

## Eligibility

**Include:**
- Empirical or review work that compares road user behaviour, attitudes or perception between two or more countries or cultural groups.
- A single-country study only if it explicitly tests a cultural construct.

**Exclude:**
- Acceptance of automated vehicles with no behavioural component, such as studies of willingness to buy.
- Crash statistics without behaviour.
- Freight and aviation.
- Papers not in English.
- Duplicate preprints.

**Years:** no restriction (decision Shadab, 2026-12-19); the review also describes how methods and constructs changed over time.

**Full-text check:** sources that could not be settled from the title and abstract are checked against the full text, or else against an abstract found in another index (column `checked_against` of `data/screening_resolutions.csv`). Sources whose full text cannot be retrieved are excluded with the reason "full text not retrieved" (decision Shadab, 2026-12-20).

## Search

- **Databases:** OpenAlex (main search) and Web of Science Core Collection, plus Consensus for a first pass and backward and forward citation chasing. A supplementary OpenAlex search with further terms for comparisons between countries and groups (international comparison, nationality, immigrant, ethnic and others) was added on 2026-12-19 after a check of the main string (decision Shadab, 2026-12-19). Scopus was searched with the same string (739 hits, exported on 2026-12-19; decision Shadab, 2026-12-19); IEEE Xplore (all metadata, 176 hits) and the ACM Digital Library (ACM Guide to Computing Literature; titles, abstracts and keywords, 236 records after removing records exported twice) were searched with the same string on 2026-12-19 (decision Shadab, 2026-12-19). A second supplementary OpenAlex search for studies that used crowdsourcing (crowdsourcing platforms, YouTube or dashcam video, street-level imagery) combined with the road-user and road blocks and terms for countries was added on 2026-12-19, because such studies often describe a multi-country sample without the culture terms (261 hits; decision Shadab, 2026-12-19). Its records were screened with the same eligibility criteria: a crowdsourced study is included only if it compares countries or cultural groups.
- **Search string, as run in Scopus on 2026-12-19** (`python3 search_databases.py query scopus` prints it; the same three blocks were used in OpenAlex, Web of Science, IEEE Xplore and the ACM Digital Library, in each database's syntax; see `search_databases.py` and `search_openalex.py`):

```
TITLE-ABS-KEY("cross-cultural" OR "cross-national" OR intercultural OR "between countries" OR "multi-country" OR "national culture" OR "traffic safety culture" OR "road safety culture" OR "traffic climate" OR "cultural differences" OR "cultural dimensions")
AND TITLE-ABS-KEY(pedestrian OR pedestrians OR driver OR drivers OR cyclist OR cyclists OR motorcyclist OR motorcyclists OR "road user" OR "road users" OR "automated vehicle" OR "automated vehicles" OR "autonomous vehicle" OR "autonomous vehicles")
AND TITLE-ABS-KEY(traffic OR road OR crossing OR driving OR "road safety")
```

  The draft string first written here used truncation (`cultur*`, `driver*`, `behavio*`) and a behaviour block; it was replaced by the string above before the database searches were run, because OpenAlex, the main database, does not support truncation, and the same string was then used in every database so that the searches are comparable (2026-12-19).

- Backward and forward citation chasing from the included papers.

## Data extraction (one row per included paper)

| Field | Content |
|---|---|
| Bibliographic | authors, year, venue |
| Countries | list, number, regions |
| Culture construct | how it is defined and measured (RQ1) |
| Road user(s) | driver, pedestrian, cyclist, interaction with automated vehicles |
| Method | survey, observation or video, simulator or VR, qualitative, modelling |
| Sample | number of participants or observations |
| Outcome measures | e.g. DBQ scores, crossing time, gap acceptance, eHMI comprehension |
| Key finding | one sentence |
| Implication for automated vehicles | if any |

## Figures (generated by the analysis code from the extraction table)

- Publications per year, by method.
- World map of the countries studied, with counts.
- Matrix of road user by method.
- Histogram of the number of countries per study.

## Outline

1. Introduction: why culture matters for road safety and automation.
2. Method: PRISMA-ScR, search, screening, extraction.
3. Defining culture in traffic research (RQ1).
4. Methods and geographic coverage (RQ2).
5. Findings by road user (RQ3): drivers, pedestrians, cyclists, interactions.
6. Implications for automated vehicles (RQ4).
7. Gaps and research agenda (RQ5).
8. Conclusion.

## Status

- **First-pass search** (Consensus, 300 records) is in `screening.csv`. The tags are automatic keyword guesses and must be checked by hand.
  - 126 of the 300 records mention culture or countries. The rest are mostly studies of AV acceptance, likely to be excluded.
  - Among the 126, keywords most often point to drivers (99), then automated vehicles (78), pedestrians (54) and cyclists (24). Surveys (70) dominate observation (34) and simulator studies (25).
- **Next:**
  1. Run the search string in Scopus and Web of Science (needs your TU/e access).
  2. Merge and deduplicate the results.
  3. Screen titles and abstracts with a second screener for reliability.
