"""Relay immutable local scans. Only the consumer database defines counted scans."""
import json

from jsonschema.exceptions import ValidationError

from receipts import Conflict
from verify import decode_receipt, strict

SUBJECT = "warehouse.scan"
STREAM = "SCANS"
REPORT = """CREATE TABLE counted(
    source TEXT NOT NULL, event_id TEXT NOT NULL,
    tracking TEXT NOT NULL, scanned_at TEXT NOT NULL,
    PRIMARY KEY(source, event_id));
CREATE TABLE quarantine(
    stream TEXT NOT NULL, seq INTEGER NOT NULL,
    reason TEXT NOT NULL, body BLOB NOT NULL,
    PRIMARY KEY(stream, seq))"""


async def publish(db, js):
    """One relay, one message per call. Never await the network inside a transaction."""
    if db.in_transaction:
        raise ValueError("idle connection required")
    row = db.execute("""
        SELECT source,event_id,tracking,scanned_at FROM outbox JOIN scan USING(source,event_id)
        ORDER BY source,event_id LIMIT 1""").fetchone()
    if row is None:
        return None
    source, event_id, tracking, timestamp = row
    body = json.dumps(dict(source=source, event_id=event_id, tracking=tracking,
                           scannedAt=timestamp)).encode()
    ack = await js.publish(SUBJECT, body, stream=STREAM, timeout=2)
    if ack.stream != STREAM:
        raise RuntimeError("unexpected stream")
    return source, event_id


def confirm(db, key):
    """Call only with the key returned by publish, on an autocommit connection."""
    db.execute("DELETE FROM outbox WHERE source=? AND event_id=?", key)


def count_once(db, data):
    """Commit before ack. A row represents one scan, not one tracking number."""
    event = decode_receipt(data.decode("utf-8"))
    if not isinstance(event, dict):
        raise ValueError("expected scan envelope")
    key = event.pop("source", None), event.pop("event_id", None)
    if any(not isinstance(k, str) or not k or k.strip() != k for k in key):
        raise ValueError("invalid event key")
    strict.validate(event)
    values = event["tracking"], event["scannedAt"]
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = db.execute(
            "SELECT tracking,scanned_at FROM counted WHERE source=? AND event_id=?", key
        ).fetchone()
        if prior is None:
            db.execute("INSERT INTO counted VALUES(?,?,?,?)", key + values)
        elif tuple(prior) != values:
            raise Conflict("different scan for existing event")
        db.execute("COMMIT")
        return prior is None
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def consume(db, msg):
    """Use an idle autocommit connection dedicated to this stream lifetime."""
    if db.in_transaction:
        raise ValueError("idle connection required")
    meta = msg.metadata
    if meta.stream != STREAM or msg.subject != SUBJECT:
        raise RuntimeError("unexpected scan route")
    try:
        return "new" if count_once(db, msg.data) else "duplicate"
    except Conflict:
        reason = "conflict"
    except (ValueError, ValidationError):
        reason = "invalid"

    key = meta.stream, meta.sequence.stream
    db.execute("""INSERT INTO quarantine VALUES(?,?,?,?)
                  ON CONFLICT(stream,seq) DO NOTHING""", key + (reason, msg.data))
    saved = db.execute("SELECT reason,body FROM quarantine WHERE stream=? AND seq=?", key)
    if saved.fetchone() != (reason, msg.data):
        raise RuntimeError("quarantine identity mismatch")
    return reason
