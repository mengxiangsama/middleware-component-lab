#!/usr/bin/env python3
"""Keep a misrouted waybill on hold without starving other JetStream receipts."""
import asyncio
from contextlib import closing
from importlib.metadata import version
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType

from verify import accept, read_intent, recovery_status
from verify_delivery import (BAD, DURABLE, OTHER, REF, STREAM, SUBJECT, audit, bind_publication,
                             broker, fetch, interrupt, prepare, receive, reply, ticket_status)


def evidence(db):
    with closing(sqlite3.connect(db)) as store:
        return store.execute("SELECT stream, position, ref, raw, reason FROM receipt_quarantine").fetchall()


async def counts(js, outstanding, waiting):
    info = await js.consumer_info(STREAM, DURABLE)
    assert (info.num_ack_pending, info.num_pending) == (outstanding, waiting)


async def exercise(db, url, js):
    for ref in (BAD, OTHER, REF):
        assert accept(db, ref, reply(ref, "A-" + ref))
    before = {ref: read_intent(db, ref) for ref in (BAD, OTHER, REF)}
    raw = json.dumps(reply(OTHER, "misrouted")).encode()
    wrong = await js.publish(SUBJECT, raw)
    good = await js.publish(SUBJECT, json.dumps(reply(OTHER, "A-" + OTHER)).encode())
    assert (wrong.seq, good.seq) == (1, 2)
    bind_publication(db, OTHER, good)

    async def redelivery(attempt):
        msg = await fetch(js)
        assert (msg.metadata.sequence.stream, msg.metadata.num_delivered) == (wrong.seq, attempt)
        assert msg.data == raw
        return msg

    early = await redelivery(1)
    assert await receive(db, early, isolate_mismatch=True) == "UNBOUND"
    assert not evidence(db)
    bind_publication(db, BAD, wrong)
    # With just one outstanding ACK allowed, the good ticket waits behind this one.
    assert await receive(db, await redelivery(2)) == "INVALID"
    await counts(js, 1, 1)
    assert ticket_status(db, BAD) == ticket_status(db, OTHER) == "AWAITING_RECEIPT"
    print("PASS unbound held; seq=1 redelivered, ack_pending=1 pending=1, seq=2 waiting")

    with closing(sqlite3.connect(db)) as store, store:
        store.execute("""CREATE TRIGGER fail_save AFTER INSERT ON receipt_quarantine
                         BEGIN SELECT RAISE(ABORT, 'quarantine unavailable'); END""")
    third = await redelivery(3)
    try:
        await receive(db, third, isolate_mismatch=True)
    except sqlite3.IntegrityError as exc:
        assert str(exc) == "quarantine unavailable"
    else:
        raise AssertionError("expected a failed quarantine write")
    assert not evidence(db) and ticket_status(db, BAD) == "AWAITING_RECEIPT"
    await counts(js, 1, 1)
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("DROP TRIGGER fail_save")
    print("PASS delivery=3 insert rolled back, no evidence, no ACK")

    await interrupt(db, url, "after-quarantine", wrong.seq, 4)
    expected = [(STREAM, wrong.seq, BAD, raw, "WRONG_REFERENCE")]
    assert evidence(db) == expected
    assert ticket_status(db, BAD) == "QUARANTINED" and recovery_status(db, BAD) == "FOUND"
    await counts(js, 1, 1)
    print("PASS delivery=4 SIGKILL after quarantine commit, before ACK; old FOUND held")

    assert await receive(db, await redelivery(5), isolate_mismatch=True) == "QUARANTINED"
    await counts(js, 0, 1)
    assert evidence(db) == expected and ticket_status(db, OTHER) == "AWAITING_RECEIPT"
    msg = await fetch(js)
    assert (msg.metadata.sequence.stream, msg.metadata.num_delivered) == (good.seq, 1)
    assert await receive(db, msg, isolate_mismatch=True) == "STORED"
    await counts(js, 0, 0)
    assert ticket_status(db, BAD) == "QUARANTINED" and ticket_status(db, OTHER) == "FOUND"
    assert audit(db, BAD) == audit(db, OTHER) == (["MATCH"], 0)
    with closing(sqlite3.connect(db)) as store:
        assert store.execute("SELECT inbox_seq FROM expected_reply WHERE ref=?", (BAD,)).fetchone() == (None,)
    print("PASS delivery=5 one quarantine row; seq=2 FOUND, ack_pending=0 pending=0, seq=1 QUARANTINED")

    # A valid reply on its own reference reporting a new waybill is a business conflict.
    conflict = await js.publish(SUBJECT, json.dumps(reply(REF, "B")).encode())
    bind_publication(db, REF, conflict)
    assert await receive(db, await fetch(js), isolate_mismatch=True) == "STORED"
    assert ticket_status(db, REF) == "REVIEW_REQUIRED" and audit(db, REF) == (["MATCH", "CONFLICT"], 1)
    assert evidence(db) == expected and all(read_intent(db, t) == row for t, row in before.items())
    await counts(js, 0, 0)
    print("PASS same reference, different waybill -> REVIEW_REQUIRED, one conflict, all originals unchanged")


