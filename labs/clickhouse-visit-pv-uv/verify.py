import json
from pathlib import Path
from tempfile import TemporaryDirectory

from chdb.session import Session


def rows(session, sql, **params):
    result = session.query(sql, "JSONEachRow", params=params or None)
    return [json.loads(line) for line in str(result).splitlines()]


report = Path(__file__).with_name("report.sql").read_text()
with TemporaryDirectory(prefix="clickhouse-visit-") as path:
    db = Session(path)
    try:
        db.query("""
            CREATE TABLE page_visit (
              page String, event_id String, visited_at DateTime64(6, 'UTC'),
              member_id Nullable(UInt64)
            ) ENGINE = MergeTree ORDER BY (page, visited_at, event_id)
        """)
        db.query("""
            INSERT INTO page_visit VALUES
              ('home','before','2026-12-07 15:59:59.999999',999),
              ('home','a','2026-12-07 16:00:00.000000',1),
              ('home','b','2026-12-07 17:00:00.000000',2),
              ('home','c','2026-12-07 17:00:00.000000',2),
              ('home','d','2026-12-07 17:01:00.000000',0),
              ('home','e','2026-12-08 15:59:59.999999',NULL),
              ('home','f','2026-12-08 16:00:00.000000',2),
              ('home','g','2026-12-08 16:01:00.000000',3),
              ('home','h','2026-12-09 15:59:59.999999',NULL),
              ('home','after','2026-12-09 16:00:00.000000',998),
              ('cart','i','2026-12-08 16:00:00.000000',999)
        """)
        db.query("""INSERT INTO page_visit VALUES
              ('home','c','2026-12-07 17:00:00.000000',2),
              ('home','d','2026-12-07 17:01:00.000000',NULL)""")
        args = dict(page="home", start_day="2026-12-08", end_day="2026-12-10")
        actual = rows(db, report, **args)
        keys = ("grain", "report_day", "pv", "login_pv", "guest_pv", "login_uv")
        def flat(result):
            return [tuple(row[key] for key in keys) for row in result]

        assert flat(actual) == [
            ("DAY", "2026-12-08", 5, 3, 2, 2),
            ("DAY", "2026-12-09", 3, 2, 1, 2),
            ("PERIOD", None, 8, 5, 3, 3),
        ], actual
        assert sum(row["login_uv"] for row in actual if row["grain"] == "DAY") == 4
        cart = rows(db, report, **(args | {"page": "cart"}))
        assert flat(cart) == [("DAY", "2026-12-09", 1, 1, 0, 1), ("PERIOD", None, 1, 1, 0, 1)], cart
        guest = rows(db, report, **(args | {"page": "absent"}))
        assert flat(guest) == [("PERIOD", None, 0, 0, 0, 0)], guest
        day = rows(db, report, **(args | {"start_day": "2026-12-09"}))
        assert flat(day) == [("DAY", "2026-12-09", 3, 2, 1, 2), ("PERIOD", None, 3, 2, 1, 2)], day
        baseline = rows(db, """
            SELECT count() AS raw_pv, uniqExact(ifNull(member_id, 0)) AS bad_uv
            FROM page_visit WHERE page='home'
             AND visited_at >= toDateTime64('2026-12-08',6,'Asia/Shanghai')
             AND visited_at < toDateTime64('2026-12-10',6,'Asia/Shanghai')
        """)
        assert baseline == [{"raw_pv": 10, "bad_uv": 4}], baseline
        print("ClickHouse", str(db.query("SELECT version()")).strip())
        print(f"daily + period={flat(actual)}; naive={baseline}; empty={flat(guest)}")
    finally:
        db.close()
