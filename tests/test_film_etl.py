import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from research.film_etl import (
    SCHEMAS,
    clean_source,
    create_fixture,
    integrate,
    load_snapshot,
    normalized_text,
    run_pipeline,
)


class FilmETLTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.database = self.directory / "demo.sqlite"
        create_fixture(self.directory)

    def test_unicode_normalization_preserves_non_english_titles(self):
        self.assertEqual(normalized_text(" E\u0301CHO   du Lac "), "écho du lac")
        self.assertEqual(normalized_text("  映画 "), "映画")
        self.assertNotEqual(normalized_text("A-B"), normalized_text("AB"))

    def test_reviews_validate_and_quarantine_conflicts(self):
        cleaned, quality = clean_source(self.directory / "reviews.csv", "reviews")
        self.assertEqual(cleaned[("winter circuit", 2021)], (72, 81))
        self.assertEqual(cleaned[("winter circuit", 2023)], (83, 90))
        self.assertEqual(cleaned[("écho du lac", 2022)], (91, None))
        self.assertEqual(cleaned[("blue relay", 2024)], (None, 68))
        self.assertNotIn(("steel horizon", 2023), cleaned)
        self.assertNotIn(("quiet signals", 2024), cleaned)
        self.assertEqual(quality["rejection_reasons"],
                         {"conflicting_key": 2, "invalid_score": 1, "invalid_year": 1})

    def test_source_rows_are_fully_accounted_for(self):
        for source in SCHEMAS:
            _, q = clean_source(self.directory / f"{source}.csv", source)
            self.assertEqual(q["input_rows"], q["accepted_keys"] +
                             q["duplicate_rows_removed"] + q["rejected_rows"])

    def test_order_does_not_change_results(self):
        path = self.directory / "reviews.csv"
        before = clean_source(path, "reviews")
        with path.open(encoding="utf-8", newline="") as stream:
            header, *rows = list(csv.reader(stream))
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(reversed(rows))
        self.assertEqual(before, clean_source(path, "reviews"))

    def test_malformed_csv_is_not_silently_accepted(self):
        path = self.directory / "reviews.csv"
        path.write_text("title,year,critic_score,audience_score\n"
                        "Test,2022,50\nTest,2022,50,60,extra\n"
                        "Valid,2023,0,100\nNo score,2020,,\n", encoding="utf-8")
        cleaned, q = clean_source(path, "reviews")
        self.assertEqual(cleaned, {("valid", 2023): (0, 100)})
        self.assertEqual(q["rejection_reasons"], {"malformed_row": 2, "missing_scores": 1})
        path.write_text("year,title,critic_score,audience_score\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected CSV header"):
            clean_source(path, "reviews")

    def test_join_keeps_film_grain_and_missingness(self):
        films, reviews, awards = [
            clean_source(self.directory / f"{source}.csv", source)[0] for source in SCHEMAS
        ]
        rows, q = integrate(films, reviews, awards)
        self.assertEqual(len(rows), len(films))
        keyed = {row[:2]: row[2:] for row in rows}
        self.assertEqual(keyed[("winter circuit", 2021)], (1200000, 72, 81, 2, 1))
        self.assertEqual(keyed[("winter circuit", 2023)], (2400000, 83, 90, 1, 1))
        self.assertEqual(keyed[("blue relay", 2024)], (950000, None, 68, 1, 0))
        self.assertEqual(keyed[("steel horizon", 2023)], (3100000, None, None, None, None))
        self.assertEqual(q, {"output_films": 8, "films_without_review": 3,
                             "films_without_award_events": 4,
                             "unmatched_review_keys": 1, "unmatched_award_events": 1})

    def test_database_snapshot_is_idempotent(self):
        first = run_pipeline(self.directory, self.database)
        with sqlite3.connect(self.database) as connection:
            first_rows = connection.execute("SELECT * FROM film_summary ORDER BY 1,2").fetchall()
        second = run_pipeline(self.directory, self.database)
        with sqlite3.connect(self.database) as connection:
            second_rows = connection.execute("SELECT * FROM film_summary ORDER BY 1,2").fetchall()
        self.assertEqual(first, second)
        self.assertEqual(first_rows, second_rows)
        self.assertEqual(first["sqlite_rows"], 8)

    def test_failed_snapshot_rolls_back(self):
        run_pipeline(self.directory, self.database)
        with sqlite3.connect(self.database) as connection:
            before = connection.execute("SELECT * FROM film_summary ORDER BY 1,2").fetchall()
        with self.assertRaises(sqlite3.IntegrityError):
            load_snapshot(self.database, [
                ("valid", 2023, 10, 90, 60, 1, 0),
                ("invalid", 2023, 10, 101, 60, 1, 0),
            ])
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("SELECT * FROM film_summary ORDER BY 1,2").fetchall(),
                             before)


if __name__ == "__main__":
    unittest.main()
