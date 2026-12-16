#!/usr/bin/env python3
"""Recover the publication of one carrier recheck without trusting its payload's ticket."""
import asyncio
from contextlib import closing
from dataclasses import dataclass
from importlib.metadata import version
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType
from nats.js.errors import BadRequestError, NotFoundError

from verify import accept, read_intent
from verify_delivery import (BAD, DURABLE, OTHER, REF, STREAM, SUBJECT, audit, bind_publication,
                             broker, fetch, prepare, receive, reply, ticket_status)


CONTROLS = ("foreign-id", "changed-body", "removed")


@dataclass(frozen=True)
class Publication:
    ref: str
    publication_id: str
    previous: int
    raw: bytes

    def headers(self):
        return {"Nats-Expected-Stream": STREAM,
                "Nats-Expected-Last-Sequence": str(self.previous),
                "X-Carrier-Publication": self.publication_id}


def initialize(db, tickets):
    prepare(db, tickets)
    with closing(sqlite3.connect(db)) as store, store:
        # One fixed stream and subject for this installation. Keep the original bytes.
        store.execute("""CREATE TABLE publication (
            ref TEXT PRIMARY KEY, publication_id TEXT NOT NULL UNIQUE,
            previous INTEGER NOT NULL CHECK(previous >= 0), raw BLOB NOT NULL
        ) STRICT""")


def load(store, ref):
    row = store.execute("""SELECT ref, publication_id, previous, raw
                           FROM publication WHERE ref=?""", (ref,)).fetchone()
    return Publication(*row) if row else None


def remember(db, ref, raw, previous):
    # Call before the first send. Never refresh the expected sequence on a retry.
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("BEGIN IMMEDIATE")
        pending = store.execute("""SELECT 1 FROM expected_reply WHERE ref=? AND stream=?
                                   AND position IS NULL AND inbox_seq IS NULL""", (ref, STREAM)).fetchone()
        if not pending:
            raise ValueError("no open recheck")
        store.execute("""INSERT INTO publication VALUES (?,?,?,?) ON CONFLICT(ref) DO NOTHING""",
                      (ref, uuid4().hex, previous, raw))
        plan = load(store, ref)
        if plan.raw != raw:
            raise ValueError("changed recheck body")
        return plan


def attach(db, plan):
    # Network I/O is over. Check the original plan again under SQLite's write lock.
    slot = plan.previous + 1
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("BEGIN IMMEDIATE")
        if load(store, plan.ref) != plan:
            return "HOLD"
        current = store.execute("SELECT position FROM expected_reply WHERE ref=? AND stream=?",
                                (plan.ref, STREAM)).fetchone()
        if current == (slot,):
            return "REPLAY"
        if current != (None,) or store.execute(
                "SELECT 1 FROM expected_reply WHERE stream=? AND position=?", (STREAM, slot)).fetchone():
            return "HOLD"
        changed = store.execute("""UPDATE expected_reply SET position=? WHERE ref=?
                                  AND stream=? AND position IS NULL AND inbox_seq IS NULL""",
                                (slot, plan.ref, STREAM))
        return "BOUND" if changed.rowcount == 1 else "HOLD"


async def recover_binding(db, js, ref):
    with closing(sqlite3.connect(db)) as store:
        plan = load(store, ref)
    if plan is None:
        return "HOLD"
    slot = plan.previous + 1
    try:
        message = await js.get_msg(STREAM, seq=slot)
    except NotFoundError:
        return "HOLD"
    # get_msg(stream, seq=...) asks for that exact position, never the latest by subject.
    if (message.seq != slot or message.subject != SUBJECT or message.data != plan.raw
            or any((message.headers or {}).get(k) != v for k, v in plan.headers().items())):
        return "HOLD"
    return await asyncio.to_thread(attach, db, plan)


def wire(ref, number):
    return json.dumps(reply(ref, number)).encode()


