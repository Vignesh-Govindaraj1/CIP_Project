# Film data integration and quality

This repository preserves the original **Group 55** academic project,
*Lights, Camera, Analysis*, on film earnings, awards and audience/critic
ratings. The existing [group report](Group55_Documentation.pdf) describes
the contributions:

- Student A — Daria Onishchuk: film earnings/IMDb data preparation.
- Student B — Alina Yaroshchuk: awards data preparation.
- Student C — Vignesh Govindaraj: ratings data acquisition, cleaning,
  enrichment and MariaDB import.

The original report, archives and video are unchanged. The archives and
video are tracked with Git LFS. Original source payloads and data rights
have not been independently verified; this README does not claim
historical execution or individual ownership of team work.

## Independent synthetic ETL demonstration

This AI-assisted extension illustrates the data quality and integration
problem without reusing any group code, datasets or media. It generates
three fictional CSV feeds (films, reviews, award events), normalizes
Unicode titles and year, validates numeric bounds, and removes identical
duplicates. Conflicting records are quarantined from the accepted data
and counted by reason rather than arbitrarily selecting a winner.

The integration uses a title/year key, pre-aggregates valid award events
and left joins at one row per film. Missing observations remain SQL NULL
rather than zero. Unmatched review and award records are counted. The
SQLite demo snapshot is loaded transactionally with a composite primary key;
a failed load rolls back. SQLite is chosen for local reproducibility, not
as a claim of MariaDB compatibility.

### Run locally

Python 3.12; standard library only (no runtime install or database server).

```bash
python -m unittest discover -s tests -v
python -m research.film_etl --output output
```

This creates synthetic CSVs, `output/quality.json` and
`output/film_demo.sqlite`. Use a dedicated demo output directory; rerunning
replaces the generated fixture and demo table.

Example query:

```sql
SELECT title_key, release_year, critic_score, observed_wins
FROM film_summary
ORDER BY release_year, title_key;
```

### Default fixture results

| Source | Input rows | Accepted keys | Duplicate rows removed | Rejected rows |
| --- | ---: | ---: | ---: | ---: |
| Films | 8 | 8 | 0 | 0 |
| Reviews | 11 | 6 | 1 | 4 |
| Awards | 9 | 6 | 1 | 2 |

Eight film rows load to SQLite. There are three films without an accepted
review, four without accepted award events, one unmatched review key and
one unmatched award event. These are deterministic fixture checks, not
findings about real films.

Title/year is a conservative teaching key but cannot uniquely identify all
real films. No fuzzy matching or external scraping is performed. Award
counts describe accepted events only, not complete award histories; rejects
are summarized, not retained as raw records. Real integration requires
licensed datasets, stable identifiers and documented reconciliation rules.
