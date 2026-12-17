"""Use two live InnoDB sessions to publish and replay paired paid cohorts."""
import signal
import sys
from contextlib import closing
from datetime import date, timedelta
from functools import partial
from importlib.metadata import version
from pathlib import Path

import pymysql

from verify import interrupt, main
from verify_return import setup
from paired import FIRST, RETURNS, Pending, combine, read_day


DAY = date(2026, 12, 2)
LATE = "INSERT INTO visits VALUES (41,4,'2026-10-30','2026-10-30 12:00:00')"
RESET = "DELETE FROM visits WHERE event_id=41"


def seed(cur):
    setup(cur.execute)
    cur.execute("CREATE TABLE signup(member_id INT PRIMARY KEY, signup_day DATE NOT NULL) ENGINE=InnoDB")
    cur.execute("""INSERT INTO signup VALUES
        (1,'2026-11-01'), (2,'2026-11-01'), (3,'2026-11-02'),
        (4,'2026-10-29'), (5,'2026-11-01')""")
    cur.executemany("INSERT INTO close_day VALUES (%s,1,1)",
                    [(DAY - timedelta(days=i),) for i in range(35)])
    cur.execute("""INSERT INTO visits VALUES
        (20,2,'2026-11-01','2026-11-01 12:00:00'),
        (11,1,'2026-12-02','2026-12-02 09:00:00'),
        (12,1,'2026-12-02','2026-12-02 12:00:00'),
        (21,2,'2026-12-02','2026-12-02 09:00:00'),
        (31,3,'2026-12-02','2026-12-02 09:00:00'),
        (42,4,'2026-12-02','2026-12-02 09:00:00'),
        (51,5,'2026-12-02','2026-12-02 09:00:00')""")
    cur.execute("""INSERT INTO captures VALUES
        (1,1,500,'2026-12-02','2026-12-02 09:00:00.001'),
        (2,1,500,'2026-12-02','2026-12-02 11:00:00'),
        (3,2,500,'2026-12-02','2026-12-02 10:00:00'),
        (4,3,500,'2026-12-02','2026-12-02 10:00:00'),
        (5,4,500,'2026-12-02','2026-12-02 10:00:00'),
        (6,5,500,'2026-12-02','2026-12-02 09:00:00')""")


def split_reads(reader, writer):
    def query(sql):
        reader.execute(sql, {"day": DAY})
        return reader.fetchall()

    def ids(rows, label):
        return [row[0] for row in rows if row[-1] == label]

    first = query(FIRST)
    writer.execute(LATE)
    returning = query(RETURNS)
    assert ids(first, "DELAYED_FIRST_VISIT_PAID") == [1, 4]
    assert ids(returning, "RETURNED_PAID") == [2, 4]
    expect(ValueError, "incompatible", lambda: combine(DAY, first, returning))
    writer.execute(RESET)
    print("PASS autocommit first then return: [1,4]+[2,4] double counts 4")

    returning = query(RETURNS)
    writer.execute(LATE)
    first = query(FIRST)
    assert ids(first, "DELAYED_FIRST_VISIT_PAID") == [1]
    assert ids(returning, "RETURNED_PAID") == [2]
    expect(ValueError, "incompatible", lambda: combine(DAY, first, returning))
    writer.execute(RESET)
    print("PASS autocommit return then first: [1]+[2] misses 4")

    first = query(FIRST)
    writer.execute("UPDATE visits SET member_id=6 WHERE event_id=42")
    returning = query(RETURNS)
    assert len(first) == len(returning) == 5
    expect(ValueError, "identities", lambda: combine(DAY, first, returning))
    writer.execute("UPDATE visits SET member_id=4 WHERE event_id=42")
    print("PASS rejected mixed results including 5 vs 5 visitors with different IDs")


def expect(error, reason, action):
    try:
        action()
    except error as exc:
        assert reason.lower() in str(exc).lower(), str(exc)
    else:
        raise AssertionError(f"expected {error.__name__} {reason}")


