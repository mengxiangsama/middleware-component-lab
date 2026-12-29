"""Competing decisions on one exact post-close observation."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase

from ledger import accept, connect, initialize, late_scans, seal
from review import decide, initialize_reviews, pending


def verify(path):
    check = TestCase()
    initialize(path)
    initialize_reviews(path)
    original = ("A:1", "east", "001", 1)
    book = [("east", "001", 2)]
    accept(path, "day", *original)
    sealed = seal(path, "day", book, [original])
    check.assertEqual(sealed, [["east", "001", -1]])
    for units in (2, 3):
        check.assertEqual(accept(path, "day", *original[:3], units), "closed")

    def submit(units, user, action, **options):
        return decide(path, "day", *original[:3], units, request_id="req-" + user,
                      reviewer=user, action=action, evidence="photo-8", **options)

    check.assertEqual(submit(1, "ann", "recount"), "not_found")
    gate = Barrier(2)
    choices = [("ann", "recount"), ("ben", "dismiss")]

    def race(choice):
        gate.wait(timeout=5)
        return submit(2, *choice)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(race, choices))
    check.assertCountEqual(results, ["recorded", "already_decided"])
    winner = choices[results.index("recorded")]
    check.assertEqual(submit(2, *winner), "replay")
    check.assertEqual(submit(3, *winner), "request_conflict")
    check.assertEqual(pending(path, "day"), [(*original[:3], 3, "changed")])
    print("two reviewers: recorded=1 already_decided=1 replay=1 pending_units=3")

    with closing(connect(path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with check.assertRaisesRegex(sqlite3.OperationalError, "locked"):
            submit(3, "cam", "recount", timeout=0)
        writer.rollback()
        writer.execute("""CREATE TRIGGER fail_review AFTER INSERT ON late_reviews
                          BEGIN SELECT RAISE(ABORT, 'review unavailable'); END""")
        with check.assertRaisesRegex(sqlite3.IntegrityError, "review unavailable"):
            submit(3, "cam", "recount")
        writer.execute("DROP TRIGGER fail_review")
    check.assertEqual(len(pending(path, "day")), 1)
    submit(3, "cam", "recount")  # Lost acknowledgement.
    check.assertEqual(submit(3, "cam", "recount"), "replay")
    initialize_reviews(path)
    check.assertEqual(pending(path, "day"), [])
    check.assertEqual(len(late_scans(path, "day")), 2)
    check.assertEqual(seal(path, "day", book, [original]), sealed)
    with closing(connect(path)) as db:
        check.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        check.assertEqual(db.execute(
            "SELECT reviewer,action FROM late_reviews ORDER BY units").fetchall(),
            [winner, ("cam", "recount")])
    print("busy + failed insert recovered: reviews=2 pending=0 archived=2 sealed=east:-1")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        verify(Path(folder) / "review.sqlite")
