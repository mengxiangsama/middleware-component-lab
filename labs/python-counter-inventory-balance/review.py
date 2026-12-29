"""Record a local review decision without adjusting sealed inventory."""
from contextlib import closing

from ledger import connect, require_id, validate_scan


def initialize_reviews(path):
    with closing(connect(path)) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS late_reviews (
                batch TEXT NOT NULL, event TEXT NOT NULL,
                warehouse TEXT NOT NULL, sku TEXT NOT NULL, units INTEGER NOT NULL,
                request_id TEXT NOT NULL UNIQUE, reviewer TEXT NOT NULL,
                action TEXT NOT NULL CHECK (action IN ('dismiss', 'recount')),
                evidence TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (batch, event, warehouse, sku, units),
                FOREIGN KEY (batch, event, warehouse, sku, units)
                  REFERENCES late_scans(batch, event, warehouse, sku, units)
            ) WITHOUT ROWID
        """)


def pending(path, batch):
    require_id(batch)
    with closing(connect(path)) as db:
        return db.execute("""
            SELECT event, warehouse, sku, units, reason FROM late_scans
            LEFT JOIN late_reviews USING (batch, event, warehouse, sku, units)
            WHERE batch = ? AND request_id IS NULL
            ORDER BY event, warehouse, sku, units
        """, (batch,)).fetchall()


def decide(path, batch, event, warehouse, sku, units, *, request_id, reviewer,
           action, evidence, timeout=5):
    validate_scan(batch, event, warehouse, sku, units)
    for value in (request_id, reviewer, evidence):
        require_id(value)
    if action not in ("dismiss", "recount"):
        raise ValueError("unknown decision")
    key = (batch, event, warehouse, sku, units)
    payload = (request_id, reviewer, action, evidence)
    with closing(connect(path, timeout)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("""
            SELECT batch,event,warehouse,sku,units,request_id,reviewer,action,evidence
            FROM late_reviews WHERE request_id = ?
        """, (request_id,)).fetchone()
        if prior is not None:
            return "replay" if prior == key + payload else "request_conflict"
        row = db.execute("""
            SELECT request_id FROM late_scans
            LEFT JOIN late_reviews USING (batch, event, warehouse, sku, units)
            WHERE (batch,event,warehouse,sku,units) = (?,?,?,?,?)
        """, key).fetchone()
        if row is None:
            return "not_found"
        if row[0] is not None:
            return "already_decided"
        db.execute("""
            INSERT INTO late_reviews
            (batch,event,warehouse,sku,units,request_id,reviewer,action,evidence)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, key + payload)
        return "recorded"
