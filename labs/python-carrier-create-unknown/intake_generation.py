"""Apply a verified receipt only from its original non-reused physical stream."""
from contextlib import closing
import json
import sqlite3

from generation import read_plan
from verify import canonical_receipt
from verify_delivery import unique_fields


def initialize_inbox(db):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TABLE qualified_inbox (
            ref TEXT PRIMARY KEY, stream TEXT NOT NULL, generation TEXT NOT NULL,
            created TEXT NOT NULL, seq INTEGER NOT NULL, body BLOB NOT NULL,
            UNIQUE(stream, seq)
        ) STRICT""")


def store_receipt(db, ref, msg, *, before_commit=lambda: None):
    meta = msg.metadata
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        plan = read_plan(conn, ref)
        if not plan or not plan[-1]:
            return "HOLD_UNBOUND"
        stream, generation, created, subject, seq, publication, body, _ = plan
        # Use broker delivery metadata, not the stream name or ticket in payload.
        if meta.stream != stream or meta.sequence.stream != seq or msg.subject != subject:
            return "HOLD_ORIGIN"
        # A service-managed stream name includes the generation and cannot be reused.
        if not stream.endswith("_" + generation) or not subject.endswith("." + generation):
            return "HOLD_ORIGIN"
        if msg.data != body or (msg.headers or {}).get("X-Carrier-Publication") != publication:
            return "HOLD_CONTENT"
        try:
            receipt = json.loads(msg.data, object_pairs_hook=unique_fields)
        except ValueError:
            return "HOLD_CONTENT"
        if not isinstance(receipt, dict) or canonical_receipt(ref, receipt) is None:
            return "HOLD_CONTENT"
        evidence = (stream, generation, created, seq, body)
        existing = conn.execute("""SELECT stream,generation,created,seq,body
                                   FROM qualified_inbox WHERE ref=?""", (ref,)).fetchone()
        if existing:
            return "REPLAY" if existing == evidence else "HOLD_CONFLICT"
        conn.execute("INSERT INTO qualified_inbox VALUES (?,?,?,?,?,?)", (ref, *evidence))
        before_commit()
        return "STORED"


async def receive(db, ref, msg, *, before_commit=lambda: None, after_commit=lambda: None):
    result = store_receipt(db, ref, msg, before_commit=before_commit)
    if result in ("STORED", "REPLAY"):
        after_commit()
        await msg.ack_sync(timeout=2)
    return result
