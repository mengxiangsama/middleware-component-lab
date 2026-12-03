import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

import duckdb
import sqlglot
from sqlglot.errors import ErrorLevel, ParseError

SOURCE = Path(__file__).with_name("shipment_report.sqlite.sql")
SHIPMENTS = [
    ("2026-12-01 23:59:59", "EAST", "SHIPPED", 775),
    ("2026-12-02 00:00:00", "EAST", "SHIPPED", 420),
    ("2026-12-02 08:12:00", "EAST", "SHIPPED", None),
    ("2026-12-02 08:12:00", "WEST", "SHIPPED", 900),
    ("2026-12-02 08:12:00", "WEST", "CANCELLED", 99999),
]


def translate_report(query):
    translated = sqlglot.transpile(
        query,
        read="sqlite",
        write="duckdb",
        unsupported_level=ErrorLevel.RAISE,
        pretty=True,
    )
    return translated[0]


def create_fixture(connection):
    connection.execute("""
        CREATE TABLE shipments (
            shipped_at TIMESTAMP NOT NULL,
            warehouse VARCHAR NOT NULL,
            status VARCHAR NOT NULL,
            freight_fen INTEGER
        )
    """)
    connection.executemany("INSERT INTO shipments VALUES (?, ?, ?, ?)", SHIPMENTS)


class TranslatedReportTest(unittest.TestCase):
    def test_runs_the_source_and_translated_reports_on_identical_input(self):
        source = SOURCE.read_text(encoding="utf-8")
        translated = translate_report(source)
        with closing(sqlite3.connect(":memory:")) as original, duckdb.connect(":memory:") as target:
            create_fixture(original)
            create_fixture(target)
            old_rows = original.execute(source).fetchall()
            new_rows = target.execute(translated).fetchall()
            self.assertEqual([("2026-12-01", "EAST", 1, 775), ("2026-12-02", "EAST", 2, 420),
                              ("2026-12-02", "WEST", 1, 900)], old_rows)
            self.assertEqual(old_rows, new_rows)
            self.assertEqual("report day", target.description[0][0])
            with self.assertRaises(duckdb.ParserException):
                target.execute(source)
        print("Translated query:\n" + translated)
        print("SQLite and DuckDB rows: " + repr(new_rows))

    def test_rejects_incomplete_sql_during_translation(self):
        with self.assertRaises(ParseError):
            translate_report("SELECT freight_fen FROM")
