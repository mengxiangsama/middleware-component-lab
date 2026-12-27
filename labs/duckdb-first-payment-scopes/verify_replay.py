"""Exercise dated exports, voids and retries in an isolated DuckDB file."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from tempfile import TemporaryDirectory

import duckdb

from replay import METRICS, batch_before, load_batch, report


DAY = date(2026, 11, 30)
END = date(2026, 12, 4)
MICROSECOND = timedelta(microseconds=1)
BEIJING = timezone(timedelta(hours=8))
T1, T2, T3 = [datetime(2026, 12, d, 9, tzinfo=BEIJING) for d in (4, 5, 6)]
MIDNIGHT = datetime(2026, 12, 1, tzinfo=BEIJING)
ORIGINAL = [
    ("A-draw", "A", "draw", MIDNIGHT),
    ("A-mall", "A", "mall", MIDNIGHT + timedelta(days=1)),
    ("B-1", "B", "mall", MIDNIGHT + timedelta(hours=1)),
    ("B-2", "B", "mall", MIDNIGHT + timedelta(hours=2)),
    ("C-only", "C", "mall", MIDNIGHT + timedelta(days=2)),
]
LATE = [("A-early", "A", "mall", MIDNIGHT - MICROSECOND)]
VOIDS = [("V1", "A-early"), ("V2", "B-1"), ("V3", "C-only")]

# Paying members, first overall, first draw, first mall, signup-day payers.
ZERO = (0, 0, 0, 0, 0)
EXPECTED = {
    1: [ZERO, (2, 2, 1, 1, 1), (1, 0, 0, 1, 0), (1, 1, 0, 1, 0)],
    2: [(1, 1, 0, 1, 0), (2, 1, 1, 1, 1), (1, 0, 0, 0, 0), (1, 1, 0, 1, 0)],
    3: [ZERO, (2, 2, 1, 1, 1), (1, 0, 0, 1, 0), ZERO],
}


@contextmanager
def rejects(error, message=""):
    try:
        yield
    except error as exc:
        assert message in str(exc), exc
    else:
        raise AssertionError(f"expected {error.__name__}: {message}")


def verify_days(db, number):
    result = report(db, number, DAY, END)
    assert result == [(DAY + timedelta(days=i), *values)
                      for i, values in enumerate(EXPECTED[number])], result
    return result


def ingest(db):
    db.execute("SET TimeZone='UTC'")
    db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
    # C has no member dimension row. C's valid payment must still count.
    db.execute("INSERT INTO members VALUES ('A', '2026-11-01'), ('B', '2026-12-01')")
    assert load_batch(db, 1, T1, ORIGINAL, []) == "SEALED"
    verify_days(db, 1)
    with rejects(ValueError, "no batch"):
        batch_before(db, T1)
    with rejects(ValueError, "gap"):
        load_batch(db, 3, T3, [], [])
    assert load_batch(db, 2, T2, LATE, []) == "SEALED"
    assert batch_before(db, T2) == 1 and batch_before(db, T2 + MICROSECOND) == 2
    v2 = verify_days(db, 2)
    assert report(db, 2, MIDNIGHT.date(), END) == v2[1:]
    print("PASS backfill: 11/30 23:59:59.999999 moves A before the December display window")

    # The valid first correction and new payment must also roll back on a bad final row.
    with rejects(duckdb.ConstraintException):
        load_batch(db, 3, T3, [("new", "D", "mall", MIDNIGHT)],
                   [VOIDS[0], ("bad", "unknown-payment")])
    assert db.execute("SELECT count(*) FROM payment_fact").fetchone() == (6,)
    assert db.execute("SELECT count(*) FROM fact_void").fetchone() == (0,)
    with rejects(ValueError, "unknown batch"):
        report(db, 3, DAY, END)
    verify_days(db, 2)
    print("PASS failed batch: 6 payments, 0 voids, batch 3 unavailable, batch 2 unchanged")

    with db.cursor() as reader:
        reader.begin()
        verify_days(reader, 2)
        assert load_batch(db, 3, T3, [], VOIDS) == "SEALED"
        assert batch_before(reader, T3 + MICROSECOND) == 2
        with rejects(ValueError, "unknown batch"):
            report(reader, 3, DAY, END)
        reader.commit()
        assert batch_before(reader, T3) == 2
        assert batch_before(reader, T3 + MICROSECOND) == 3
        verify_days(reader, 3)
    print("PASS snapshot: existing reader sees 2, new read at cutoff sees 2, one microsecond later sees 3")

    assert load_batch(db, 1, T1, reversed(ORIGINAL), []) == "REPLAY"
    assert load_batch(db, 2, T2.astimezone(timezone.utc), LATE, []) == "REPLAY"
    assert load_batch(db, 3, T3, [], reversed(VOIDS)) == "REPLAY"
    with rejects(ValueError, "offset"):
        batch_before(db, T3.replace(tzinfo=None))
    with rejects(ValueError, "conflict"):
        load_batch(db, 2, T2 + MICROSECOND, LATE, [])
    with rejects(ValueError, "conflict"):
        load_batch(db, 3, T3, [], VOIDS[:2])
    with rejects(ValueError, "conflict"):
        load_batch(db, 2, T2, [("A-early", "B", "mall", MIDNIGHT - MICROSECOND)], [])
    with rejects(ValueError, "backdated"):
        load_batch(db, 4, T2, [], [])
    with rejects(duckdb.ConstraintException):
        load_batch(db, 4, T3 + MICROSECOND, [], [("V4", "A-early")])
    assert db.execute("SELECT count(*) FROM sealed_batch").fetchone() == (3,)
    assert db.execute("SELECT count(*) FROM fact_void").fetchone() == (3,)
    print("PASS replay: reordered batches unchanged, payload conflicts and duplicate void rejected")


def reopen(db):
    db.execute("SET TimeZone='Asia/Shanghai'")
    for number in (1, 2, 3):
        rows = verify_days(db, number)
        print(f"PASS batch {number}: first overall={[r[2] for r in rows]}, first mall={[r[4] for r in rows]}")

    # Counterexample: limit payments to batch 2 but leak all future voids into it.
    wrong = db.execute(f"""
        WITH pay_event AS (
            SELECT p.*, 'PAID' AS status FROM payment_fact p
            ANTI JOIN fact_void v USING (event_id) WHERE p.batch_no <= 2
        )
        SELECT * FROM ({METRICS}) AS daily
    """, [DAY, END]).fetchall()
    assert not any(row[0] == DAY for row in wrong), wrong
    assert report(db, 2, DAY, END)[0][2] == 1
    assert db.execute("SELECT event_id FROM valid_payments_at(3) WHERE member_id='B'").fetchall() == [("B-2",)]
    print("PASS negative control: unbounded voids erase 11/30 in batch 2, bounded replay retains 1")


def verify_signup_history(path):
    """Fix a late registration without restating earlier sealed reports."""
    first = MIDNIGHT.date()
    second = first + timedelta(days=1)
    stop = second + timedelta(days=1)
    payments = [
        ("a", "A", "draw", MIDNIGHT),
        ("b", "B", "mall", MIDNIGHT),
        ("b-again", "B", "mall", MIDNIGHT + MICROSECOND),
        ("c", "C", "mall", MIDNIGHT + timedelta(days=1)),
    ]
    changes = [("A", first), ("B", first)]
    earlier = [("A", date(2026, 11, 29))]

    def check(conn, version, signup_count):
        assert report(conn, version, first, stop) == [
            (first, 2, 2, 1, 1, signup_count),
            (second, 1, 1, 0, 1, 1),
        ]

    with duckdb.connect(path) as db:
        db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
        db.execute("INSERT INTO members VALUES ('A','2026-11-28'), ('C','2026-12-02')")
        assert load_batch(db, 1, T1, payments, []) == "SEALED"
        check(db, 1, 0)
        # One member twice in the same batch: even the preceding payment and void must roll back.
        with rejects(duckdb.ConstraintException):
            load_batch(db, 2, T2, [("d", "D", "draw", MIDNIGHT)], [("vc", "c")],
                       signups=changes + earlier)
        assert db.execute("""
            SELECT (SELECT count(*) FROM sealed_batch), (SELECT count(*) FROM payment_fact),
                   (SELECT count(*) FROM fact_void), (SELECT count(*) FROM signup_change)
        """).fetchone() == (1, 4, 0, 0)
        with rejects(ValueError, "unknown batch"):
            report(db, 2, first, stop)
        check(db, 1, 0)
        print("PASS duplicate signup: rollback leaves batches=1 payments=4 voids=0 changes=0")

        with db.cursor() as reader:
            reader.begin()
            check(reader, 1, 0)
            assert load_batch(db, 2, T2, [], [], signups=changes) == "SEALED"
            with rejects(ValueError, "unknown batch"):
                report(reader, 2, first, stop)
            reader.commit()
            check(reader, 2, 2)
        with rejects(ValueError, "invalid signup"):
            load_batch(db, 3, T3, [], [], signups=[("A", T3.date() + timedelta(days=1))])
        assert load_batch(db, 3, T3, [], [], signups=earlier) == "SEALED"
        assert batch_before(db, T3) == 2 and batch_before(db, T3 + MICROSECOND) == 3
        check(db, 3, 1)

    # Reopen after a lost acknowledgement and compare the whole original payload.
    with duckdb.connect(path) as db:
        assert load_batch(db, 2, T2, [], [], signups=reversed(changes)) == "REPLAY"
        for conflict in ([], changes[:1], earlier + changes[1:]):
            with rejects(ValueError, "conflict"):
                load_batch(db, 2, T2, [], [], signups=conflict)
        assert db.execute("SELECT count(*) FROM signup_change").fetchone() == (3,)
        print("PASS signup retry: snapshot isolated, reordered replay, missing or changed rows rejected")

        # Commit a new payer, a confirmed invalid payment and a signup together.
        assert load_batch(db, 4, T3 + MICROSECOND, [("d", "D", "draw", MIDNIGHT)],
                          [("vc", "c")], signups=[("D", first)]) == "SEALED"
        assert report(db, 4, first, stop) == [
            (first, 3, 3, 2, 1, 2), (second, *ZERO),
        ]
        print("PASS mixed batch: new payer and signup committed, void left Dec 2 at zero")

    with duckdb.connect(path, read_only=True) as db:
        for version, expected in enumerate((0, 2, 1), start=1):
            check(db, version, expected)
        assert db.execute("SELECT * FROM members_at(3) ORDER BY member_id").fetchall() == [
            *earlier, ("B", first), ("C", second),
        ]
        print("PASS Dec 1 signup-day payers by batch=[0, 2, 1], first overall=[2, 2, 2] after reopen")

        # A report frozen at batch 1 accidentally joined to the latest registration snapshot.
        wrong = db.execute(f"""
            WITH pay_event AS (SELECT * FROM valid_payments_at(1)),
                 members AS (SELECT * FROM members_at(3))
            SELECT * FROM ({METRICS}) AS daily
        """, [first, stop]).fetchall()
        assert wrong[0] == (first, 2, 2, 1, 1, 1)
        print("PASS negative control: batch 1 payments + batch 3 signups gives 1 instead of 0")


def verify_fallback(path):
    ny = ZoneInfo("America/New_York")
    early = datetime(2026, 11, 1, 1, 45, tzinfo=ny, fold=0)
    late = datetime(2026, 11, 1, 1, 15, tzinfo=ny, fold=1)
    utc = timezone.utc
    assert late.astimezone(utc) - early.astimezone(utc) == timedelta(minutes=30)
    start, end = date(2026, 11, 1), date(2026, 11, 2)
    with duckdb.connect(path) as db:
        db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
        for future in (late, early.replace(fold=1)):
            with rejects(ValueError, "payment later than its batch"):
                load_batch(db, 1, early, [("future", "B", "mall", future)], [])
            for table in ("payment_fact", "sealed_batch"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        rows = [("early", "A", "draw", early), ("equal", "B", "mall", late)]
        assert load_batch(db, 1, late, rows, []) == "SEALED"
        same = [(e, m, p, ts.astimezone(utc)) for e, m, p, ts in rows]
        assert load_batch(db, 1, late.astimezone(utc), same, []) == "REPLAY"
    with duckdb.connect(path, read_only=True) as db:
        assert report(db, 1, start, end) == [(start, 2, 2, 1, 1, 0)]
        assert batch_before(db, late.astimezone(utc) + MICROSECOND) == 1
        with rejects(ValueError, "no batch"):
            batch_before(db, late)
    print("PASS fold: future=2 rejected, empty=0, UTC replay, Beijing first=2")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without Python optimization to enable assertions")
    with TemporaryDirectory(prefix="duckdb-first-replay-") as tmp:
        path = str(Path(tmp) / "history.duckdb")
        print("DuckDB", duckdb.__version__)
        with duckdb.connect(path) as connection:
            ingest(connection)
        with duckdb.connect(path, read_only=True) as connection:
            reopen(connection)
        verify_signup_history(str(Path(tmp) / "signup.duckdb"))
        verify_fallback(str(Path(tmp) / "fallback.duckdb"))
