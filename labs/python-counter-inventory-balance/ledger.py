"""One local stocktake ledger. Each batch ID denotes one frozen count."""
from contextlib import closing
import json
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
        db.execute("""
            CREATE TABLE IF NOT EXISTS sealed (
                batch TEXT PRIMARY KEY NOT NULL, snapshot TEXT NOT NULL, report TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TRIGGER IF NOT EXISTS reject_late_scan BEFORE INSERT ON scans
            WHEN EXISTS (SELECT 1 FROM sealed WHERE batch = NEW.batch)
            BEGIN
                SELECT RAISE(ABORT, 'stocktake sealed');
            END
        """)


def require_id(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonblank string ID required")


def validate_scan(batch, event, warehouse, sku, units):
    for key in (batch, event, warehouse, sku):
        require_id(key)
    if type(units) is not int or not 0 < units < 2**63:
        raise ValueError("positive signed 64-bit quantity required")


def accept(path, batch, event, warehouse, sku, units, *, timeout=5):
    validate_scan(batch, event, warehouse, sku, units)
    with closing(connect(path, timeout)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sealed WHERE batch=?", (batch,)).fetchone():
            original = db.execute("""
                SELECT 1 FROM scans WHERE batch=? AND event=? AND warehouse=? AND sku=? AND units=?
            """, (batch, event, warehouse, sku, units)).fetchone()
            return "replay" if original else "closed"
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


class ManifestMismatch(Exception):
    pass


def seal(path, batch, expected_rows, manifest, *, timeout=5):
    """Compare an independent final list of (event, warehouse, sku, units) to receipts."""
    require_id(batch)
    expected = count(expected_rows)
    if isinstance(manifest, (str, bytes, dict)):
        raise ValueError("explicit event rows required")
    declared = {}
    for event, warehouse, sku, units in manifest:
        validate_scan(batch, event, warehouse, sku, units)
        if event in declared:
            raise ManifestMismatch("duplicate event", event)
        declared[event] = (warehouse, sku, units)
    snapshot = json.dumps([sorted(expected.items()), sorted(declared.items())])

    with closing(connect(path, timeout)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT snapshot, report FROM sealed WHERE batch=?", (batch,)
        ).fetchone()
        if prior:
            if prior[0] != snapshot:
                raise ManifestMismatch("changed seal request", batch)
            return json.loads(prior[1])

        actual = {}
        for event, warehouse, sku, units in db.execute(
            "SELECT event, warehouse, sku, units FROM scans WHERE batch=?", (batch,)
        ):
            if event in actual:
                raise DisputedScan(batch, event)
            actual[event] = (warehouse, sku, units)
        if actual != declared:
            raise ManifestMismatch("receipts differ from final manifest", batch)
        rows = [list(row) for row in differences(expected, count(actual.values()))]
        db.execute("INSERT INTO sealed VALUES (?, ?, ?)", (batch, snapshot, json.dumps(rows)))
    return rows
