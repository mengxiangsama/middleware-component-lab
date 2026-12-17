#!/usr/bin/env python3
"""Real bound JetStream receipts. A review record is never a valid waybill."""
import asyncio
from contextlib import closing
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from urllib.parse import urlsplit
from uuid import uuid4

import nats

from generation import Archive, prepare_generation, recover_generation, save_plan
from intake_generation import initialize_inbox, receive, store_receipt
from verify_delivery import broker, reply
from verify_intake_generation import fetch, inbox, provision


FIRST, SECOND = "parcel-a", "parcel-b"
MISSING = json.dumps({"success": True, "msgData": {"orderId": FIRST}}).encode()
GOOD = json.dumps(reply(SECOND, "B-42")).encode()
DUPLICATE = b'{"success":true,"msgData":{"orderId":"x","orderId":"y"}}'


def rows(db, statement, args=()):
    with closing(sqlite3.connect(db)) as conn, conn:
        return conn.execute(statement, args).fetchall()


def review(db):
    return rows(db, """SELECT ref,stream,seq,body,reason,first_seen_utc
                       FROM qualified_quarantine ORDER BY ref""")


async def pending(js, stream, floor, outstanding, waiting):
    info = await js.consumer_info(stream, "intake")
    assert (info.ack_floor.stream_seq, info.num_ack_pending, info.num_pending) == (
        floor, outstanding, waiting)


async def publish(db, archive, address, ref, raw, *, bind=True, second_owner=None):
    _, stream, subject = address
    pub = uuid4().hex
    await save_plan(db, archive, ref, stream, subject, pub, raw)
    if second_owner:
        await save_plan(db, archive, second_owner, stream, subject, pub, raw)
    ack = await archive.js.publish(subject, raw, headers={"X-Carrier-Publication": pub})
    if bind:
        assert await recover_generation(db, archive, ref) == "BOUND"
    return ack.seq


async def exit_before_ack(db, url):
    parsed = urlsplit(url)
    if not parsed.port or url != f"nats://127.0.0.1:{parsed.port}":
        raise ValueError("only a local test server is allowed")
    nc = await nats.connect(url, allow_reconnect=False)
    try:
        (stream,), = rows(db, "SELECT stream FROM recovery_plan WHERE ref=?", (FIRST,))
        msg = await fetch(nc.jetstream(), stream)
        assert msg.metadata.sequence.stream == 1 and msg.metadata.num_delivered == 4
        await receive(db, None, msg, isolate_malformed=True, after_commit=lambda: os._exit(73))
        raise AssertionError("worker did not exit at the expected point")
    finally:
        await nc.close()


