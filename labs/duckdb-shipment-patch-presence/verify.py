from pathlib import Path
import duckdb

SQL = Path(__file__).with_name("project.sql").read_text()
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


def validate_order(rows):
    with duckdb.connect(":memory:") as con:
        con.execute("CREATE TABLE orders(order_id VARCHAR PRIMARY KEY)")
        con.executemany("INSERT INTO orders VALUES (?)", [(k,) for k in "ABCDEF"])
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
        con.executemany("INSERT INTO patches VALUES (?, ?, ?)", rows)
        actual = con.execute(SQL).fetchall()
        assert actual == EXPECTED, actual
        for candidate in (("B", 2, '{"tracking":"changed"}'), ("D", 1, '{"tracking":42}')):
            try:
                con.execute("INSERT INTO patches VALUES (?, ?, ?)", candidate)
            except duckdb.ConstraintException:
                pass
            else:
                raise AssertionError(f"bad fixture row accepted: {candidate}")
        assert con.execute(SQL).fetchall() == actual
        return actual


if __name__ == "__main__":
    actual = validate_order(PATCHES)
    assert validate_order(list(reversed(PATCHES))) == actual
    print("DuckDB", duckdb.__version__)
    print("order / order rev / tracking rev / tracking / state / wrong missing / wrong null")
    for row in actual:
        print(row)
    print("reverse import identical; duplicate revisions and numeric tracking rejected")
