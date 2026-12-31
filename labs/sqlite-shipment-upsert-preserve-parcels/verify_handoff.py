"""Hand unknown shipments and conflicting snapshots to a SQLite inbox before acknowledging JetStream."""
import asyncio
from contextlib import closing
import json
import sqlite3
import sys

import nats
from nats.js.api import ConsumerConfig, StorageType

from verify import SCHEMA, connect, outcome
from verify_callback import REVIEW, apply_locked
from verify_jetstream import STREAM, SUBJECT, run

HOLD = """
CREATE TABLE held (
    seq INTEGER PRIMARY KEY,
    body BLOB NOT NULL,
    resolution TEXT
);
"""


def handle(db, seq, body=None):
    """One database per stream incarnation. Only trusted snapshots. No body = operator retry."""
    with closing(connect(db, timeout=0.1)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        prior = con.execute("SELECT body, resolution FROM held WHERE seq=?", (seq,)).fetchone()
        if body is None:
            if prior is None:
                raise KeyError(seq)
            if prior[1] is not None:
                return prior[1]
            body = prior[0]
        elif prior is not None:
            if prior[0] != body:
                raise ValueError("sequence reused with a different snapshot")
            return "held"

        doc = json.loads(body)
        result = apply_locked(con, doc["tracking"], doc["rev"], doc["status"])
        if result in ("unknown", "review") and prior is None:
            con.execute("INSERT INTO held(seq, body) VALUES (?, ?)", (seq, body))
            return "held"
        if result == "unknown":
            return "held"
        if prior is not None and result in ("updated", "replay", "stale"):
            con.execute("UPDATE held SET resolution=? WHERE seq=?", (result, seq))
        return result


async def consume(db, msg, *, omit_ack=False):
    result = await asyncio.to_thread(handle, db, msg.metadata.sequence.stream, msg.data)
    if result in ("held", "updated", "replay", "stale") and not omit_ack:
        await msg.ack_sync(timeout=2)
    return result


async def exercise(root, port):
    db = root / "handoff.db"
    with closing(connect(db)) as con:
        con.executescript(SCHEMA + REVIEW + HOLD)
    nc = await nats.connect(f"nats://127.0.0.1:{port}", allow_reconnect=False, connect_timeout=2)
    try:
        js = nc.jetstream()
        await js.add_stream(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE)
        sub = await js.pull_subscribe(SUBJECT, durable="handoff", stream=STREAM,
                                      config=ConsumerConfig(ack_wait=1, max_ack_pending=1))
        missing = b'{"tracking":"000022","rev":2,"status":"scanned"}'
        known = b'{"tracking":"000021","rev":3,"status":"delivered"}'
        seq = (await js.publish(SUBJECT, missing, stream=STREAM)).seq
        await js.publish(SUBJECT, known, stream=STREAM)

        async def receive(body, attempt):
            msg, = await sub.fetch(1, timeout=5)
            assert msg.data == body and msg.metadata.num_delivered == attempt
            if body == missing:
                assert msg.metadata.sequence.stream == seq
            return msg

        with closing(connect(db)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            try:
                await consume(db, await receive(missing, 1))
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
            else:
                raise AssertionError("busy store must not confirm")
            assert writer.execute("SELECT count(*) FROM held").fetchone() == (0,)
            writer.rollback()
        info = await sub.consumer_info()
        assert (info.num_pending, info.num_ack_pending) == (1, 1)
        print("store busy: held=0 pending=1 ack_pending=1")

        assert await consume(db, await receive(missing, 2), omit_ack=True) == "held"
        assert handle(db, seq) == "held"
        with closing(connect(db)) as con, con:
            assert con.execute("SELECT * FROM held").fetchall() == [(seq, missing, None)]
            con.execute("INSERT INTO shipment VALUES (502, '000022', 1, 'accepted')")
        assert await consume(db, await receive(missing, 3)) == "held"
        assert await consume(db, await receive(known, 1)) == "updated"
        info = await sub.consumer_info()
        assert (info.num_pending, info.num_ack_pending) == (0, 0)
        with closing(connect(db)) as con:
            assert con.execute("SELECT rev FROM shipment WHERE id=502").fetchone() == (1,)
            assert con.execute("SELECT status FROM shipment WHERE id=501").fetchone() == ("delivered",)
        print("handoff replay: 000022 held, 000021 delivered, ack_pending=0")

        assert handle(db, seq) == "updated"
        assert handle(db, seq) == "updated"
        try:
            handle(db, seq, known)
        except ValueError as exc:
            assert "sequence reused" in str(exc)
        else:
            raise AssertionError("different body must fail")
        with closing(connect(db)) as con:
            assert con.execute("SELECT * FROM held").fetchall() == [(seq, missing, "updated")]
            assert con.execute("SELECT rev,status FROM shipment WHERE id=502").fetchone() == (2, "scanned")
        assert outcome(db)[1:] == ([(101, 2), (102, 5)], 7, [])
        print("manual retry twice: 000022 scanned v2, resolved=1, units=7")

        conflict = b'{"tracking":"000021","rev":3,"status":"scanned"}'
        next_order = b'{"tracking":"000022","rev":3,"status":"delivered"}'
        disputed = (await js.publish(SUBJECT, conflict, stream=STREAM)).seq
        await js.publish(SUBJECT, next_order, stream=STREAM)
        with closing(connect(db)) as con:
            con.execute("""CREATE TRIGGER reject_hold BEFORE INSERT ON held
                           BEGIN SELECT RAISE(ABORT, 'hold failed'); END""")
            try:
                await consume(db, await receive(conflict, 1))
            except sqlite3.IntegrityError as exc:
                assert str(exc) == "hold failed"
            else:
                raise AssertionError("incomplete handoff")
            assert con.execute("SELECT * FROM review").fetchall() == []
            assert con.execute("SELECT seq FROM held WHERE resolution IS NULL").fetchall() == []
            con.execute("DROP TRIGGER reject_hold")
        info = await sub.consumer_info()
        assert (info.num_pending, info.num_ack_pending) == (1, 1)
        print("hold failed: review=0 pending=1 ack_pending=1")

        assert await consume(db, await receive(conflict, 2), omit_ack=True) == "held"
        assert await consume(db, await receive(conflict, 3)) == "held"
        assert await consume(db, await receive(next_order, 1)) == "updated"
        info = await sub.consumer_info()
        assert (info.num_pending, info.num_ack_pending) == (0, 0)
        assert handle(db, disputed) == "review"
        with closing(connect(db)) as con:
            assert con.execute("SELECT * FROM review").fetchall() == [
                ("000021", 3, "delivered", "scanned")]
            assert con.execute("SELECT * FROM held WHERE resolution IS NULL").fetchall() == [
                (disputed, conflict, None)]
            assert con.execute("SELECT tracking, rev, status FROM shipment ORDER BY id").fetchall() == [
                ("000021", 3, "delivered"), ("000022", 3, "delivered")]
        assert outcome(db)[1:] == ([(101, 2), (102, 5)], 7, [])
        print("conflict x3: review=1 open=1 both delivered v3 units=7 ack_pending=0")
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    run(sys.argv[1], exercise)
