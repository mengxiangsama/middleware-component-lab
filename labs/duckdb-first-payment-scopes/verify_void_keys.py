"""A valid foreign key can still cancel a different member's first payment."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from replay import VoidManifest, load_batch, report
from verify_replay import MIDNIGHT, T1, T2, ZERO, rejects


DAY = MIDNIGHT.date()
END = DAY + timedelta(days=3)
BASE = [
    ("007", "A", "draw", MIDNIGHT),
    ("7", "B", "mall", MIDNIGHT),
    ("008", "C", "mall", MIDNIGHT + timedelta(days=2)),
]
NEXT = [("009", "A", "mall", MIDNIGHT + timedelta(days=1))]
CORRECTIONS = [("V7", "007"), ("V8", "008")]
WRONG = [("V7", "7"), ("V8", "008")]
# A separate approved list. Never derive it from the rows being checked.
APPROVED = VoidManifest(2, (("V8", "008"), ("V7", "007")))
EMPTY = VoidManifest(1, ())
FIRST = [(2, 2, 1, 1, 1), ZERO, (1, 1, 0, 1, 0)]
MISTAKEN = [(1, 1, 1, 0, 1), (1, 0, 0, 1, 0), ZERO]
CORRECT = [(1, 1, 0, 1, 0), (1, 1, 0, 1, 0), ZERO]


def setup(db):
    db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
    db.execute("INSERT INTO members VALUES ('A','2026-12-01'), ('B','2026-11-01')")
    assert load_batch(db, 1, T1, BASE, [], void_manifest=EMPTY) == "SEALED"
    EMPTY.audit(db)
    check_first(db)


def days(db, number):
    return [row[1:] for row in report(db, number, DAY, END)]


def check_first(db):
    assert db.execute("""
        SELECT (SELECT count(*) FROM sealed_batch), (SELECT count(*) FROM payment_fact),
               (SELECT count(*) FROM fact_void), (SELECT count(*) FROM signup_change)
    """).fetchone() == (1, 3, 0, 0)
    assert days(db, 1) == FIRST


def surviving(db):
    return db.execute("""
        SELECT event_id, member_id, product FROM valid_payments_at(2) ORDER BY event_id
    """).fetchall()


def wrong_file(path):
    with duckdb.connect(path) as db:
        setup(db)
        # Even strict text validation accepts "7" if the export already lost the zeros.
        assert load_batch(db, 2, T2, NEXT, WRONG) == "SEALED"
        assert load_batch(db, 2, T2, NEXT, WRONG) == "REPLAY"
        with rejects(ValueError, "batch payload conflict"):
            load_batch(db, 2, T2, NEXT, CORRECTIONS, void_manifest=APPROVED)
    with duckdb.connect(path, read_only=True) as db:
        with rejects(ValueError, "void manifest mismatch"):
            APPROVED.audit(db)
        assert surviving(db) == [("007", "A", "draw"), ("009", "A", "mall")]
        assert days(db, 2) == MISTAKEN
        print("PASS wrong file: same total=1, kept 007/A, Dec 1", days(db, 2)[0])


def invalid_inputs(db):
    with rejects(ValueError, "unknown batch"):
        VoidManifest(2, ()).audit(db)
    for malformed in ({"V7": "007"}, {}, "V7", b"", ["V7"], [b"V7"],
                      [{"V": "x", "7": "y"}], [(7, "007")], [("V7", 7)],
                      [("V7", True)], [(" ", "7")], [("V7", "")], [("V7",)]):
        with rejects(ValueError, "invalid void"):
            load_batch(db, 2, T2, NEXT, malformed)
    for key in (7, True, None, " ", b"007"):
        with rejects(ValueError, "invalid payment event"):
            load_batch(db, 2, T2, [(key, "A", "mall", MIDNIGHT)], [])
    for repeated in ([("V7", "7"), ("V7", "007")], [("V7", "7"), ("V8", "7")]):
        with rejects(ValueError, "duplicate"):
            VoidManifest(2, tuple(repeated))
    for feed in (WRONG, CORRECTIONS[:1], CORRECTIONS * 2, [],
                 [("V7", "008"), ("V8", "007")]):
        with rejects(ValueError, "void manifest mismatch"):
            load_batch(db, 2, T2, NEXT, feed, void_manifest=APPROVED)
    with rejects(ValueError, "void manifest mismatch"):
        load_batch(db, 2, T2, [], [], void_manifest=EMPTY)
    check_first(db)
    print("PASS malformed keys, wrong batch, missing, duplicate and swapped pairs rejected")

    # Even two matching files cannot establish that the referenced payment exists.
    unknown = [CORRECTIONS[0], ("V8", "unknown")]
    with rejects(duckdb.ConstraintException):
        load_batch(db, 2, T2, NEXT, unknown, signups=[("C", DAY)],
                   void_manifest=VoidManifest(2, tuple(unknown)))
    check_first(db)
    print("PASS unknown event: rollback to 1 batch, 3 payments, 0 voids")


def rebuild(path):
    with duckdb.connect(path) as db:
        setup(db)
        invalid_inputs(db)
        with db.cursor() as reader:
            reader.begin()
            check_first(reader)
            feed = (list(row) for row in CORRECTIONS)
            assert load_batch(db, 2, T2, NEXT, feed, void_manifest=APPROVED) == "SEALED"
            with rejects(ValueError, "unknown batch"):
                APPROVED.audit(reader)
            reader.commit()
            APPROVED.audit(reader)
            assert days(reader, 2) == CORRECT
        print("PASS snapshot: old reader cannot audit batch 2 until the next transaction")

    with duckdb.connect(path) as db:
        assert load_batch(db, 2, T2, NEXT, reversed(CORRECTIONS), void_manifest=APPROVED) == "REPLAY"
        with rejects(ValueError, "void manifest mismatch"):
            load_batch(db, 2, T2, NEXT, WRONG, void_manifest=APPROVED)
        with rejects(ValueError, "void manifest mismatch"):
            load_batch(db, 2, T2, NEXT, CORRECTIONS, void_manifest=VoidManifest(2, tuple(WRONG)))
        with rejects(ValueError, "invalid void"):
            load_batch(db, 2, T2, NEXT, ["V7", CORRECTIONS[1]])
        with rejects(ValueError, "invalid void"):
            load_batch(db, 2, T2, NEXT, [("V7", 7), CORRECTIONS[1]])
        with rejects(ValueError, "invalid payment event"):
            load_batch(db, 1, T1, [(7, *BASE[1][1:]), BASE[0], BASE[2]], [])
    with duckdb.connect(path, read_only=True) as db:
        EMPTY.audit(db)
        APPROVED.audit(db)
        assert db.execute("SELECT correction_id,event_id FROM fact_void ORDER BY 1").fetchall() == CORRECTIONS
        assert surviving(db) == [("009", "A", "mall"), ("7", "B", "mall")]
        assert days(db, 1) == FIRST and days(db, 2) == CORRECT
        print("PASS rebuilt: reordered REPLAY, kept 7/B, Dec 1", days(db, 2)[0],
              "Dec 2 first overall=1")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without Python optimization to enable assertions")
    with TemporaryDirectory(prefix="first-void-") as directory:
        root = Path(directory)
        wrong_file(root / "old.duckdb")
        rebuild(root / "recovered.duckdb")
        with duckdb.connect(str(root / "old.duckdb"), read_only=True) as old:
            assert days(old, 2) == MISTAKEN
            assert old.execute("SELECT correction_id,event_id FROM fact_void ORDER BY 1").fetchall() == WRONG
    assert not root.exists()
    print("PASS DuckDB", duckdb.__version__, "old report and voids preserved, temporary files removed")
