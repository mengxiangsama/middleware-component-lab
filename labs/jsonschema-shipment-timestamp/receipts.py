"""Single-site scan log and pending delivery keys on one SQLite connection."""
from verify import decode_receipt, strict

SCHEMA = """
CREATE TABLE scan (
    source TEXT NOT NULL, event_id TEXT NOT NULL,
    tracking TEXT NOT NULL, scanned_at TEXT NOT NULL,
    PRIMARY KEY (source, event_id)
);
CREATE TABLE outbox (
    source TEXT NOT NULL, event_id TEXT NOT NULL,
    PRIMARY KEY (source, event_id),
    FOREIGN KEY (source, event_id) REFERENCES scan(source, event_id)
);
"""


class Conflict(ValueError):
    pass


def record(db, source, event_id, body):
    """Use a trusted source and stable event ID from the transport envelope."""
    if db.in_transaction:
        raise ValueError("use an idle connection")
    for key in (source, event_id):
        if not isinstance(key, str) or not key or key.strip() != key:
            raise ValueError("invalid source or event ID")
    event = decode_receipt(body)
    strict.validate(event)
    key = (source, event_id)
    data = (event["tracking"], event["scannedAt"])
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = db.execute(
            "SELECT tracking, scanned_at FROM scan WHERE source=? AND event_id=?", key
        ).fetchone()
        if prior is None:
            db.execute("INSERT INTO scan VALUES (?, ?, ?, ?)", key + data)
            db.execute("INSERT INTO outbox VALUES (?, ?)", key)
            result = "stored"
        elif tuple(prior) == data:
            result = "replay"
        else:
            raise Conflict("event ID reused with different scan data")
        db.execute("COMMIT")
        return result
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
