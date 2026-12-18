"""Replay approved account merges and corrections without moving the source payments."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from replay import METRICS, load_batch, report
from verify_replay import MICROSECOND, MIDNIGHT, T1, rejects


NOV = date(2026, 11, 30)
DEC = date(2026, 12, 1)
END = date(2026, 12, 2)
PAYMENTS = [
    ("old", "A", "draw", MIDNIGHT - MICROSECOND),
    ("again", "A", "draw", MIDNIGHT),
    ("shop", "B", "mall", MIDNIGHT + timedelta(hours=1)),
    ("repeat", "B", "mall", MIDNIGHT + timedelta(hours=2)),
]
MERGE = [("A", "B"), ("C", "B")]
SPLIT = [("A", "A"), ("C", "C")]
NEW = [("new", "D", "mall", MIDNIGHT)]
VOID = [("wrong-time", "old")]
CORRECT = [("A", DEC)]

# Paying, first overall, first draw, first mall, paid on signup day.
SEPARATE = (2, 1, 0, 1, 1)
MERGED = (1, 0, 0, 1, 0)
ZERO = (0, 0, 0, 0, 0)
EXPECTED = {
    1: SEPARATE,
    2: MERGED,
    3: SEPARATE,
    4: (1, 1, 1, 1, 0),  # D lacks a signup. Do not assume the others' earliest day.
    5: (1, 1, 1, 1, 1),
    6: (1, 1, 1, 1, 0),  # C never paid but has an earlier corrected signup.
}


def seal(db, number, links, payments=(), voids=(), signups=()):
    when = T1 + timedelta(days=number - 1)
    return load_batch(db, number, when, payments, voids, signups=signups, identities=links)


def check(db, version):
    rows = report(db, version, NOV, END)
    november = (1, 1, 1, 0, 1) if version < 4 else ZERO
    assert rows == [(NOV, *november), (DEC, *EXPECTED[version])], rows
    assert report(db, version, DEC, END) == rows[1:]


def counts(db):
    return db.execute("""
        SELECT (SELECT count(*) FROM sealed_batch), (SELECT count(*) FROM payment_fact),
               (SELECT count(*) FROM fact_void), (SELECT count(*) FROM signup_change),
               (SELECT count(*) FROM identity_change)
    """).fetchone()


def build(path):
    with duckdb.connect(str(path)) as db, duckdb.connect(str(path)) as reader:
        db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
        db.execute("INSERT INTO members VALUES ('A','2026-11-30'),"
                   "('B','2026-12-01'),('C','2026-12-01')")
        assert seal(db, 1, [], PAYMENTS) == "SEALED"
        reader.begin()
        check(reader, 1)
        assert seal(db, 2, MERGE) == "SEALED"
        with rejects(ValueError, "unknown batch"):
            report(reader, 2, DEC, END)
        check(reader, 1)
        reader.commit()
        check(reader, 2)

        # The old account-grain report misses the merge even with the right payments.
        wrong = reader.execute(f"""
            WITH pay_event AS (SELECT * FROM valid_payments_at(2)),
                 members AS (SELECT * FROM members_at(2))
            SELECT * FROM ({METRICS}) AS daily
        """, [DEC, END]).fetchone()
        assert wrong == (DEC, *SEPARATE)
        print("PASS original accounts at batch 2: Dec 1 first overall=1, corrected=0")

        # New B -> D alone would leave A -> B -> D. D exists in this batch.
        # The payment, void and signup preceding the bad link must all roll back.
        for bad in ([("B", "D")], [("B", "A")], [("missing", "A")], [("A", "missing")]):
            with rejects(ValueError, "unknown account or indirect identity"):
                seal(db, 3, bad, NEW, VOID, CORRECT)
            assert counts(reader) == (2, 4, 0, 0, 2)
            check(reader, 2)
        with rejects(duckdb.ConstraintException):
            seal(db, 3, [("A", "A"), ("A", "B")], NEW, VOID, CORRECT)
        for bad in (["AB"], [{"A": 1, "B": 2}], [("A", " ")], [("A", 1)]):
            with rejects(ValueError, "invalid identity"):
                seal(db, 3, bad)
        for bad_id in (" ", 1):
            with rejects(ValueError, "invalid payment member"):
                seal(db, 3, [], [("bad", bad_id, "mall", MIDNIGHT)])
        print("PASS malformed assignments and invalid payment member keys rejected")
        assert counts(reader) == (2, 4, 0, 0, 2)
        print("PASS chain/cycle/unknown/duplicate rejected: batches=2 payments=4 voids=0 "
              "signups=0 links=2")

        assert seal(db, 3, [list(row) for row in SPLIT]) == "SEALED"
        check(reader, 3)
        assert seal(db, 3, SPLIT) == "REPLAY"
        assert seal(db, 2, reversed(MERGE)) == "REPLAY"
        for changed in ([], MERGE[:1], SPLIT):
            with rejects(ValueError, "batch payload conflict"):
                seal(db, 2, changed)
        check(reader, 2)
        print("PASS snapshot, split and reordered merge replay; omitted/changed links rejected")

        # All three point directly to the new account. Do not rewrite events or voids.
        links = [("A", "D"), ("B", "D"), ("C", "D")]
        assert seal(db, 4, links, NEW, VOID, CORRECT) == "SEALED"
        check(reader, 4)
        assert seal(db, 5, [], signups=[("D", DEC)]) == "SEALED"
        check(reader, 5)
        assert seal(db, 6, [], signups=[("C", NOV)]) == "SEALED"
        check(reader, 6)
        assert counts(reader) == (6, 5, 1, 3, 7)


def reopen(path):
    with duckdb.connect(str(path), read_only=True) as db:
        for version in EXPECTED:
            check(db, version)
        assert db.execute("""
            SELECT member_id, count(*) FROM payment_fact GROUP BY member_id ORDER BY member_id
        """).fetchall() == [("A", 2), ("B", 2), ("D", 1)]
        owners = [db.execute("""
            SELECT member_id, person_id FROM identities_at(?) ORDER BY member_id
        """, [v]).fetchall() for v in range(1, 4)]
        assert owners[0] == owners[2] == [("A", "A"), ("B", "B"), ("C", "C")]
        assert owners[1] == [("A", "B"), ("B", "B"), ("C", "B")]
        print("PASS reopen: Dec 1 payers=[2, 1, 2] first overall=[1, 0, 1] "
              "first mall=[1, 1, 1] signup-day=[1, 0, 1]")
        print("PASS merged with void: Nov 30 zero, Dec 1 first overall/draw/mall=1/1/1 "
              "signup-day=[0, 1, 0] original accounts retained")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O so that checks execute")
    with TemporaryDirectory(prefix="first-identity-") as folder:
        path = Path(folder) / "history.duckdb"
        build(path)
        reopen(path)
    print(f"PASS DuckDB {duckdb.__version__} identity history")
