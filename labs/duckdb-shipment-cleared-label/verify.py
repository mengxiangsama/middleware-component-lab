from pathlib import Path

import duckdb

QUERY = Path(__file__).with_name("project.sql").read_text(encoding="utf-8")
FIXTURES = [
    ("A", 1, "2026-12-07 09:00:00", "000021"),
    ("A", 2, "2026-12-07 09:01:00", None),
    ("B", 1, "2026-12-07 09:01:00", "000038"),
    ("B", 2, "2026-12-07 09:01:00", "000052"),
    ("D", 1, "2026-12-07 09:01:00", None),
]
EXPECTED = [
    ("A", 2, "000021", None, "NO_CURRENT_LABEL"),
    ("B", 2, "000052", "000052", "HAS_CURRENT_LABEL"),
    ("C", None, None, None, "NO_HISTORY"),
    ("D", 1, None, None, "NO_CURRENT_LABEL"),
]


def run(events):
    with duckdb.connect(":memory:") as db:
        db.execute("""
            CREATE TABLE expected_orders (order_id VARCHAR PRIMARY KEY);
            INSERT INTO expected_orders VALUES ('A'), ('B'), ('C'), ('D');
            CREATE TABLE label_events (
              order_id VARCHAR,
              revision INTEGER CHECK (revision > 0),
              recorded_at TIMESTAMP NOT NULL,
              tracking_id VARCHAR,
              PRIMARY KEY (order_id, revision)
            );
        """)
        db.executemany("INSERT INTO label_events VALUES (?, ?, ?, ?)", events)
        rows = db.execute(QUERY).fetchall()
        assert rows == EXPECTED, rows
        assert [r[0] for r in rows if r[2] is not None] == ["A", "B"], rows
        assert [r[0] for r in rows if r[3] is not None] == ["B"], rows

        try:
            db.execute("INSERT INTO label_events VALUES ('A', 2, '2026-12-07 09:01:00', '000099')")
        except duckdb.ConstraintException:
            pass
        else:
            raise AssertionError("the ambiguous revision was accepted")
        assert db.execute(QUERY).fetchall() == rows
        return rows


if __name__ == "__main__":
    print(f"DuckDB {duckdb.__version__}")
    first, reverse = run(FIXTURES), run(list(reversed(FIXTURES)))
    assert first == reverse
    for row in first:
        print(row)
    print("PASS: old label A clears, B keeps 000052, missing history distinct, unique revisions enforced")