def paired_checks(cfg, path, edit, snapshot_only):
    def source():
        # Override the source session default to check that read_day sets its own isolation.
        return pymysql.connect(**cfg, database="dormant_return",
                               init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")

    def interleaved(statement):
        # Inject the write on a real second session right after the first result is buffered.
        class CorrectingCursor(pymysql.cursors.Cursor):
            def execute(self, query, args=None):
                result = super().execute(query, args)
                if query == FIRST:
                    assert edit.execute(statement) == 1
                return result

        conn = source()
        conn.cursorclass = CorrectingCursor
        return conn

    if snapshot_only:
        old = read_day(lambda: interleaved(LATE), DAY)
        new = read_day(source, DAY)
        assert (old.first_paid, old.returned_paid) == ((1, 4), (2,))
        assert (new.first_paid, new.returned_paid) == ((1,), (2, 4))
        assert read_day(lambda: interleaved(RESET), DAY) == new
        assert read_day(source, DAY) == old
        assert "duckdb" not in sys.modules and not Path(path).exists()
        print("PASS MySQL only: 2+1 then 1+2; reverse edit isolated; no archive")
        return

    import duckdb
    from archive import initialize, publish, read_release

    assert duckdb.__version__ == "1.4.4"

    def offline():
        raise AssertionError("a replay must not query the source")

    with duckdb.connect(path) as db:
        initialize(db)
        # A real constraint error during insertion of the second detail must undo the header too.
        db.execute("CREATE UNIQUE INDEX fail_second_row ON paid_member(release_id)")
        expect(duckdb.ConstraintException, "Duplicate key", lambda: publish(db, "r1", DAY, source))
        assert read_release(db, "r1") is None
        assert db.execute("SELECT count(*) FROM paid_member").fetchone() == (0,)
        db.execute("DROP INDEX fail_second_row")
        print("PASS DuckDB failed second detail: 0 headers, 0 members")

        old = publish(db, "r1", DAY, lambda: interleaved(LATE))
        assert (old.first_paid, old.returned_paid) == ((1, 4), (2,))
        assert len(old.decisions) == 5
        assert old.decisions[2].first_state == "TOO_SOON"
        assert old.decisions[4].first_state == "DELAYED_FIRST_VISIT_NO_LATER_PAYMENT"
        assert old.decisions[3].previous_day is None
        print("PASS r1 during correction: first=[1,4] return=[2] paid=3 visitors=5")

    # Reopen after a committed run. The source has changed and is not needed for retry.
    with duckdb.connect(path) as db:
        assert publish(db, "r1", DAY, offline) == old
        expect(ValueError, "different day", lambda: publish(db, "r1", DAY + timedelta(days=1), offline))
        new = publish(db, "r2", DAY, source)
        assert (new.first_paid, new.returned_paid) == ((1,), (2, 4))
        assert new.decisions[3].previous_day == date(2026, 10, 30)
        assert [d.member_id for d, before in zip(new.decisions, old.decisions) if d != before] == [4]
        assert read_day(lambda: interleaved(RESET), DAY) == new
        assert read_day(source, DAY) == old
        assert publish(db, "r2", DAY, offline) == new
        print("PASS r2 after correction: first=[1] return=[2,4] paid=3; reverse edit isolated")

        tomorrow = DAY + timedelta(days=1)
        expect(Pending, "coverage", lambda: publish(db, "empty", tomorrow, source))
        edit.execute("INSERT INTO close_day VALUES (%s,1,0)", (tomorrow,))
        expect(Pending, "coverage", lambda: publish(db, "empty", tomorrow, source))
        assert read_release(db, "empty") is None
        edit.execute("UPDATE close_day SET payments_closed=1 WHERE biz_day=%s", (tomorrow,))
        empty = publish(db, "empty", tomorrow, source)
        assert empty.day == tomorrow and empty.decisions == ()
        print("PASS no visitors: missing day or open payments pending; closed day=0")

        def blocked(reason):
            expect(Pending, reason, lambda: publish(db, "retry", DAY, source))
            assert read_release(db, "retry") is None

        edit.execute("DELETE FROM close_day WHERE biz_day='2026-10-30'")
        blocked("PENDING_SIGNUP_HISTORY")
        edit.execute("INSERT INTO close_day VALUES ('2026-10-30',1,1)")
        edit.execute("DELETE FROM signup WHERE member_id=4")
        blocked("SIGNUP_UNKNOWN")
        edit.execute("INSERT INTO signup VALUES (4,'2026-10-29')")
        edit.execute("UPDATE close_day SET visits_closed=0 WHERE biz_day='2026-11-19'")
        blocked("coverage")
        edit.execute("UPDATE close_day SET visits_closed=1 WHERE biz_day='2026-11-19'")
        edit.execute("UPDATE close_day SET payments_closed=0 WHERE biz_day=%s", (DAY,))
        blocked("coverage")
        edit.execute("UPDATE close_day SET payments_closed=1 WHERE biz_day=%s", (DAY,))
        assert publish(db, "retry", DAY, source) == old
        print("PASS signup history gap, missing signup, open visits or payments: no release; retry OK")

    with duckdb.connect(path, read_only=True) as db:
        assert read_release(db, "r1") == old and read_release(db, "r2") == new
        assert read_release(db, "empty") == empty
        totals = db.execute("""
            SELECT release_id, visitors, first_paid, returned_paid
            FROM paid_release ORDER BY release_id
        """).fetchall()
        assert totals == [("empty", 0, 0, 0), ("r1", 5, 2, 1), ("r2", 5, 1, 2), ("retry", 5, 2, 1)]
        changed = db.execute("""
            SELECT a.member_id, a.first_state, b.return_state
            FROM paid_member a JOIN paid_member b USING (member_id)
            WHERE a.release_id='r1' AND b.release_id='r2'
              AND (a.first_state <> b.first_state OR a.return_state <> b.return_state)
        """).fetchall()
        assert changed == [(4, "DELAYED_FIRST_VISIT_PAID", "RETURNED_PAID")]
        print("PASS reopen: r1=2+1 r2=1+2; only 4 changed; replay offline, different day rejected")


def exercise(cfg, data, *, snapshot_only):
    assert version("PyMySQL") == "1.1.2"
    with closing(pymysql.connect(**cfg)) as writer, writer.cursor() as edit:
        edit.execute("SELECT VERSION(), @@autocommit")
        assert edit.fetchone() == ("8.0.46", 1)
        edit.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert edit.fetchone()[1]
        seed(edit)
        with closing(pymysql.connect(**cfg, database="dormant_return")) as reader, reader.cursor() as cur:
            assert reader.thread_id() != writer.thread_id() and reader.get_autocommit()
            split_reads(cur, edit)
        paired_checks(cfg, str(data.parent / "releases.duckdb"), edit, snapshot_only)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    if len(sys.argv) < 4 or sys.argv[4:] not in ([], ["--snapshot"]):
        raise SystemExit("expected mysqld, base, lib and optional --snapshot")
    main(*(Path(s).resolve() for s in sys.argv[1:4]),
         exercise=partial(exercise, snapshot_only=bool(sys.argv[4:])))
