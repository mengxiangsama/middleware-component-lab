"""Test append-only aggregate states versus authoritative event revisions on 22.8."""
from pathlib import Path
import signal
import sys

from verify import rows
from verify_server import main, terminate

REPORT = Path(__file__).with_name("revision-report.sql").read_text()
ARGS = dict(page="home", start_day="2026-12-08", end_day="2026-12-10")
KEYS = ("grain", "report_day", "pv", "guest_pv", "login_uv")
BEFORE = [("DAY", "2026-12-08", 3, 1, 2),
          ("DAY", "2026-12-09", 2, 0, 2),
          ("PERIOD", None, 5, 1, 3)]
AFTER = [("DAY", "2026-12-08", 1, 1, 0),
         ("DAY", "2026-12-09", 2, 0, 1),
         ("PERIOD", None, 3, 1, 1)]


def report(db, statement=REPORT, **overrides):
    return [tuple(r[k] for k in KEYS) for r in rows(db, statement, **(ARGS | overrides))]


def aggregate(db):
    result = rows(db, """SELECT day, countMerge(pvs) AS pv, uniqExactMerge(members) AS uv
                         FROM visit_additive_daily
                         GROUP BY day ORDER BY day""")
    return [(r["day"], r["pv"], r["uv"]) for r in result]


def create_history(db):
    db.query("""CREATE TABLE visit_revision (
                event_id UInt64, revision UInt64, visited_at DateTime64(3,'UTC'),
                page String, member_id Nullable(UInt64), valid UInt8
                ) ENGINE=MergeTree ORDER BY (event_id, revision)""")


def exercise(db):
    create_history(db)
    db.query("""CREATE TABLE visit_additive_daily (
                day Date, pvs AggregateFunction(count),
                members AggregateFunction(uniqExact, Nullable(UInt64))
                ) ENGINE=AggregatingMergeTree ORDER BY day""")
    db.query("""CREATE MATERIALIZED VIEW visit_additive_mv TO visit_additive_daily AS
                SELECT toDate(visited_at,'Asia/Shanghai') AS day, countState() AS pvs,
                       uniqExactState(nullIf(member_id, 0)) AS members
                FROM visit_revision WHERE valid=1 AND page='home' GROUP BY day""")
    db.query("""INSERT INTO visit_revision VALUES
                (101,1,'2026-12-08 15:59:59.999','home',7,1),
                (102,1,'2026-12-08 04:00:00.000','home',NULL,1),
                (103,1,'2026-12-09 04:00:00.000','home',7,1),
                (104,1,'2026-12-08 04:01:00.000','home',8,1),
                (105,1,'2026-12-09 04:01:00.000','home',9,1)""")
    assert report(db) == BEFORE
    assert aggregate(db) == [("2026-12-08", 3, 2), ("2026-12-09", 2, 2)]
    print("initial home: day PV/UV 3/2, 2/2; period 5 PV, 3 logged visitors")

    # Corrections with authority from the collector, not a later customer login.
    db.query("""INSERT INTO visit_revision VALUES
                (101,2,'2026-12-08 16:00:00.000','home',7,1),
                (104,2,'2026-12-08 04:01:00.000','home',8,0),
                (105,2,'2026-12-09 04:01:00.000','orders',9,1)""")
    assert report(db) == AFTER
    assert report(db, page="orders") == [("DAY", "2026-12-09", 1, 0, 1),
                                         ("PERIOD", None, 1, 0, 1)]
    assert report(db, end_day="2026-12-09") == [AFTER[0], ("PERIOD", None, 1, 1, 0)]
    # Moving the time filter into the raw rows lets the superseded old timestamp win.
    early_day = REPORT.replace("FROM visit_revision\n", """FROM visit_revision
        WHERE visited_at >= start_at AND visited_at < end_at
""")
    assert report(db, early_day, end_day="2026-12-09") == [
        ("DAY", "2026-12-08", 2, 1, 1), ("PERIOD", None, 2, 1, 1)]
    # Moving the validity/page filter early similarly revives voids or moved pages.
    early_scope = REPORT.replace("FROM visit_revision\n", """FROM visit_revision
        WHERE valid=1 AND page={page:String}
""")
    assert report(db, early_scope) == [("DAY", "2026-12-08", 2, 1, 1),
                                       ("DAY", "2026-12-09", 3, 0, 2),
                                       ("PERIOD", None, 5, 1, 3)]
    assert aggregate(db) == [("2026-12-08", 3, 2), ("2026-12-09", 3, 2)]
    print("after three corrections: day PV/UV 1/0, 2/1; period 3 PV, 1 logged visitor")
    print("wrong early filters revived previous time, page, or voided event; incremental state did not retract")

    # Both a replay of the winning revision and a late copy of the original arrive.
    db.query("""INSERT INTO visit_revision VALUES
                (101,2,'2026-12-08 16:00:00.000','home',7,1),
                (101,1,'2026-12-08 15:59:59.999','home',7,1)""")
    assert report(db) == AFTER
    assert aggregate(db) == [("2026-12-08", 4, 2), ("2026-12-09", 4, 2)]
    db.query("OPTIMIZE TABLE visit_additive_daily FINAL")
    assert aggregate(db) == [("2026-12-08", 4, 2), ("2026-12-09", 4, 2)]
    assert report(db) == AFTER
    print("after winning/older replay and merge: additive day PV/UV 4/2, 4/2; canonical result unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
