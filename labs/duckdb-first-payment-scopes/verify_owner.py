"""Correct one payment without changing the original fact or moving the whole account."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from replay import OwnerManifest, VoidManifest, load_batch, report
from verify_replay import DAY, MICROSECOND, MIDNIGHT, T1, rejects


DEC = MIDNIGHT.date()
END = DEC + timedelta(days=1)
PAYMENTS = [
    ("old", "A", "draw", MIDNIGHT - MICROSECOND),
    ("007", "A", "mall", MIDNIGHT),
    ("7", "A", "draw", MIDNIGHT + MICROSECOND),
]
MOVE = ("007", "A", 0, "B")
PAIR = [("007", "A", 4, "B"), ("7", "A", 0, "C")]
# Paying, first overall, first draw, first mall, signup-day payers.
ORIGINAL = (1, 0, 0, 1, 0)
CORRECTED = (2, 1, 0, 1, 1)
EXPECTED = [ORIGINAL, CORRECTED, ORIGINAL, ORIGINAL, ORIGINAL,
            (2, 2, 1, 1, 1), (1, 1, 1, 0, 0), (1, 0, 0, 0, 0)]


def seal(db, number, changes=(), *, payments=(), voids=(), **kwargs):
    return load_batch(db, number, T1 + timedelta(days=number - 1), payments, voids,
                      owner_changes=changes, **kwargs)


def setup(db):
    db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
    assert seal(db, 1, payments=PAYMENTS,
                signups=[("A", DAY), ("B", DEC), ("C", DAY)]) == "SEALED"


def owners(db, version):
    return db.execute("""
        SELECT event_id, member_id, owner_revision FROM payment_owners_at(?)
        WHERE event_id <> 'old' ORDER BY event_id
    """, [version]).fetchall()


def daily(db, version):
    previous, current = report(db, version, DAY, END)
    assert previous == (DAY, 1, 1, 1, 0, 1)
    assert current[0] == DEC
    return current[1:]


def control():
    with duckdb.connect() as db:
        setup(db)
        assert seal(db, 2, identities=[("A", "B")]) == "SEALED"
        assert daily(db, 2) == ORIGINAL
        assert owners(db, 2) == [("007", "A", 0), ("7", "A", 0)]
        print("CONTROL whole-account merge: Dec 1", daily(db, 2))
    # Two distinct, valid keys with the same owner and revision. A bad
    # export that has already rewritten "007" to "7" can pass both checks.
    with duckdb.connect() as db:
        setup(db)
        assert seal(db, 2, [("7", "A", 0, "B")]) == "SEALED"
        assert owners(db, 2) == [("007", "A", 0), ("7", "B", 2)]
        assert daily(db, 2) == (2, 1, 1, 1, 1)
        print("CONTROL upstream sent 7 instead of 007: Dec 1", daily(db, 2))


def correct(db, reader):
    setup(db)
    reader.begin()
    assert daily(reader, 1) == ORIGINAL
    assert owners(reader, 1) == [("007", "A", 0), ("7", "A", 0)]
    assert seal(db, 2, [MOVE]) == "SEALED"
    with rejects(ValueError, "unknown batch"):
        report(reader, 2, DEC, END)
    reader.commit()
    assert owners(reader, 2) == [("007", "B", 2), ("7", "A", 0)]
    assert daily(reader, 2) == CORRECTED
    print("PASS old snapshot excludes batch 2; 007 to B, 7 stays A: Dec 1", daily(reader, 2))

    assert seal(db, 3, identities=[("B", "A")]) == "SEALED"
    assert daily(reader, 3) == ORIGINAL
    assert owners(reader, 3) == owners(reader, 2)
    with rejects(ValueError, "stale"):
        seal(db, 4, [("007", "A", 2, "C")])  # A is the person, B owns this payment.
    assert seal(db, 4, [("007", "B", 2, "A")]) == "SEALED"
    assert seal(db, 5, identities=[("B", "B")]) == "SEALED"
    assert owners(reader, 5) == [("007", "A", 4), ("7", "A", 0)]
    assert daily(reader, 5) == ORIGINAL
    print("PASS person rejected as source; correction during merge survives split: 007 A revision 4")


def reject_stale(db, reader):
    for bad in [(7, "A", 0, "B"), ("7", "A", False, "B"), ("7", "A", 0, "A"),
                ("7", "A", 0, " "), "7A0B"]:
        with rejects(ValueError):
            seal(db, 6, [bad])
    with rejects(duckdb.ConstraintException):
        seal(db, 6, PAIR + [PAIR[0]])
    with rejects(duckdb.ConstraintException):
        seal(db, 6, [("absent", "A", 0, "B")])
    with rejects(ValueError, "stale"):
        seal(db, 6, [("7", "A", 0, "missing")])
    with rejects(ValueError, "stale"):
        seal(db, 6, [MOVE])
    fresh = [("fresh", "A", "mall", MIDNIGHT)]
    with rejects(ValueError, "stale"):
        seal(db, 6, [("fresh", "A", 0, "B")], payments=fresh)
    with rejects(ValueError, "stale"):
        seal(db, 6, [PAIR[1], MOVE], payments=fresh, voids=[("invalid", "old")],
             signups=[("D", DEC)], identities=[("C", "D")])
    counts = reader.execute("""
        SELECT (SELECT count(*) FROM sealed_batch), (SELECT count(*) FROM payment_fact),
               (SELECT count(*) FROM fact_void), (SELECT count(*) FROM signup_change),
               (SELECT count(*) FROM identity_change), (SELECT count(*) FROM payment_owner_change)
    """).fetchone()
    assert counts == (5, 3, 0, 3, 2, 2) and daily(reader, 5) == ORIGINAL
    print("PASS A-B-A stale revision 0 rejected; rollback batches/payments/voids/signups/links/moves", counts)


def void_and_replay(db, reader):
    assert seal(db, 6, PAIR) == "SEALED"
    assert owners(reader, 6) == [("007", "B", 6), ("7", "C", 6)]
    assert daily(reader, 6) == EXPECTED[5]
    voids = [("V", "007")]
    manifest = VoidManifest(7, tuple(voids))
    with rejects(ValueError, "stale"):
        seal(db, 7, [("007", "B", 6, "A")], voids=voids, void_manifest=manifest)
    assert seal(db, 7, voids=voids, void_manifest=manifest) == "SEALED"
    manifest.audit(reader)
    assert owners(reader, 7) == [("7", "C", 6)]
    assert daily(reader, 7) == EXPECTED[6]
    with rejects(ValueError, "stale"):
        seal(db, 8, [("007", "B", 6, "A")])
    assert seal(db, 8, [("7", "C", 6, "A")]) == "SEALED"
    assert daily(reader, 8) == EXPECTED[7]
    assert seal(db, 6, reversed(PAIR)) == "REPLAY"
    for conflict in [PAIR[:1], [MOVE, PAIR[1]], [PAIR[0], ("7", "A", 0, "B")]]:
        with rejects(ValueError, "batch payload conflict"):
            seal(db, 6, conflict)
    print("PASS batch 6 reordered REPLAY; omitted, stale or changed conflicts; void 007 keeps 7; no revival")


def verify_approval():
    approval = OwnerManifest(2, (MOVE,))
    empty = OwnerManifest(2, ())
    wrong = ("7", "A", 0, "B")
    with rejects(ValueError, "duplicate"):
        OwnerManifest(2, (MOVE, MOVE))
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "approved.duckdb")
        with duckdb.connect(path) as db:
            setup(db)
            for rows in [[], [wrong], [MOVE, wrong], [("007", "A", 0, "C")],
                         [("007", "C", 0, "B")], [("007", "A", 1, "B")]]:
                with rejects(ValueError, "owner manifest mismatch"):
                    seal(db, 2, rows, owner_manifest=approval)
            with rejects(ValueError, "invalid payment owner change"):
                seal(db, 2, [("007", "A", False, "B")], owner_manifest=approval)
            with rejects(ValueError, "unknown batch"):
                empty.audit(db)
            assert seal(db, 2, [MOVE], owner_manifest=approval) == "SEALED"
            assert daily(db, 2) == CORRECTED
        with duckdb.connect(path) as db:
            approval.audit(db)
            with rejects(ValueError, "owner manifest mismatch"):
                OwnerManifest(2, (wrong,)).audit(db)
            with rejects(ValueError, "owner manifest mismatch"):
                seal(db, 2, [MOVE], owner_manifest=OwnerManifest(3, (MOVE,)))
            assert seal(db, 2, [MOVE], owner_manifest=approval) == "REPLAY"
            pair = (("007", "B", 2, "A"), ("7", "A", 0, "C"))
            both = OwnerManifest(3, pair)
            assert seal(db, 3, pair[::-1], owner_manifest=both) == "SEALED"
            both.audit(db)
            assert seal(db, 4, owner_manifest=OwnerManifest(4, ())) == "SEALED"
            OwnerManifest(4, ()).audit(db)
            approval.audit(db)
            assert daily(db, 2) == CORRECTED
            print("PASS approved 007, reopen and replay: Dec 1", daily(db, 2))


def verify():
    verify_approval()
    control()
    with TemporaryDirectory(prefix="owner-change-") as tmp:
        path = str(Path(tmp) / "history.duckdb")
        with duckdb.connect(path) as db, duckdb.connect(path) as reader:
            correct(db, reader)
            reject_stale(db, reader)
            void_and_replay(db, reader)
        with duckdb.connect(path, read_only=True) as db:
            assert db.execute("SELECT event_id, member_id FROM payment_fact ORDER BY 1").fetchall() == [
                ("007", "A"), ("7", "A"), ("old", "A")]
            reports = [daily(db, n) for n in range(1, 9)]
            assert reports == EXPECTED
            assert owners(db, 2) == [("007", "B", 2), ("7", "A", 0)]
            assert owners(db, 8) == [("7", "A", 8)]
            print("PASS reopen 8 batches: Dec 1 first overall", [row[1] for row in reports])
    assert not Path(tmp).exists()
    print(f"PASS DuckDB {duckdb.__version__} payment owner history, temporary database removed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    verify()
