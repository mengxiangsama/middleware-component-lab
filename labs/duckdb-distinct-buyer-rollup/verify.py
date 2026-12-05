from pathlib import Path

import duckdb

db = duckdb.connect()
try:
    db.execute("""
        CREATE TABLE payment_order(
          order_id VARCHAR PRIMARY KEY, paid_day DATE, status VARCHAR,
          channel VARCHAR, member_id VARCHAR, amount_cents BIGINT
        )
    """)
    db.executemany(
        "INSERT INTO payment_order VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("o1", "2026-12-05", "PAID", "app", "u1", 1200),
            ("o2", "2026-12-05", "PAID", "web", "u1", 800),
            ("o3", "2026-12-05", "PAID", "app", "u2", 300),
            ("o4", "2026-12-05", "PAID", None, "u3", 700),
            ("o5", "2026-12-05", "PAID", "web", None, 900),
            ("o6", "2026-12-05", "PENDING", "web", "u4", 5000),
            ("o7", "2026-12-06", "PAID", "app", "u5", 500),
        ],
    )
    sql = Path(__file__).with_name("report.sql").read_text(encoding="utf-8")
    rows = db.execute(sql, ["2026-12-05"]).fetchall()
    assert rows == [
        (0, "app", 2, 2, 1500),
        (0, "web", 2, 1, 1700),
        (0, None, 1, 1, 700),
        (1, None, 5, 3, 3900),
    ], rows

    details, total = rows[:-1], rows[-1]
    assert sum(row[2] for row in details) == total[2]
    assert sum(row[4] for row in details) == total[4]
    assert sum(row[3] for row in details) == 4 != total[3]
    assert db.execute(sql, ["2026-12-06"]).fetchall() == [
        (0, "app", 1, 1, 500), (1, None, 1, 1, 500)
    ]
    # An empty match is not proof of data freshness; the total SQL sum remains NULL.
    assert db.execute(sql, ["2026-12-07"]).fetchall() == [
        (1, None, 0, 0, None)
    ]
    print(f"DuckDB {duckdb.__version__}: paid=5, members=3, cents=3900; channel member sum=4")
    print("unknown channel has 1 order; unknown channel and total have distinct grouping IDs")
finally:
    db.close()
