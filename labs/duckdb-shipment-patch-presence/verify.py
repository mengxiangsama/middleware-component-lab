from pathlib import Path
import duckdb

HERE = Path(__file__).resolve().parent
SQL = (HERE / "project.sql").read_text()
SCHEMA = (HERE / "schema.sql").read_text()
PATCHES = [
    ("A", 1, '{"tracking":"000021"}'), ("A", 2, '{"note":"packed"}'),
    ("B", 1, '{"tracking":"000052"}'), ("B", 2, '{"tracking":null}'),
    ("C", 1, '{"tracking":"000062"}'), ("C", 2, '{"tracking":null}'), ("C", 3, '{"note":"held"}'),
    ("E", 2, '{"note":"waiting"}'),
    ("F", 1, '{"tracking":"000071"}'), ("F", 2, '{"tracking":"000072"}'),
]
EXPECTED = [
    ("A", 2, 1, "000021", "CURRENT", None, "000021"),
    ("B", 2, 2, None, "CLEARED", None, "000052"),
    ("C", 3, 2, None, "CLEARED", None, "000062"),
    ("D", None, None, None, "NO_HISTORY", None, None),
    ("E", 2, None, None, "NEVER_REPORTED", None, None),
    ("F", 2, 2, "000072", "CURRENT", "000072", "000072"),
]


def check(ok, context):
    if not ok:
        raise AssertionError(context)


def validate_order(rows):
    with duckdb.connect(":memory:") as con:
        con.execute(SCHEMA)
        con.executemany("INSERT INTO orders VALUES (?)", [(k,) for k in "ABCDEF"])
        con.executemany("INSERT INTO patches VALUES (?, ?, ?)", rows)
        actual = con.execute(SQL).fetchall()
        check(actual == [row[:5] for row in EXPECTED], actual)
        # The two deliberately wrong values belong in the test, not the report.
        wrong = con.execute("""
            SELECT o.order_id,
                   arg_max_null(json_extract_string(payload, '$.tracking'), revision),
                   arg_max(json_extract_string(payload, '$.tracking'), revision)
            FROM orders o LEFT JOIN patches p USING (order_id)
            GROUP BY o.order_id ORDER BY o.order_id
        """).fetchall()
        check(wrong == [(row[0], *row[5:]) for row in EXPECTED], wrong)
        # Direct SQL also rejects top-level duplicates, including escaped keys.
        for candidate in (
            ("B", 2, '{"tracking":"changed"}'),
            ("D", 1, '{"tracking":42}'),
            ("D", 1, '{"tracking":"000021","tracking":null}'),
            ("D", 1, '{"tracking":null,"tracking":"000021"}'),
            ("D", 1, r'{"\u0074racking":"000021","tracking":null}'),
        ):
            try:
                con.execute("INSERT INTO patches VALUES (?, ?, ?)", candidate)
            except duckdb.ConstraintException:
                pass
            else:
                raise AssertionError(f"bad fixture row accepted: {candidate}")
        check(con.execute(SQL).fetchall() == actual, "rejected row changed the projection")
        return actual


def check_legacy():
    # Simulate the original table before the uniqueness check on JSON member names.
    with duckdb.connect(":memory:") as con:
        con.execute("CREATE TABLE orders(order_id VARCHAR PRIMARY KEY)")
        con.execute("INSERT INTO orders VALUES ('A'), ('B'), ('C'), ('D')")
        con.execute("""
            CREATE TABLE patches(
                order_id VARCHAR REFERENCES orders(order_id),
                revision INTEGER NOT NULL CHECK (revision > 0),
                payload JSON NOT NULL CHECK (
                    json_type(payload) = 'OBJECT' AND
                    (NOT json_exists(payload, '$.tracking') OR
                     json_type(payload, '$.tracking') IN ('VARCHAR', 'NULL'))
                ),
                PRIMARY KEY (order_id, revision)
            )
        """)
        con.executemany("INSERT INTO patches VALUES (?, ?, ?)", [
            ("A", 1, '{"tracking":"000020"}'),
            ("A", 2, '{"tracking":"000021","tracking":null}'),
            ("A", 3, '{"note":"packed"}'),
            ("B", 2, '{"tracking":null,"tracking":"000021"}'),
            ("C", 2, r'{"\u0074racking":"000021","tracking":42}'),
            ("D", 2, '{"tracking":"000071"}'),
        ])
        first = con.execute("""
            SELECT order_id, json_extract_string(payload, '$.tracking')
            FROM patches WHERE revision=2 ORDER BY order_id
        """).fetchall()
        check(first == [("A", "000021"), ("B", None), ("C", "000021"), ("D", "000071")], first)
        current = con.execute(SQL).fetchall()
        check(current == [
            ("A", 3, None, None, "DUPLICATE_KEYS"),
            ("B", 2, None, None, "DUPLICATE_KEYS"),
            ("C", 2, None, None, "DUPLICATE_KEYS"),
            ("D", 2, 2, "000071", "CURRENT"),
        ], current)
        print("legacy: first path value=000021/NULL/000021; A,B,C=DUPLICATE_KEYS; D=000071")


if __name__ == "__main__":
    actual = validate_order(PATCHES)
    check(validate_order(list(reversed(PATCHES))) == actual, "input order mattered")
    print("DuckDB", duckdb.__version__)
    check_legacy()
    print("order / order rev / tracking rev / tracking / state")
    for row in actual:
        print(row)
    print("reverse import identical; duplicate revisions and numeric tracking rejected")
