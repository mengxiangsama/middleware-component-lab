"""Single-host session approvals kept outside the Redis restore set."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time


class ActiveSessions:
    def __init__(self, path):
        self.uri = Path(path).absolute().as_uri() + "?mode=rw"

    @classmethod
    def create(cls, path):
        # Provision once. Never silently replace a missing database during recovery.
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        ledger = cls(path)
        with ledger.connection() as db:
            db.execute("""CREATE TABLE active (
                session_key TEXT PRIMARY KEY NOT NULL,
                principal TEXT NOT NULL,
                expires_at INTEGER NOT NULL CHECK (typeof(expires_at)='integer')
            )""")
        return ledger

    def connection(self):
        # Each operation is a single autocommitted statement on its own connection.
        return closing(sqlite3.connect(self.uri, uri=True, timeout=0.15, isolation_level=None))

    def grant(self, key, principal, expires_at):
        with self.connection() as db:
            db.execute("INSERT INTO active VALUES (?, ?, ?)", (key, principal, expires_at))

    def allows(self, key, principal):
        with self.connection() as db:
            row = db.execute("SELECT expires_at FROM active WHERE session_key=? AND principal=?",
                             (key, principal)).fetchone()
        return row is not None and row[0] > time.time_ns() // 1_000_000

    def revoke(self, key):
        with self.connection() as db:
            db.execute("DELETE FROM active WHERE session_key=?", (key,))

    def purge_expired(self):
        with self.connection() as db:
            return db.execute("DELETE FROM active WHERE expires_at<=?",
                              (time.time_ns() // 1_000_000,)).rowcount
