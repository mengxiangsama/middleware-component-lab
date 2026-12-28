"""One local stocktake ledger. Each batch ID denotes one frozen count."""
from contextlib import closing
import sqlite3

from verify import count, differences


def connect(path, timeout=5):
    return sqlite3.connect(path, timeout=timeout, isolation_level=None,
                           autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)


def initialize(path):
    with closing(connect(path)) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS scans (
                batch TEXT NOT NULL, event TEXT NOT NULL,
                warehouse TEXT NOT NULL, sku TEXT NOT NULL,
                units INTEGER NOT NULL CHECK (units > 0),
                PRIMARY KEY (batch, event, warehouse, sku, units)
            ) WITHOUT ROWID
        """)


def require_id(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonblank string ID required")


def accept(path, batch, event, warehouse, sku, units, *, timeout=5):
    for key in (batch, event, warehouse, sku):
        require_id(key)
    if type(units) is not int or not 0 < units < 2**63:
        raise ValueError("positive signed 64-bit quantity required")

    with closing(connect(path, timeout)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        inserted = db.execute("""
            INSERT INTO scans VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(batch, event, warehouse, sku, units) DO NOTHING
        """, (batch, event, warehouse, sku, units)).rowcount
        variants = db.execute(
            "SELECT count(*) FROM scans WHERE batch=? AND event=?", (batch, event)
        ).fetchone()[0]
    # Commit conflicting observations too. A retry must never erase the dispute.
    if variants > 1:
        return "conflict"
    return "accepted" if inserted else "replay"


class DisputedScan(Exception):
    pass


def review(path, batch, expected_rows):
    require_id(batch)
    expected = count(expected_rows)
    seen = set()

    def unique_rows(db):
        # A single SELECT sees one snapshot, including the conflict check.
        for event, warehouse, sku, units in db.execute(
            "SELECT event, warehouse, sku, units FROM scans WHERE batch=?", (batch,)
        ):
            if event in seen:
                raise DisputedScan(batch, event)
            seen.add(event)
            yield warehouse, sku, units

    with closing(connect(path)) as db:
        return differences(expected, count(unique_rows(db)))
