"""Verify billing receipts across independent MySQL and SQLite transactions."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory

import nats
from nats.js.api import StreamConfig
from nats.js.errors import NotFoundError
import pymysql

from nats_runtime import start_nats
from outbox import body, claim, confirm, transaction
from projection_retirement import apply_projection, retire_all, stage_with_roster
from run_lab import read
from verify import interrupt, main
from verify_retire_all import A, B, BILLING, DISPLAY, fault, rollback_expected

HERE = Path(__file__).resolve().parent
STORE = "local-billing-2026-v1"


def init_billing(path, name):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE identity (singleton INTEGER PRIMARY KEY CHECK(singleton=1), name TEXT NOT NULL);
        CREATE TABLE billed (shipment INTEGER PRIMARY KEY, units INTEGER NOT NULL CHECK(units>0));
        CREATE TABLE receipt (event TEXT PRIMARY KEY, payload BLOB NOT NULL);
        """)
        db.execute("INSERT INTO identity VALUES (1,?)", (name,))


def authoritative(db, eid):
    rows = read(db, """SELECT payload, 0 FROM shipment_outbox WHERE event_id=%s
        UNION ALL SELECT payload, 1 FROM shipment_outbox_history WHERE event_id=%s""", (eid, eid))
    if len(rows) != 1:
        return None
    return body(json.loads(rows[0][0])), bool(rows[0][1])


def bill(db, path, payload, *, before_receipt=lambda: None):
    data = json.loads(payload)
    eid = data["event_id"]
    if not read(db, "SELECT 1 FROM dispatch_required_projection WHERE event_id=%s AND projection=%s",
                (eid, BILLING)):
        return "NOT_REQUIRED"
    canonical = body(data)
    original = authoritative(db, eid)
    if original is None or original[0] != canonical:
        return "SOURCE_CONFLICT"
    # Never use read-write-create when reopening an already identified billing store.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as sql, sql:
        sql.execute("PRAGMA synchronous=FULL")
        sql.execute("BEGIN IMMEDIATE")
        if sql.execute("SELECT name FROM identity WHERE singleton=1").fetchall() != [(STORE,)]:
            return "WRONG_STORE"
        seen = sql.execute("SELECT payload FROM receipt WHERE event=?", (eid,)).fetchone()
        if seen:
            return "DUPLICATE" if seen[0] == canonical else "CONFLICT"
        if original[1]:
            return "ARCHIVED_MISSING_RECEIPT"
        sql.execute("INSERT INTO billed VALUES (?,?)", (data["shipment_id"], data["quantity"]))
        before_receipt()
        sql.execute("INSERT INTO receipt VALUES (?,?)", (eid, canonical))
        return "APPLIED"


def mirror(db, path, eid):
    # A read from an authorized billing store; do not trust PubAck or message-provided identity.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as sql:
        if sql.execute("SELECT name FROM identity WHERE singleton=1").fetchall() != [(STORE,)]:
            return "WRONG_STORE"
        receipt = sql.execute("SELECT payload FROM receipt WHERE event=?", (eid,)).fetchone()
    if receipt is None:
        return "MISSING"

    def store():
        rows = read(db, "SELECT payload FROM shipment_outbox WHERE event_id=%s FOR UPDATE", (eid,))
        if not rows:
            # A late relay must not recreate or alter archive evidence.
            return "ARCHIVED" if authoritative(db, eid) == (receipt[0], True) else "UNKNOWN_OR_CONFLICT"
        source = json.loads(rows[0][0])
        if body(source) != receipt[0]:
            return "SOURCE_CONFLICT"
        if not read(db, "SELECT 1 FROM dispatch_required_projection WHERE event_id=%s AND projection=%s",
                    (eid, BILLING)):
            return "NOT_REQUIRED"
        values = source["shipment_id"], source["quantity"]
        old = read(db, """SELECT shipment_id,quantity FROM dispatch_projection_receipt
                          WHERE event_id=%s AND projection=%s FOR UPDATE""", (eid, BILLING))
        if old:
            return "REPLAY" if old == (values,) else "CONFLICT"
        read(db, "INSERT INTO dispatch_projection_receipt VALUES (%s,%s,%s,%s)", (eid, BILLING, *values))
        return "RECORDED"

    return transaction(db, store)