def position(db, ref):
    with closing(sqlite3.connect(db)) as store:
        return store.execute("SELECT position FROM expected_reply WHERE ref=?", (ref,)).fetchone()[0]


async def send_without_confirmation(db, url):
    initialize(db, [REF, OTHER, BAD, *CONTROLS])
    for ref in (REF, OTHER, BAD):
        assert accept(db, ref, reply(ref, "A-" + ref))
    nc = await nats.connect(url, allow_reconnect=False)
    try:
        js = nc.jetstream()
        await js.add_stream(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE)
        await js.add_consumer(STREAM, config=ConsumerConfig(
            durable_name=DURABLE, ack_policy=AckPolicy.EXPLICIT, ack_wait=1.5, max_ack_pending=1))
        previous = (await js.stream_info(STREAM)).state.last_seq
        plan = remember(db, REF, wire(REF, "B"), previous)
        assert await recover_binding(db, js, REF) == "HOLD"  # Nothing at that position yet.
        # Real send, but deliberately no subscription on the reply inbox. Flush is not a PubAck.
        await nc.publish(SUBJECT, plan.raw, reply=nc.new_inbox(), headers=plan.headers())
        await nc.flush()
        early = await fetch(js)
        assert early.metadata.sequence.stream == 1 and await receive(db, early) == "UNBOUND"
        assert position(db, REF) is None and ticket_status(db, REF) == "AWAITING_RECEIPT"
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1

        # Another ticket advances the stream. Its PubAck belongs exclusively to that ticket.
        ack = await js.publish(SUBJECT, wire(OTHER, "A-" + OTHER))
        assert ack.seq == 2
        bind_publication(db, OTHER, ack)
        assert remember(db, REF, plan.raw, ack.seq) == plan
        try:
            remember(db, REF, wire(REF, "C"), ack.seq)
        except ValueError as exc:
            assert str(exc) == "changed recheck body"
        else:
            raise AssertionError("overwrote the original message")
        print("PASS PubAck unread: seq=1 UNBOUND, pending=1, other ticket at seq=2")
    finally:
        await nc.close()


async def reject_stale_send(js, plan):
    try:
        await js.publish(SUBJECT, plan.raw, headers=plan.headers())
    except BadRequestError as exc:
        assert exc.err_code == 10071  # Wrong last sequence.
    else:
        raise AssertionError("stale publication was accepted")


async def after_restart(db, js):
    with closing(sqlite3.connect(db)) as store:
        plan = load(store, REF)
    original = read_intent(db, REF)
    assert (plan.previous, position(db, REF), position(db, OTHER)) == (0, None, 2)
    await reject_stale_send(js, plan)
    state = (await js.stream_info(STREAM)).state
    assert (state.messages, state.last_seq) == (2, 2)

    with closing(sqlite3.connect(db)) as store, store:
        store.execute("""CREATE TRIGGER fail_binding BEFORE UPDATE OF position ON expected_reply
                         BEGIN SELECT RAISE(ABORT, 'binding unavailable'); END""")
    try:
        await recover_binding(db, js, REF)
    except sqlite3.IntegrityError as exc:
        assert str(exc) == "binding unavailable"
    else:
        raise AssertionError("binding failure not propagated")
    assert position(db, REF) is None and ticket_status(db, REF) == "AWAITING_RECEIPT"
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("DROP TRIGGER fail_binding")
    results = await asyncio.gather(recover_binding(db, js, REF), recover_binding(db, js, REF))
    assert sorted(results) == ["BOUND", "REPLAY"]
    assert position(db, REF) == 1 and position(db, OTHER) == 2
    assert ticket_status(db, REF) == "AWAITING_RECEIPT" and audit(db, REF) == (["MATCH"], 0)
    print("PASS restart: retry rejected 10071, 2 messages; ABORT then BOUND + REPLAY at 1, still held")

    msg = await fetch(js)
    assert msg.metadata.sequence.stream == 1 and msg.metadata.num_delivered == 2
    assert await receive(db, msg) == "STORED"
    assert ticket_status(db, REF) == "REVIEW_REQUIRED" and audit(db, REF) == (["MATCH", "CONFLICT"], 1)
    assert read_intent(db, REF) == original and await recover_binding(db, js, REF) == "REPLAY"
    other = await fetch(js)
    assert other.metadata.sequence.stream == 2 and await receive(db, other) == "STORED"
    assert ticket_status(db, OTHER) == "FOUND" and audit(db, OTHER) == (["MATCH"], 0)
    info = await js.consumer_info(STREAM, DURABLE)
    assert (info.num_ack_pending, info.num_pending) == (0, 0)
    print("PASS delivery=2: A unchanged, one B conflict, REVIEW_REQUIRED; other FOUND, pending=0/0")


