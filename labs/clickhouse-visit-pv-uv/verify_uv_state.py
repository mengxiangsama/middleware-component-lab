"""Rebuild affected exact-UV states from authoritative versioned login events."""
from pathlib import Path
import signal
import sys

from verify import rows
from verify_server import main, terminate

REPORT = Path(__file__).with_name("uv-state-report.sql").read_text()
START = "2026-12-08"
END = "2026-12-11"


def facts(batch):
    # Immutable fixture revisions with exactly one normalized payload per (ID, revision).
    assert type(batch) is int and batch in (1, 2)
    return f"""
        SELECT e.event_id, tupleElement(v, 1) AS day, tupleElement(v, 2) AS page,
               tupleElement(v, 3) AS member_id, tupleElement(v, 4) AS valid
        FROM (
            SELECT event_id, argMax(tuple(event_day,event_page,member_id,valid), revision) AS v
            FROM uv_state.events WHERE revision <= {batch} GROUP BY event_id
        ) AS e
    """


def oracle(db, batch, page="home"):
    query = f"""
        SELECT if(isNull(day), 'PERIOD', 'DAY') AS grain, day AS report_day,
               toUInt64({batch}) AS batch, uniqExact(member_id) AS login_uv
        FROM ({facts(batch)})
        WHERE valid=1 AND member_id>0 AND page={{page:String}}
          AND day >= {{start_day:Date}} AND day < {{end_day:Date}}
        GROUP BY GROUPING SETS ((day), ())
        ORDER BY grain, report_day
        SETTINGS group_by_use_nulls=1
    """
    return rows(db, query, page=page, start_day=START, end_day="2026-12-10" if page == "home" else END)


def display(db, page="home", sql=REPORT):
    return rows(db, sql, page=page, start_day=START, end_day="2026-12-10" if page == "home" else END)


def states(db, target, batch, predicate="1"):
    db.query(f"""
        INSERT INTO uv_state.{target}
        SELECT toUInt64({batch}), page, day, uniqExactState(member_id)
        FROM ({facts(batch)})
        WHERE valid=1 AND member_id>0 AND ({predicate})
        GROUP BY page, day
    """)


def exercise(db):
    print("ClickHouse server", str(db.query("SELECT version()")).strip())
    db.query("CREATE DATABASE uv_state ENGINE=Atomic")
    db.query("""CREATE TABLE uv_state.events (
        event_id UInt64, revision UInt64, event_day Date, event_page String,
        member_id UInt64, valid UInt8
    ) ENGINE=MergeTree ORDER BY (event_id, revision)""")
    db.query("""CREATE TABLE uv_state.live (
        batch UInt64, page String, day Date, login_members AggregateFunction(uniqExact, UInt64)
    ) ENGINE=MergeTree ORDER BY (page, day)""")
    db.query("""INSERT INTO uv_state.events VALUES
        (1,1,'2026-12-08','home',1,1),
        (2,1,'2026-12-08','home',2,1),
        (3,1,'2026-12-08','home',2,1),
        (4,1,'2026-12-09','home',1,1),
        (5,1,'2026-12-09','cart',4,1)""")
    states(db, "live", 1)
    old = display(db)
    assert old == oracle(db, 1)
    assert [r["login_uv"] for r in old] == [2, 1, 2]
    assert [r["login_uv"] for r in display(db, "cart")] == [1, 1]
    db.query("""INSERT INTO uv_state.events VALUES
        (1,2,'2026-12-08','home',1,0),
        (3,2,'2026-12-08','home',2,0),
        (5,2,'2026-12-10','detail',4,1),
        (6,2,'2026-12-08','home',3,1)""")

    db.query("CREATE TABLE uv_state.dirty (page String, day Date) ENGINE=Memory")
    db.query(f"""
        INSERT INTO uv_state.dirty
        SELECT DISTINCT page, day FROM (
            SELECT * FROM ({facts(1)})
            UNION ALL
            SELECT * FROM ({facts(2)})
        )
        WHERE valid=1 AND member_id>0 AND event_id IN
            (SELECT event_id FROM uv_state.events WHERE revision > 1 AND revision <= 2)
    """)
    dirty = rows(db, "SELECT page,day FROM uv_state.dirty ORDER BY page,day")
    assert [(r["page"], r["day"]) for r in dirty] == [
        ("cart", "2026-12-09"), ("detail", "2026-12-10"), ("home", "2026-12-08")], dirty
    print("dirty: old cart day removed, new detail day added, home first day rebuilt; home second day carried")

    # Negative control: keep all old aggregates and append the corrected first day.
    db.query("CREATE TABLE uv_state.append_only AS uv_state.live")
    db.query("INSERT INTO uv_state.append_only SELECT 2, page, day, login_members FROM uv_state.live")
    states(db, "append_only", 2, "page='home' AND day='2026-12-08'")
    wrong = display(db, sql=REPORT.replace("uv_state.live", "uv_state.append_only"))
    assert [r["login_uv"] for r in wrong] == [3, 1, 3]
    assert [r["login_uv"] for r in display(db)] == [2, 1, 2]

    db.query("CREATE TABLE uv_state.candidate AS uv_state.live")
    db.query("""INSERT INTO uv_state.candidate
        SELECT 2,page,day,login_members FROM uv_state.live
        WHERE (page,day) NOT IN (SELECT page,day FROM uv_state.dirty)""")
    states(db, "candidate", 2, "(page,day) IN (SELECT page,day FROM uv_state.dirty)")
    candidate_sql = REPORT.replace("uv_state.live", "uv_state.candidate")
    for page in ("home", "detail"):
        assert display(db, page, sql=candidate_sql) == oracle(db, 2, page)
    assert rows(db, "SELECT count() AS n FROM uv_state.candidate WHERE page='cart'") == [{"n": 0}]
    assert rows(db, "SELECT count() AS n FROM uv_state.candidate") == [{"n": 3}]
    assert display(db) == old  # complete candidate is not visible before publish
    db.query("EXCHANGE TABLES uv_state.live AND uv_state.candidate")
    new = display(db)
    assert new == oracle(db, 2) and [r["login_uv"] for r in new] == [2, 1, 3]
    assert display(db, sql=candidate_sql) == old
    assert display(db, "detail") == oracle(db, 2, "detail")
    assert rows(db, "SELECT count() AS n FROM uv_state.live WHERE page='cart'") == [{"n": 0}]
    print("home daily and period: before [2,1,2], append-only [3,1,3], rebuild [2,1,3];"
          " surviving second event preserves member B, old generation unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
