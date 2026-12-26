"""Exercise real file-backed writer contention, rollback and retries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

from jsonschema.exceptions import ValidationError
from receipts import Conflict, SCHEMA, record
from verify import queue, valid


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=4)
    db.execute("PRAGMA foreign_keys=ON")
    return closing(db)


def keys(db):
    stored = db.execute("SELECT source,event_id FROM scan ORDER BY 1,2").fetchall()
    assert stored == db.execute("SELECT source,event_id FROM outbox ORDER BY 1,2").fetchall()
    return stored


def verify(path):
    body = json.dumps(valid)
    barrier = Barrier(2, timeout=5)

    def worker(_):
        with connect(path) as db:
            barrier.wait()
            return record(db, "east", "001", body)

    with connect(path) as db:
        db.executescript(SCHEMA)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(worker, range(2))) == ["replay", "stored"]
    with connect(path) as db:
        assert keys(db) == [("east", "001")]
        reordered = json.dumps(dict(reversed(list(valid.items()))))
        assert record(db, "east", "001", reordered) == "replay"
        for text, error in [
            (json.dumps(dict(valid, tracking="000022")), Conflict),
            (json.dumps(dict(valid, scannedAt="2026-12-07T18:31:00Z")), Conflict),
            (json.dumps(dict(valid, tracking="21")), ValidationError),
            ('{"tracking":"000022",' + body[1:], ValueError),
        ]:
            try:
                record(db, "east", "001", text)
            except error:
                assert not db.in_transaction
            else:
                raise AssertionError("unexpected acceptance")
        assert db.execute("SELECT tracking, scanned_at FROM scan").fetchall() == [
            ("000021", valid["scannedAt"])]
        print("concurrent stored=1 replay=1; reopened replay; conflicts=2 invalid=2")
        db.execute("""CREATE TEMP TRIGGER reject_pending BEFORE INSERT ON outbox
                      BEGIN SELECT RAISE(ABORT, 'pending unavailable'); END""")
        try:
            record(db, "east", "002", body)
        except sqlite3.IntegrityError as exc:
            assert str(exc) == "pending unavailable"
        else:
            raise AssertionError("expected pending insert failure")
        assert not db.in_transaction and keys(db) == [("east", "001")]
    with connect(path) as db:
        assert record(db, "east", "002", body) == "stored"
        assert record(db, "west", "001", body) == "stored"
        assert keys(db) == [("east", "001"), ("east", "002"), ("west", "001")]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert not queue
        print("rollback=1/1; retry and independent scans=3/3; memory queue=0")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        verify(Path(tmp) / "scans.db")
    print("SQLite", sqlite3.sqlite_version)