async def block_and_recover(db, url, archive):
    js = archive.js
    address = await provision(js)
    gen, stream, _ = address
    assert await publish(db, archive, address, FIRST, MISSING, bind=False) == 1
    assert await publish(db, archive, address, SECOND, GOOD) == 2
    msg = await fetch(js, stream)
    assert await receive(db, None, msg, isolate_malformed=True) == "HOLD_UNBOUND"
    assert await recover_generation(db, archive, FIRST) == "BOUND"
    retry = await fetch(js, stream)
    assert retry.metadata.num_delivered == 2
    assert await receive(db, None, retry) == "HOLD_CONTENT"
    assert not inbox(db) and not review(db)
    await pending(js, stream, 0, 1, 1)
    print("PASS unbound then default hold: ACK floor=0, outstanding=1, waiting=1")

    rows(db, """CREATE TRIGGER abort_review AFTER INSERT ON qualified_receipt
                WHEN NEW.reason IS NOT NULL
                BEGIN SELECT RAISE(ABORT,'review unavailable'); END""")
    try:
        await receive(db, None, await fetch(js, stream), isolate_malformed=True)
    except sqlite3.IntegrityError as exc:
        assert str(exc) == "review unavailable"
    else:
        raise AssertionError("expected the review write to fail")
    assert not inbox(db) and not review(db)
    await pending(js, stream, 0, 1, 1)
    rows(db, "DROP TRIGGER abort_review")
    print("PASS review write aborted: no receipt, no quarantine, no ACK")

    child = await asyncio.create_subprocess_exec(
        sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(db), url)
    try:
        assert await asyncio.wait_for(child.wait(), 10) == 73
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()
    saved = review(db)
    assert len(saved) == 1 and saved[0][:-1] == (FIRST, stream, 1, MISSING, "MISSING_PARENT")
    assert not inbox(db)
    await pending(js, stream, 0, 1, 1)
    again = await fetch(js, stream)
    assert again.metadata.num_delivered == 5 and again.metadata.sequence.stream == 1
    assert await receive(db, None, again, isolate_malformed=True) == "QUARANTINE_REPLAY"
    await pending(js, stream, 1, 0, 1)
    assert review(db) == saved and not inbox(db)
    print("PASS exit after commit: delivery=5, one unchanged MISSING_PARENT, ACK floor=1")

    good = await fetch(js, stream)
    assert (good.metadata.sequence.stream, good.metadata.num_delivered) == (2, 1)
    assert await receive(db, None, good, isolate_malformed=True) == "STORED"
    await pending(js, stream, 2, 0, 0)
    assert inbox(db) == [(SECOND, stream, gen, 2, GOOD)] and review(db) == saved
    assert rows(db, """SELECT ref,seq,COALESCE(reason,'INBOX')
                        FROM qualified_receipt ORDER BY seq""") == [
        (FIRST, 1, "MISSING_PARENT"), (SECOND, 2, "INBOX")]
    print("PASS ACK floor=2, outstanding=0, waiting=0: A held, only B in inbox")


async def competing_writers(db, archive):
    address = await provision(archive.js)
    ref, stream = "duplicate", address[1]
    assert await publish(db, archive, address, ref, DUPLICATE) == 1
    msg = await fetch(archive.js, stream)
    gate = Barrier(2, timeout=4)

    def attempt():
        gate.wait()
        return store_receipt(db, None, msg, isolate_malformed=True)

    results = await asyncio.gather(asyncio.to_thread(attempt), asyncio.to_thread(attempt))
    assert sorted(results) == ["QUARANTINED", "QUARANTINE_REPLAY"]
    assert rows(db, "SELECT body,reason FROM qualified_quarantine WHERE ref=?", (ref,)) == [
        (DUPLICATE, "UNREADABLE_JSON")]
    await pending(archive.js, stream, 0, 1, 0)
    retry = await fetch(archive.js, stream)
    assert retry.metadata.num_delivered == 2
    assert await receive(db, None, retry, isolate_malformed=True) == "QUARANTINE_REPLAY"
    await pending(archive.js, stream, 1, 0, 0)
    print("PASS duplicate field: two writers, one review row, redelivery acknowledged")


