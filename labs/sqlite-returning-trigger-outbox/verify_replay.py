"""Exercise producer retries using file-backed SQLite. No broker or carrier."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from register import archive_confirmed, ReceiptMismatch, RequestConflict, _record, register
from verify import SCHEMA, connect


def interrupted_writer(path, stage):
    db = connect(path)
    request = ("000033", "000042", 3)
    if stage == "before":
        db.execute("BEGIN IMMEDIATE")
        _record(db, *request)
        os._exit(71)  # No COMMIT, rollback or close.
    if stage == "after":
        register(db, *request)
        os._exit(72)  # No response to the caller.


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="sqlite-outbox-retry-")
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "warehouse.db"
        self.db = self.open_db()
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO sku_pack VALUES ('000043', 4)")
        self.request = ("000033", "000042", 3)

    def open_db(self):
        db = connect(self.path)
        self.addCleanup(db.close)
        return db

    def snapshot(self):
        with closing(connect(self.path)) as reader:
            reader.execute("BEGIN")
            return (reader.execute("SELECT * FROM shipment_line ORDER BY id").fetchall(),
                    reader.execute("SELECT * FROM outbox ORDER BY line_id").fetchall())

    def interrupt_and_change_size(self, stage, expected_exit):
        self.db.close()
        command = [sys.executable, "-B", *(["-O"] if not __debug__ else []), "-c",
                   "import sys; from verify_replay import interrupted_writer; "
                   "interrupted_writer(*sys.argv[1:])", str(self.path), stage]
        with subprocess.Popen(command, cwd=Path(__file__).resolve().parent) as child:
            try:
                self.assertEqual(child.wait(timeout=10), expected_exit)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise
            print(f"writer pid={child.pid} {stage} commit: exit={child.returncode}")
        db = self.open_db()
        db.execute("UPDATE sku_pack SET pieces_per_pack = 6 WHERE sku = '000042'")
        return db

    def test_archive_reopen(self):
        line, pieces = register(self.db, *self.request)
        ack = (self.request[0], line, pieces, "delivery-1")
        with self.assertRaises(ReceiptMismatch):
            archive_confirmed(self.db, self.request[0], line, 11, "wrong")
        self.assertTrue(archive_confirmed(self.db, *ack))
        self.db.close()
        db = self.open_db()
        db.execute("UPDATE sku_pack SET pieces_per_pack=6")
        self.assertFalse(archive_confirmed(db, *ack))
        with self.assertRaises(ReceiptMismatch):
            archive_confirmed(db, *ack[:-1], "different")
        self.assertEqual(register(db, *self.request), (1, 12))
        with self.assertRaises(RequestConflict):
            register(db, self.request[0], self.request[1], 2)
        self.assertEqual(self.snapshot()[1], [])
        with closing(connect(self.path)) as reader:
            self.assertEqual(reader.execute("SELECT * FROM delivery_receipt").fetchall(),
                             [(1, "delivery-1", 12)])
        db.execute("INSERT INTO outbox VALUES (1,12)")
        with self.assertRaises(ReceiptMismatch):
            register(db, *self.request)
        print("archive: replay=(1,12), queued=0, receipts=1, dual evidence blocked")

    def test_replay_during_archive(self):
        register(self.db, *self.request)
        other = self.open_db()
        other.execute("PRAGMA busy_timeout=0")
        self.db.execute("BEGIN IMMEDIATE")
        self.db.execute("INSERT INTO delivery_receipt VALUES (1,'delivery-1',12)")
        with self.assertRaises(sqlite3.OperationalError) as busy:
            register(other, *self.request)
        self.assertEqual(busy.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.db.execute("DELETE FROM outbox WHERE line_id=1")
        self.db.execute("COMMIT")
        self.assertEqual(register(other, *self.request), (1, 12))
        self.assertEqual(self.snapshot()[1], [])
        print("archive overlap: SQLITE_BUSY -> replay=(1,12) queued=0")

    def test_archive_failure_and_recovery(self):
        register(self.db, *self.request)
        ack = (self.request[0], 1, 12, "delivery-1")
        self.db.execute("""CREATE TRIGGER fail_delete BEFORE DELETE ON outbox
                           BEGIN SELECT RAISE(ABORT, 'stop archive'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "stop archive"):
            archive_confirmed(self.db, *ack)
        self.assertEqual(self.snapshot()[1], [(1, 12)])
        with closing(connect(self.path)) as reader:
            self.assertEqual(reader.execute("SELECT * FROM delivery_receipt").fetchall(), [])
        self.db.execute("DROP TRIGGER fail_delete")
        self.assertTrue(archive_confirmed(self.db, *ack))
        register(self.db, "000034", self.request[1], 3)
        with self.assertRaises(sqlite3.IntegrityError):
            archive_confirmed(self.db, "000034", 2, 12, "delivery-1")
        self.assertEqual(self.snapshot()[1], [(2, 12)])
        print("archive rollback: queued=1 receipts=0; retry OK; reused confirmation blocked")

    def test_exit_before_commit(self):
        db = self.interrupt_and_change_size("before", 71)
        self.assertEqual(self.snapshot(), ([], []))
        self.assertEqual(register(db, *self.request), (1, 18))
        self.assertEqual(self.snapshot(), ([(1, "000033", "000042", 3, 18)], [(1, 18)]))
        print("uncommitted: rows=0/0, first commit after change=(1,18)")

    def test_lost_reply_and_new_pack_size(self):
        db = self.interrupt_and_change_size("after", 72)
        before = self.snapshot()
        self.assertEqual(before, ([(1, "000033", "000042", 3, 12)], [(1, 12)]))

        # A unique constraint alone cannot tell the original caller what committed.
        with self.assertRaises(sqlite3.IntegrityError) as duplicate:
            db.execute("INSERT INTO shipment_line(shipment_no, sku, packs) VALUES (?, ?, ?)",
                       self.request)
        self.assertEqual(duplicate.exception.sqlite_errorcode, sqlite3.SQLITE_CONSTRAINT_UNIQUE)
        self.assertEqual(register(db, *self.request), (1, 12))

        # Both altered requests calculate to the original 12 pieces.
        for sku, packs in [("000042", 2), ("000043", 3)]:
            total, = db.execute(
                "SELECT pieces_per_pack * ? FROM sku_pack WHERE sku = ?", (packs, sku)
            ).fetchone()
            self.assertEqual(total, 12)
            with self.assertRaises(RequestConflict):
                register(db, "000033", sku, packs)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(register(db, "000034", "000042", 3), (2, 18))
        self.assertEqual(self.snapshot(), (
            [*before[0], (2, "000034", "000042", 3, 18)], [(1, 12), (2, 18)]))
        print("reopen: UNIQUE, retry=(1,12), same-total conflicts=2, new=(2,18)")

    def contend(self, outcome):
        other = self.open_db()
        other.execute("PRAGMA busy_timeout=0")
        self.db.execute("BEGIN IMMEDIATE")
        _record(self.db, *self.request)
        self.assertEqual(self.snapshot(), ([], []))
        with self.assertRaises(sqlite3.OperationalError) as busy:
            register(other, *self.request)
        self.assertEqual(busy.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertFalse(other.in_transaction)
        self.db.execute(outcome)
        return other

    def test_busy_then_create(self):
        other = self.contend("ROLLBACK")
        self.assertEqual(self.snapshot(), ([], []))
        self.assertEqual(register(other, *self.request), (1, 12))
        self.assertEqual(self.snapshot(), ([(1, "000033", "000042", 3, 12)], [(1, 12)]))
        print("busy -> rollback -> create, rows=1/1")

    def test_busy_then_replay(self):
        other = self.contend("COMMIT")
        before = self.snapshot()
        self.assertEqual(before, ([(1, "000033", "000042", 3, 12)], [(1, 12)]))
        self.assertEqual(register(other, *self.request), (1, 12))
        with self.assertRaises(RequestConflict):
            register(other, "000033", "000043", 3)
        self.assertEqual(self.snapshot(), before)
        print("busy -> commit -> replay, rows=1/1")

    def test_invalid_pack_counts(self):
        for bad in (True, 0, -1, 1.5, "3", 2**63):
            with self.assertRaises(ValueError):
                register(self.db, "000033", "000042", bad)
        # The trigger can produce a REAL even when both inputs are integers.
        with self.assertRaises(ReceiptMismatch):
            register(self.db, "000033", "000042", 2**62)
        self.assertEqual(self.snapshot(), ([], []))
        print("invalid pack counts and overflow: rows=0/0")

    def test_reader_blocks_commit(self):
        mode, = self.db.execute("PRAGMA journal_mode=DELETE").fetchone()
        self.assertEqual(mode, "delete")
        reader = self.open_db()
        reader.execute("BEGIN")
        self.assertEqual(reader.execute("SELECT * FROM outbox").fetchall(), [])
        self.db.execute("PRAGMA busy_timeout=0")
        statements = []
        self.db.set_trace_callback(statements.append)
        try:
            with self.assertRaises(sqlite3.OperationalError) as busy:
                register(self.db, *self.request)
        finally:
            self.db.set_trace_callback(None)
        self.assertEqual(busy.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertEqual(statements[-2:], ["COMMIT", "ROLLBACK"])
        self.assertFalse(self.db.in_transaction)
        reader.execute("COMMIT")
        self.assertEqual(self.snapshot(), ([], []))
        self.assertEqual(register(self.db, *self.request), (1, 12))
        self.assertEqual(self.snapshot(), ([(1, "000033", "000042", 3, 12)], [(1, 12)]))
        print("reader blocks COMMIT: busy -> rollback, rows=0/0, retry=(1,12)")

    def test_event_failure_rolls_back_line(self):
        self.db.execute("""
            CREATE TEMP TRIGGER fail_event BEFORE INSERT ON outbox
            BEGIN SELECT RAISE(ABORT, 'outbox unavailable'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "outbox unavailable"):
            register(self.db, *self.request)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.snapshot(), ([], []))
        self.db.execute("DROP TRIGGER fail_event")
        self.assertEqual(register(self.db, *self.request), (1, 12))
        self.assertEqual(self.snapshot()[1], [(1, 12)])
        print("event abort: rows=0/0, retry=(1,12)")

    def test_inconsistent_event_stops_replay(self):
        register(self.db, *self.request)
        for damage in ("UPDATE outbox SET pieces=11", "UPDATE outbox SET pieces=0",
                       "DELETE FROM outbox"):
            self.db.execute(damage)
            before = self.snapshot()
            with self.assertRaises(ReceiptMismatch):
                register(self.db, *self.request)
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.snapshot(), before)
        print("events 11, 0 and missing: blocked, no repair")


if __name__ == "__main__":
    print("SQLite", sqlite3.sqlite_version)
    unittest.main()
