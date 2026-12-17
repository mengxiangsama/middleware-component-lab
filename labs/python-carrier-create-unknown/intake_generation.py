"""Verify the bound publication before choosing normal intake or manual review."""
from contextlib import closing
import json
import sqlite3

from generation import read_plan
from verify import canonical_receipt
from verify_delivery import unique_fields


def initialize_inbox(db):
    # A single ledger enforces exclusivity across both outcomes. Fresh lab DB only.
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""CREATE INDEX planned_position ON recovery_plan(stream,seq)""")
        conn.execute("""CREATE TABLE qualified_receipt (
            ref TEXT PRIMARY KEY, stream TEXT NOT NULL, generation TEXT NOT NULL,
            created TEXT NOT NULL, subject TEXT NOT NULL, seq INTEGER NOT NULL,
            publication TEXT NOT NULL, body BLOB NOT NULL,
            reason TEXT CHECK(reason IN ('UNREADABLE_JSON', 'MISSING_PARENT')),
            first_seen_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(stream, seq)
        ) STRICT""")
        conn.execute("""CREATE VIEW qualified_inbox AS
            SELECT ref,stream,generation,created,seq,body FROM qualified_receipt
            WHERE reason IS NULL""")
        conn.execute("""CREATE VIEW qualified_quarantine AS
            SELECT * FROM qualified_receipt WHERE reason IS NOT NULL""")


def reject_constant(value):
    raise ValueError("non-standard JSON constant")


def classify(ref, raw):
    """None for a valid receipt. HOLD for anything outside the two review rules."""
    try:
        body = json.loads(raw, object_pairs_hook=unique_fields, parse_constant=reject_constant)
    except ValueError:
        return "UNREADABLE_JSON"
    if not isinstance(body, dict) or body.get("success") is not True:
        return "HOLD"
    data = body.get("msgData")
    if not isinstance(data, dict) or data.get("orderId") != ref:
        return "HOLD"
    if canonical_receipt(ref, body) is not None:
        return None
    # Absent/empty list or only child and return entries. Unknown types stay on hold.
    bills = data.get("waybillNoInfoList", [])
    if isinstance(bills, list) and all(
        isinstance(item, dict) and type(item.get("waybillType")) in (int, str)
        and str(item["waybillType"]) in ("2", "3") for item in bills
    ):
        return "MISSING_PARENT"
    return "HOLD"


def store_receipt(db, ref, msg, *, isolate_malformed=False, before_commit=lambda: None):
    meta = msg.metadata
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        # A malformed payload may have no usable reference. Resolve it from the binding.
        # Another matching plan can still bind after this transaction. An unrelated
        # publication that lost the same position does not claim this delivery.
        publication_id = (msg.headers or {}).get("X-Carrier-Publication")
        owners = conn.execute("""SELECT ref FROM recovery_plan
            WHERE stream=? AND seq=? AND
              (bound=1 OR (subject=? AND publication=? AND body=?)) LIMIT 2""",
            (meta.stream, meta.sequence.stream, msg.subject, publication_id, msg.data)).fetchall()
        if len(owners) > 1:
            return "HOLD_CONFLICT"
        if ref is None:
            if not owners:
                return "HOLD_UNBOUND"
            ref = owners[0][0]
        plan = read_plan(conn, ref)
        if not plan or plan[-1] != 1:
            return "HOLD_UNBOUND"
        stream, generation, created, subject, seq, publication, body, _ = plan
        # Use broker delivery metadata, not the stream name or ticket in payload.
        if meta.stream != stream or meta.sequence.stream != seq or msg.subject != subject:
            return "HOLD_ORIGIN"
        if not stream.endswith("_" + generation) or not subject.endswith("." + generation):
            return "HOLD_ORIGIN"
        if msg.data != body or publication_id != publication:
            return "HOLD_CONTENT"
        reason = classify(ref, body)
        if reason is not None and (not isolate_malformed or reason == "HOLD"):
            return "HOLD_CONTENT"
        evidence = (ref, stream, generation, created, subject, seq, publication, body, reason)
        existing = conn.execute("""SELECT ref,stream,generation,created,subject,seq,publication,body,reason
            FROM qualified_receipt WHERE ref=? OR (stream=? AND seq=?)""",
                                (ref, stream, seq)).fetchall()
        if existing:
            if existing != [evidence]:
                return "HOLD_CONFLICT"
            return "QUARANTINE_REPLAY" if reason else "REPLAY"
        conn.execute("""INSERT INTO qualified_receipt
            (ref,stream,generation,created,subject,seq,publication,body,reason)
            VALUES (?,?,?,?,?,?,?,?,?)""", evidence)
        before_commit()
        return "QUARANTINED" if reason else "STORED"


async def receive(db, ref, msg, *, isolate_malformed=False,
                  before_commit=lambda: None, after_commit=lambda: None):
    result = store_receipt(db, ref, msg, isolate_malformed=isolate_malformed,
                           before_commit=before_commit)
    if result in ("STORED", "REPLAY", "QUARANTINED", "QUARANTINE_REPLAY"):
        after_commit()
        await msg.ack_sync(timeout=2)
    return result
