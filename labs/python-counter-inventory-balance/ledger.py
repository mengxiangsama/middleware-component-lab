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
            CREATE TABLE IF NOT EXISTS devices (
                batch TEXT NOT NULL, device TEXT NOT NULL, final_seq INTEGER,
                PRIMARY KEY (batch, device)
            ) WITHOUT ROWID
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS late_scans (
                batch TEXT NOT NULL, event TEXT NOT NULL,
                warehouse TEXT NOT NULL, sku TEXT NOT NULL,
                units INTEGER NOT NULL CHECK (units > 0),
                reason TEXT NOT NULL CHECK (reason IN ('new', 'changed')),
                PRIMARY KEY (batch, event, warehouse, sku, units)
            ) WITHOUT ROWID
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


def register(path, batch, devices):
    """Freeze a nonempty roster before accepting the first scan."""
    require_id(batch)
    if not isinstance(devices, (list, tuple)) or not devices:
        raise ValueError("explicit device list required")
    for device in devices:
        require_id(device)
        if ":" in device:
            raise ValueError("reserved separator")
    if len(set(devices)) != len(devices):
        raise ValueError("duplicate device")
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        prior = {row[0] for row in db.execute("SELECT device FROM devices WHERE batch=?", (batch,))}
        if prior == set(devices):
            return
        if prior or db.execute(
            "SELECT 1 FROM scans WHERE batch=? UNION ALL SELECT 1 FROM sealed WHERE batch=? LIMIT 1",
            (batch, batch),
        ).fetchone():
            raise ManifestMismatch("cannot change roster", batch)
        db.executemany("INSERT INTO devices(batch, device) VALUES (?, ?)",
                       [(batch, device) for device in devices])


def finish(path, batch, device, last):
    """The device declares its final contiguous sequence 1..last, including zero."""
    require_id(batch)
    require_id(device)
    if type(last) is not int or not 0 <= last < 2**63:
        raise ValueError("invalid last sequence")
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("""
            UPDATE devices SET final_seq=? WHERE batch=? AND device=? AND final_seq IS NULL
        """, (last, batch, device)).rowcount
        if not changed and db.execute(
            "SELECT final_seq FROM devices WHERE batch=? AND device=?", (batch, device)
        ).fetchone() != (last,):
            raise ManifestMismatch("unknown device or changed marker", device)


def _check_devices(db, batch, declared, required):
    limits = dict(db.execute("SELECT device, final_seq FROM devices WHERE batch=?", (batch,)))
    if not limits:
        if required:
            raise ManifestMismatch("missing roster", batch)
        return  # Original mode: externally completed manifest.
    if None in limits.values():
        raise ManifestMismatch("missing device completion", batch)
    # Distinct canonical IDs within the ranges plus full cardinality prove no gaps.
    for event in declared:
        device, _, seq = event.partition(":")
        if (device not in limits or not seq.isascii() or not seq.isdecimal()
                or seq.startswith("0") or len(seq) > 19 or int(seq) > limits[device]):
            raise ManifestMismatch("unexpected device sequence", event)
    if len(declared) != sum(limits.values()):
        raise ManifestMismatch("missing sequence", batch)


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
            if original:
                return "replay"
            # Classify against the frozen ledger, never against other late deliveries.
            db.execute("""
                INSERT INTO late_scans(batch, event, warehouse, sku, units, reason)
                VALUES (?, ?, ?, ?, ?, CASE WHEN EXISTS (
                    SELECT 1 FROM scans WHERE batch=? AND event=?
                ) THEN 'changed' ELSE 'new' END)
                ON CONFLICT(batch, event, warehouse, sku, units) DO NOTHING
            """, (batch, event, warehouse, sku, units, batch, event))
            return "closed"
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


def late_scans(path, batch):
    """Distinct late observations for review, not adjustments to the sealed count."""
    require_id(batch)
    with closing(connect(path)) as db:
        return db.execute("""
            SELECT event, warehouse, sku, units, reason FROM late_scans
            WHERE batch=? ORDER BY event, warehouse, sku, units
        """, (batch,)).fetchall()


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


def seal(path, batch, expected_rows, manifest, *, timeout=5, require_devices=False):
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
        _check_devices(db, batch, declared, require_devices)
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