def billed(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as sql:
        return sql.execute("SELECT * FROM billed ORDER BY shipment").fetchall()


async def prove(url, cfg, root):
    good, wrong, conflict, missing = (root / (name + ".sqlite") for name in ("billing", "wrong", "conflict", "missing"))
    init_billing(good, STORE)
    init_billing(wrong, "other-billing")
    init_billing(conflict, STORE)
    init_billing(missing, STORE)
    with closing(pymysql.connect(**cfg)) as setup:
        read(setup, "CREATE DATABASE split_retire")
        setup.select_db("split_retire")
        for file in ("schema-writer.sql", "projection-retirement.sql"):
            for stmt in filter(str.strip, (HERE / file).read_text().split(";")):
                read(setup, stmt)
        read(setup, "INSERT INTO shipment VALUES (201,'PACKED',2,3),(202,'PACKED',1,5)")
    cfg = dict(cfg, database="split_retire")
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        js = nc.jetstream()
        stream, subject = "SPLIT_RETIRE", "shipments.dispatched"
        await js.add_stream(StreamConfig(name=stream, subjects=[subject], max_msgs=1))
        display = await js.pull_subscribe(subject, durable="split_display", stream=stream)
        billing = await js.pull_subscribe(subject, durable="split_billing", stream=stream)
        with closing(pymysql.connect(**cfg)) as db:
            async def dispatch(shipment, event, names):
                assert transaction(db, lambda: stage_with_roster(db, shipment, names))
                ticket = claim(db, "publisher", 1)
                assert ticket[0] == event
                ack = await js.publish(subject, ticket[1])
                assert confirm(db, ticket)
                return ack.seq

            async def fetch(sub, seq):
                msg, = await sub.fetch(1, timeout=4)
                assert msg.metadata.sequence.stream == seq
                return msg

            seq = await dispatch(201, A, (DISPLAY, BILLING))
            msg = await fetch(display, seq)
            assert apply_projection(db, DISPLAY, msg.data) == "APPLIED"
            await msg.ack_sync(timeout=2)
            msg = await fetch(billing, seq)
            raw = body(json.loads(msg.data))
            bad = body(dict(json.loads(raw), quantity=60))
            assert bill(db, good, bad) == "SOURCE_CONFLICT"
            rollback_expected(lambda: bill(db, good, raw, before_receipt=fault))
            assert billed(good) == [] and mirror(db, good, A) == "MISSING"
            await msg.nak()
            msg = await fetch(billing, seq)
            assert msg.metadata.num_delivered == 2
            assert bill(db, good, msg.data) == "APPLIED"
            # Leave the delivery unacked and do not mirror the receipt; local transaction is already durable.
            assert billed(good) == [(201, 6)]
            assert retire_all(db, A) == "WAIT:" + BILLING
            # Put the real bytes in the wrong fixture; put wrong bytes in a same-ID test fixture.
            for path, value in ((wrong, raw), (conflict, bad)):
                with closing(sqlite3.connect(path)) as sql, sql:
                    sql.execute("INSERT INTO receipt VALUES (?,?)", (A, value))
            assert mirror(db, wrong, A) == "WRONG_STORE"
            assert mirror(db, conflict, A) == "SOURCE_CONFLICT"
            assert retire_all(db, A) == "WAIT:" + BILLING
            next_seq = await dispatch(202, B, (DISPLAY,))
            try:
                await js.get_msg(stream, seq=seq)
            except NotFoundError:
                pass
            else:
                raise AssertionError("A must have been evicted")
            msg = await fetch(display, next_seq)
            assert apply_projection(db, DISPLAY, msg.data) == "APPLIED"
            await msg.ack_sync(timeout=2)
            msg = await fetch(billing, next_seq)
            assert bill(db, good, msg.data) == "NOT_REQUIRED"
            await msg.ack_sync(timeout=2)
            assert retire_all(db, B) == "ARCHIVED"
            assert retire_all(db, A) == "WAIT:" + BILLING
            # Reopen SQLite and use the original receipt without the broker message.
            assert mirror(db, good, A) == "RECORDED" and mirror(db, good, A) == "REPLAY"
            assert retire_all(db, A) == "ARCHIVED" and mirror(db, good, A) == "ARCHIVED"
            again = await js.publish(subject, raw)
            msg = await fetch(billing, again.seq)
            assert bill(db, good, msg.data) == "DUPLICATE"
            await msg.ack_sync(timeout=2)
            assert billed(good) == [(201, 6)]
            assert bill(db, missing, raw) == "ARCHIVED_MISSING_RECEIPT" and billed(missing) == []
            assert read(db, "SELECT shipment_id,quantity FROM dispatch_projection_units "
                        "WHERE projection=%s ORDER BY shipment_id", (DISPLAY,)) == ((201, 6), (202, 5))
            assert read(db, "SELECT event_id FROM shipment_outbox_history ORDER BY event_id") == ((A,), (B,))
            print("A: rollback=0; redelivery bills 6. PubAck and local commit alone do not allow archive.")
            print("A: evicted; wrong store or quantity 60 refused; original receipt allows archive, replay still 6.")
            print("A: archived but local receipt missing; do not bill automatically.")
            print("MySQL", read(db, "SELECT VERSION()")[0][0],
                  "JetStream", nc.connected_server_version, "SQLite", sqlite3.sqlite_version)
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("requires assertions enabled")
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="outbox-split-") as temp:
            root = Path(temp)
            broker_dir = root / "broker"
            broker_dir.mkdir()
            with start_nats(broker, broker_dir, "normal") as url:
                asyncio.run(prove(url, cfg, root))
        assert not root.exists()

    main(server, base, lib, exercise=exercise)