async def boundaries(db, archive):
    js = archive.js
    child = reply("children", "child")
    child["msgData"]["waybillNoInfoList"][0]["waybillType"] = "2"
    empty = reply("empty", "unused")
    empty["msgData"]["waybillNoInfoList"] = []
    for ref, raw, reason in [
        ("empty", json.dumps(empty).encode(), "MISSING_PARENT"),
        ("children", json.dumps(child).encode(), "MISSING_PARENT"),
        ("broken", b'{"success":true,', "UNREADABLE_JSON"),
    ]:
        address = await provision(js)
        assert await publish(db, archive, address, ref, raw) == 1
        assert await receive(db, None, await fetch(js, address[1]),
                             isolate_malformed=True) == "QUARANTINED"
        assert rows(db, "SELECT body,reason FROM qualified_quarantine WHERE ref=?", (ref,)) == [
            (raw, reason)]
        await pending(js, address[1], 1, 0, 0)
    print("PASS empty list, child only and truncated JSON: raw bytes kept for review")

    # Two plans can target the same next position, but only one publication ID won.
    address = await provision(js)
    _, stream, subject = address
    await save_plan(db, archive, "loser", stream, subject, "unused-id", DUPLICATE)
    assert await publish(db, archive, address, "winner", DUPLICATE) == 1
    assert await recover_generation(db, archive, "loser") == "HOLD"
    assert await receive(db, None, await fetch(js, stream), isolate_malformed=True) == "QUARANTINED"
    assert rows(db, "SELECT ref FROM qualified_receipt WHERE stream=?", (stream,)) == [("winner",)]
    await pending(js, stream, 1, 0, 0)
    print("PASS different publication IDs: only the winning position owner recorded")

    for case, raw, expected in [
        ("wrong-ref", GOOD, "HOLD_CONTENT"),
        ("failure", b'{"success":false}', "HOLD_CONTENT"),
        ("empty-number", json.dumps(reply("empty-number", " ")).encode(), "HOLD_CONTENT"),
        ("two-owners", DUPLICATE, "HOLD_CONFLICT"),
        ("new-stream", DUPLICATE, "HOLD_ORIGIN"),
        ("different-body", DUPLICATE, "HOLD_CONTENT"),
        ("different-id", DUPLICATE, "HOLD_CONTENT"),
        ("prior-evidence", DUPLICATE, "HOLD_CONFLICT"),
    ]:
        address = await provision(js)
        stream = address[1]
        other = "another" if case == "two-owners" else None
        assert await publish(db, archive, address, case, raw, second_owner=other) == 1
        if other:
            # The identical plan can still bind later. Do not ACK the first owner early.
            before = review(db), inbox(db)
            early = await receive(db, None, await fetch(js, stream), isolate_malformed=True)
            assert early == "HOLD_CONFLICT", early
            await pending(js, stream, 0, 1, 0)
            assert (review(db), inbox(db)) == before
            assert await recover_generation(db, archive, other) == "BOUND"
            print("PASS identical second plan held even before the second binding")
        if case == "new-stream":
            _, stream, subject = await provision(js)
            (pub,), = rows(db, "SELECT publication FROM recovery_plan WHERE ref=?", (case,))
            assert (await js.publish(subject, raw, headers={"X-Carrier-Publication": pub})).seq == 1
        # Simulate conflicting local evidence, without changing the actual broker delivery.
        elif case == "different-body":
            rows(db, "UPDATE recovery_plan SET body=? WHERE ref=?", (b"other", case))
        elif case == "different-id":
            rows(db, "UPDATE recovery_plan SET publication='other' WHERE ref=?", (case,))
        elif case == "prior-evidence":
            rows(db, """INSERT INTO qualified_receipt
                (ref,stream,generation,created,subject,seq,publication,body,reason)
                SELECT ref,stream,generation,created,subject,seq,publication,?,'UNREADABLE_JSON'
                FROM recovery_plan WHERE ref=?""", (b"older", case))
        before = review(db), inbox(db)
        result = await receive(db, case, await fetch(js, stream), isolate_malformed=True)
        assert result == expected and (review(db), inbox(db)) == before, case
        await pending(js, stream, 0, 1, 0)
    print("PASS eight holds: wrong ref, failure, blank number, two owners, new stream, body, ID, old evidence")


async def run(db, url):
    prepare_generation(db)
    initialize_inbox(db)
    nc = await nats.connect(url, allow_reconnect=False)
    try:
        archive = Archive(nc)
        await block_and_recover(db, url, archive)
        await competing_writers(db, archive)
        await boundaries(db, archive)
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        asyncio.run(exit_before_ack(sys.argv[2], sys.argv[3]))
    elif len(sys.argv) == 2:
        print("nats-py", version("nats-py"), "SQLite", sqlite3.sqlite_version)
        with TemporaryDirectory(prefix="carrier-review-") as directory:
            root = Path(directory)
            with broker(sys.argv[1], root) as url:
                asyncio.run(run(root / "receipts.db", url))
        assert not root.exists()
        print("PASS server stopped and temporary store removed")
    else:
        raise SystemExit("usage: python3 -B verify_malformed.py /path/to/nats-server")