async def reject(db, js, case):
    raw = json.dumps(reply(OTHER, "wrong")).encode()
    if case == "missing-parent":
        child_only = reply(OTHER, "child")
        child_only["msgData"]["waybillNoInfoList"][0]["waybillType"] = 2
        raw = json.dumps(child_only).encode()
    elif case == "ambiguous":
        raw = raw[:-1] + b', "success": true}'
    elif case == "ineligible":
        with closing(sqlite3.connect(db)) as store, store:
            store.execute("UPDATE intent SET state='READY' WHERE ref=?", (BAD,))
    ack = await js.publish(SUBJECT, raw)
    bind_publication(db, BAD, ack)
    if case == "different-evidence":
        # Independent negative fixture: do not replace different bytes already on file.
        with closing(sqlite3.connect(db)) as store, store:
            store.execute("""INSERT INTO receipt_quarantine(stream, position, ref, raw, reason)
                             VALUES (?, ?, ?, ?, 'WRONG_REFERENCE')""",
                          (STREAM, ack.seq, BAD, json.dumps(reply(OTHER, "older")).encode()))
    prior = evidence(db)
    assert await receive(db, await fetch(js), isolate_mismatch=True) == "INVALID"
    await counts(js, 1, 0)
    assert evidence(db) == prior
    assert ticket_status(db, BAD) == ("QUARANTINED" if prior else "AWAITING_RECEIPT")
    assert audit(db, BAD) == audit(db, OTHER) == ([], 0)
    print(f"PASS {case}: evidence unchanged, no ACK")


async def run(db, url, case):
    nc = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1)
    try:
        js = nc.jetstream()
        await js.add_stream(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE)
        await js.add_consumer(STREAM, config=ConsumerConfig(
            durable_name=DURABLE, ack_policy=AckPolicy.EXPLICIT, ack_wait=1.5, max_ack_pending=1))
        prepare(db, [BAD, OTHER, REF])
        if case == "recovery":
            await exercise(db, url, js)
        else:
            await reject(db, js, case)
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("usage: python3 -B verify_quarantine.py /path/to/nats-server (no -O)")
    print("nats-py", version("nats-py"), "SQLite", sqlite3.sqlite_version)
    for scenario in ("recovery", "missing-parent", "ambiguous", "ineligible", "different-evidence"):
        with TemporaryDirectory(prefix="carrier-quarantine-") as tmp:
            folder = Path(tmp)
            with broker(sys.argv[1], folder) as endpoint:
                asyncio.run(run(folder / "tickets.db", endpoint, scenario))
        assert not folder.exists()
    print("PASS servers stopped and temporary stores removed")