async def misrouted(db, nc, js):
    # The reply to BAD actually names OTHER. Bind by the prepared publication, then isolate.
    last = (await js.stream_info(STREAM)).state.last_seq
    plan = remember(db, BAD, wire(OTHER, "wrong"), last)
    await nc.publish(SUBJECT, plan.raw, reply=nc.new_inbox(), headers=plan.headers())
    await nc.flush()
    msg = await fetch(js)
    assert msg.metadata.sequence.stream == last + 1
    assert await recover_binding(db, js, BAD) == "BOUND"
    assert position(db, BAD) == 3 and position(db, OTHER) == 2
    assert await receive(db, msg, isolate_mismatch=True) == "QUARANTINED"
    assert ticket_status(db, BAD) == "QUARANTINED" and ticket_status(db, OTHER) == "FOUND"
    assert audit(db, BAD) == audit(db, OTHER) == (["MATCH"], 0)
    assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
    print("PASS seq=3: bound to original request, wrong reference QUARANTINED, other still FOUND")


async def counterexamples(db, js):
    for ref in CONTROLS:
        last = (await js.stream_info(STREAM)).state.last_seq
        plan = remember(db, ref, wire(ref, "X"), last)
        headers, body = plan.headers(), plan.raw
        if ref == "foreign-id":
            headers["X-Carrier-Publication"] = uuid4().hex
        if ref == "changed-body":
            body = wire(ref, "Y")
        ack = await js.publish(SUBJECT, body, headers=headers)
        assert ack.seq == last + 1
        if ref == "removed":
            assert await js.delete_msg(STREAM, ack.seq)
        else:
            await reject_stale_send(js, plan)
        assert await recover_binding(db, js, ref) == "HOLD"
        assert position(db, ref) is None and ticket_status(db, ref) == "AWAITING_RECEIPT"
        assert audit(db, ref) == ([], 0)
        print(f"PASS {ref}: HOLD, no binding or receipt")


async def check(db, url):
    nc = await nats.connect(url, allow_reconnect=False)
    try:
        js = nc.jetstream()
        await after_restart(db, js)
        await misrouted(db, nc, js)
        await counterexamples(db, js)
        assert ticket_status(db, REF) == "REVIEW_REQUIRED" and audit(db, REF) == (["MATCH", "CONFLICT"], 1)
        assert ticket_status(db, OTHER) == "FOUND" and ticket_status(db, BAD) == "QUARANTINED"
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("run without -O and pass the local nats-server executable")
    print("nats-py", version("nats-py"), "SQLite", sqlite3.sqlite_version)
    with TemporaryDirectory(prefix="carrier-puback-") as tmp:
        folder = Path(tmp)
        database = folder / "rechecks.db"
        with broker(sys.argv[1], folder) as endpoint:
            asyncio.run(send_without_confirmation(database, endpoint))
        with broker(sys.argv[1], folder) as endpoint:
            asyncio.run(check(database, endpoint))
    print("PASS servers stopped and temporary stores removed")
