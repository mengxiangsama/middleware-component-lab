"""Freeze a WAL read snapshot for a shipment handoff manifest and database."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


def manifest(db):
    revision, = db.execute("SELECT revision FROM handoff_state WHERE id=1").fetchone()
    signature = sha256()
    count, total = 0, 0
    for shipment in db.execute("SELECT id, freight_cents FROM shipment ORDER BY id COLLATE BINARY"):
        signature.update(json.dumps(shipment, separators=(",", ":"), ensure_ascii=True).encode() + b"\n")
        count += 1
        total += shipment[1]
    return {"revision": revision, "count": count, "freight_cents": total,
            "shipment_sha256": signature.hexdigest()}


def backup_handoff(source: Path, destination: Path, revision, *, progress=None):
    """Use a fresh candidate path in a private directory. Return only after verification."""
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True,
                                 isolation_level=None)) as origin:
        if origin.execute("PRAGMA journal_mode").fetchone() != ("wal",):
            raise ValueError("this example requires SQLite WAL mode")
        origin.execute("BEGIN")
        expected = manifest(origin)  # This actual read pins the snapshot.
        if expected["revision"] != revision:
            raise ValueError("requested handoff revision is no longer current")
        with destination.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(destination)) as target:
                origin.backup(target, pages=2, progress=progress, sleep=0.02)
            origin.execute("ROLLBACK")  # Release the source snapshot before verifying the copy.
            with closing(sqlite3.connect(destination.resolve().as_uri() + "?mode=ro", uri=True)) as copied:
                if copied.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError("backup integrity check failed")
                if manifest(copied) != expected:
                    raise ValueError("backup does not match the handoff manifest")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
    return expected
