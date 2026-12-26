"""Independent, synthetic film-data quality and integration example."""
import argparse
import csv
import json
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

SCHEMAS = {
    "films": ("title", "year", "gross_eur"),
    "reviews": ("title", "year", "critic_score", "audience_score"),
    "awards": ("title", "year", "category", "won"),
}
# All titles, ratings, revenue and award events are fictional.
FIXTURE = {
    "films": [
        ("Winter Circuit", 2021, 1200000), ("Winter Circuit", 2023, 2400000),
        ("Écho du Lac", 2022, 800000), ("Steel Horizon", 2023, 3100000),
        ("Quiet Signals", 2024, 600000), ("Blue Relay", 2024, 950000),
        ("Glass Orchard", 2023, 420000), ("Northbound Lantern", 2022, 510000),
    ],
    "reviews": [
        (" winter  circuit ", 2021, 72, 81), ("WINTER CIRCUIT", 2021, 72, 81),
        ("Winter Circuit", 2023, 83, 90), ("E\u0301cho du Lac", 2022, 91, ""),
        ("Steel Horizon", 2023, 78, 70), ("Steel Horizon", 2023, 79, 70),
        ("Quiet Signals", 2024, 105, 50), ("Blue Relay", 2024, "", 68),
        ("Glass Orchard", 2023, 65, 75), ("Unlisted Film", 2023, 50, 59),
        ("Bad Date", "unknown", 30, 40),
    ],
    "awards": [
        ("Winter Circuit", 2021, "Editing", "yes"),
        ("WINTER CIRCUIT", 2021, "Editing", "yes"),
        ("Winter Circuit", 2021, "Sound", "no"),
        ("Winter Circuit", 2023, "Sound", "yes"),
        ("Écho du Lac", 2022, "Photography", "no"),
        ("Steel Horizon", 2023, "Sound", "yes"),
        ("Steel Horizon", 2023, "Sound", "no"),
        ("Blue Relay", 2024, "Editing", "no"),
        ("Unknown Film", 2020, "Editing", "yes"),
    ],
}


def normalized_text(value):
    if not isinstance(value, str):
        raise ValueError("invalid_text")
    result = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not result:
        raise ValueError("missing_text")
    return result


def integer(value, minimum, maximum, reason):
    try:
        number = int(value)
    except (ValueError, TypeError):
        raise ValueError(reason) from None
    if not minimum <= number <= maximum:
        raise ValueError(reason)
    return number


def score(value):
    # Missing is unknown, not zero; malformed values are rejected.
    return None if value.strip() == "" else integer(value, 0, 100, "invalid_score")


def parse_row(source, row):
    key = (normalized_text(row["title"]), integer(row["year"], 1888, 2100, "invalid_year"))
    if source == "films":
        return key, (integer(row["gross_eur"], 0, 10**12, "invalid_gross"),)
    if source == "reviews":
        values = (score(row["critic_score"]), score(row["audience_score"]))
        if values == (None, None):
            raise ValueError("missing_scores")
        return key, values
    if source == "awards":
        category = normalized_text(row["category"])
        won = row["won"].strip().casefold()
        if won not in ("yes", "no"):
            raise ValueError("invalid_award_result")
        return (*key, category), (int(won == "yes"),)
    raise ValueError("unknown_source")


def clean_source(path, source):
    candidates = defaultdict(list)
    rejected = Counter()
    rows = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != SCHEMAS[source]:
            raise ValueError(f"{source}: unexpected CSV header")
        for row in reader:
            rows += 1
            if None in row or any(value is None for value in row.values()):
                rejected["malformed_row"] += 1
                continue
            try:
                key, values = parse_row(source, row)
            except ValueError as exc:
                rejected[str(exc)] += 1
                continue
            candidates[key].append(values)
    cleaned = {}
    duplicates = 0
    for key, values in sorted(candidates.items()):
        if len(set(values)) != 1:
            # Never keep an arbitrary first value when duplicate records disagree.
            rejected["conflicting_key"] += len(values)
        else:
            cleaned[key] = values[0]
            duplicates += len(values) - 1
    return cleaned, {
        "input_rows": rows,
        "accepted_keys": len(cleaned),
        "duplicate_rows_removed": duplicates,
        "rejected_rows": sum(rejected.values()),
        "rejection_reasons": dict(sorted(rejected.items())),
    }


def integrate(films, reviews, awards):
    award_counts = defaultdict(lambda: [0, 0])
    for key, (won,) in awards.items():
        film_key = key[:2]
        award_counts[film_key][0] += 1
        award_counts[film_key][1] += won
    rows = []
    for key, (gross,) in sorted(films.items()):
        critics, audience = reviews.get(key, (None, None))
        nominations, wins = award_counts.get(key, (None, None))
        rows.append((*key, gross, critics, audience, nominations, wins))
    return rows, {
        "output_films": len(rows),
        "films_without_review": len(films.keys() - reviews.keys()),
        "films_without_award_events": len(films.keys() - award_counts.keys()),
        "unmatched_review_keys": len(reviews.keys() - films.keys()),
        "unmatched_award_events": sum(key[:2] not in films for key in awards),
    }


def load_snapshot(database, rows):
    """Replace only the demo's summary table in one transaction."""
    with sqlite3.connect(database) as connection:
        connection.execute("BEGIN")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS film_summary (
                title_key TEXT NOT NULL, release_year INTEGER NOT NULL,
                gross_eur INTEGER NOT NULL CHECK(gross_eur >= 0),
                critic_score INTEGER CHECK(critic_score BETWEEN 0 AND 100),
                audience_score INTEGER CHECK(audience_score BETWEEN 0 AND 100),
                observed_nominations INTEGER CHECK(observed_nominations >= 0),
                observed_wins INTEGER CHECK(observed_wins BETWEEN 0 AND observed_nominations),
                PRIMARY KEY(title_key, release_year)
            )
        """)
        connection.execute("DELETE FROM film_summary")
        connection.executemany("INSERT INTO film_summary VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return connection.execute("SELECT COUNT(*) FROM film_summary").fetchone()[0]


def create_fixture(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for source, rows in FIXTURE.items():
        with (directory / f"{source}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(SCHEMAS[source])
            writer.writerows(rows)


def run_pipeline(input_dir, database):
    cleaned, quality = {}, {}
    for source in SCHEMAS:
        cleaned[source], quality[source] = clean_source(input_dir / f"{source}.csv", source)
    rows, integration = integrate(cleaned["films"], cleaned["reviews"], cleaned["awards"])
    loaded = load_snapshot(database, rows)
    return {"sources": quality, "integration": integration, "sqlite_rows": loaded}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    fixture = args.output / "synthetic-input"
    create_fixture(fixture)
    result = run_pipeline(fixture, args.output / "film_demo.sqlite")
    report = json.dumps(result, indent=2, allow_nan=False) + "\n"
    (args.output / "quality.json").write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
