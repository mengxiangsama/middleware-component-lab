#!/usr/bin/env python3
"""One outstanding recheck per leg. Real JetStream redelivery, SQLite WAL and worker deaths."""
import asyncio
from contextlib import closing, contextmanager
from importlib.metadata import version
import json
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType

from verify import (accept, canonical_receipt, create_schema, read_intent,
                    recovery_status, resume, stage_receipt)


STREAM, SUBJECT, DURABLE = "RECEIPTS", "carrier.recheck", "intake"
REF, OTHER, BAD = "leg-1", "leg-2", "leg-3"


def prepare(db, refs):
    with closing(sqlite3.connect(db)) as store, store:
        assert store.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        create_schema(store)
        # Fixed scope: one additional query per ticket, declared before any reply can arrive.
        store.execute("""CREATE TABLE expected_reply (
            ref TEXT PRIMARY KEY, stream TEXT NOT NULL, position INTEGER, inbox_seq INTEGER,
            UNIQUE(stream, position), CHECK(position IS NULL OR position > 0)
        ) STRICT""")
        store.execute("""CREATE TABLE receipt_quarantine (
            stream TEXT NOT NULL, position INTEGER NOT NULL CHECK(position > 0),
            ref TEXT NOT NULL UNIQUE, raw BLOB NOT NULL,
            reason TEXT NOT NULL CHECK(reason='WRONG_REFERENCE'),
            first_seen_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(stream, position)
        ) STRICT""")
        for leg, ref in enumerate(refs, 1):
            store.execute("INSERT INTO intent VALUES (?, 'sale', ?, 'UNKNOWN', NULL)", (ref, leg))
            store.execute("INSERT INTO expected_reply(ref, stream) VALUES (?, ?)", (ref, STREAM))


def bind_publication(db, ref, ack):
    # Associate this original query with its publish confirmation, never with a payload claim.
    with closing(sqlite3.connect(db)) as store, store:
        changed = store.execute("""UPDATE expected_reply SET position=?
            WHERE ref=? AND stream=? AND position IS NULL""", (ack.seq, ref, ack.stream))
        if changed.rowcount != 1:
            raise ValueError("missing expectation or already bound")


def ticket_status(db, ref):
    # A sealed expectation can only advance. A missing entry or broken link also holds the leg.
    with closing(sqlite3.connect(db)) as store:
        if store.execute("SELECT 1 FROM receipt_quarantine WHERE ref=?", (ref,)).fetchone():
            return "QUARANTINED"
        received = store.execute("""SELECT 1 FROM expected_reply e JOIN receipt_inbox i
            ON i.seq=e.inbox_seq AND i.ref=e.ref
            WHERE e.ref=? AND e.stream=? AND e.position IS NOT NULL""", (ref, STREAM)).fetchone()
    return resume(db, ref) if received else "AWAITING_RECEIPT"


async def pause(at, point, msg):
    if at == point:
        meta = msg.metadata
        print(point, meta.sequence.stream, meta.num_delivered, flush=True)
        await asyncio.sleep(15)
        raise RuntimeError("parent failed to stop test worker")


def unique_fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("ambiguous receipt")
        result[name] = value
    return result


def quarantine(db, key, ref, raw):
    # One immutable publication per leg. Recheck the trusted binding under the write lock.
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("BEGIN IMMEDIATE")
        eligible = store.execute("""SELECT 1 FROM expected_reply e JOIN intent i ON i.ref=e.ref
            WHERE e.stream=? AND e.position=? AND e.ref=? AND e.inbox_seq IS NULL
            AND i.state IN ('UNKNOWN', 'WAYBILL_CREATED')""", (*key, ref)).fetchone()
        if not eligible:
            return False
        store.execute("""INSERT INTO receipt_quarantine(stream, position, ref, raw, reason)
            VALUES (?, ?, ?, ?, 'WRONG_REFERENCE') ON CONFLICT(stream, position) DO NOTHING""",
                      (*key, ref, raw))
        saved = store.execute("""SELECT ref, raw, reason FROM receipt_quarantine
            WHERE stream=? AND position=?""", key).fetchone()
        return saved == (ref, raw, "WRONG_REFERENCE")


async def receive(db, msg, stop=None, *, isolate_mismatch=False):
    meta = msg.metadata
    if meta.stream != STREAM or msg.subject != SUBJECT:
        return "UNBOUND"
    key = (meta.stream, meta.sequence.stream)
    with closing(sqlite3.connect(db)) as store:
        expected = store.execute("""SELECT e.ref, q.ref, q.raw FROM expected_reply e
            LEFT JOIN receipt_quarantine q ON q.stream=e.stream AND q.position=e.position
            WHERE e.stream=? AND e.position=?""", key).fetchone()
    if expected is None:
        return "UNBOUND"
    ref, held_ref, held_raw = expected
    if held_ref is not None and (held_ref != ref or held_raw != msg.data):
        return "INVALID"
    await pause(stop, "before-stage", msg)
    try:
        body = json.loads(msg.data, object_pairs_hook=unique_fields)
    except ValueError:
        return "INVALID"
    if not isinstance(body, dict):
        return "INVALID"
    data = body.get("msgData")
    claimed = data.get("orderId") if isinstance(data, dict) else None
    if claimed != ref:
        # A transient failure or an incomplete reply must never be classified by a failed insert.
        if (not isolate_mismatch or not isinstance(claimed, str) or not claimed.strip()
                or canonical_receipt(claimed, body) is None
                or not quarantine(db, key, ref, msg.data)):
            return "INVALID"
        await pause(stop, "after-quarantine", msg)
        await msg.ack_sync(timeout=3)
        return "QUARANTINED"
    if held_ref is not None:
        return "INVALID"
    seq = stage_receipt(db, ref, body)
    if seq is None:
        return "INVALID"
    await pause(stop, "after-stage", msg)
    # A crash between these commits is safe: replay finds the same canonical inbox row.
    with closing(sqlite3.connect(db)) as store, store:
        changed = store.execute("""UPDATE expected_reply SET inbox_seq=?
            WHERE ref=? AND stream=? AND position=? AND (inbox_seq IS NULL OR inbox_seq=?)""",
                                (seq, ref, *key, seq))
        if changed.rowcount != 1:
            raise RuntimeError("changed receipt binding")
    await pause(stop, "before-ack", msg)
    await msg.ack_sync(timeout=3)
    return "STORED"


async def fetch(js):
    sub = await js.pull_subscribe_bind(consumer=DURABLE, stream=STREAM)
    try:
        msg, = await sub.fetch(1, timeout=6)
        return msg
    finally:
        await sub.unsubscribe()


async def worker(db, url, point):
    parsed = urlsplit(url)
    if not parsed.port or url != f"nats://127.0.0.1:{parsed.port}":
        raise ValueError("only the local test server is allowed")
    nc = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1)
    try:
        await receive(db, await fetch(nc.jetstream()), point,
                      isolate_mismatch=(point == "after-quarantine"))
        raise RuntimeError("did not reach fault point")
    finally:
        await nc.close()


async def interrupt(db, url, point, position, attempt):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(db), url, point,
        stdout=asyncio.subprocess.PIPE)
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=10)
        assert line.decode().split() == [point, str(position), str(attempt)], line
        assert proc.returncode is None
    finally:
        if proc.returncode is None:
            proc.kill()
        await asyncio.wait_for(proc.wait(), timeout=4)
    assert proc.returncode == -signal.SIGKILL


@contextmanager
def broker(executable, folder):
    # Let the OS allocate a free port. Read the address only from this child's private file.
    cmd = [executable, "-a", "127.0.0.1", "-p", "-1", "-js", "-sd", str(folder / "store"),
           "--ports_file_dir", str(folder)]
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        try:
            ports = folder / f"{Path(executable).name}_{child.pid}.ports"
            for _ in range(200):
                if child.poll() is not None:
                    raise RuntimeError("local NATS did not start")
                if ports.exists():
                    try:
                        url, = json.loads(ports.read_text())["nats"]
                        break
                    except json.JSONDecodeError:
                        pass
                time.sleep(.025)
            else:
                raise TimeoutError("waiting for local NATS port")
            assert url == f"nats://127.0.0.1:{urlsplit(url).port}"
            yield url
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=3)


def reply(ref, number):
    return {"success": True, "msgData": {"orderId": ref, "waybillNoInfoList": [
        {"waybillType": 1, "waybillNo": number}]}}


def audit(db, ref):
    with closing(sqlite3.connect(db)) as store:
        outcomes = store.execute("SELECT outcome FROM receipt_inbox WHERE ref=? ORDER BY seq",
                                 (ref,)).fetchall()
        conflicts = store.execute("SELECT count(*) FROM receipt_conflict WHERE ref=?",
                                  (ref,)).fetchone()[0]
    return [x[0] for x in outcomes], conflicts


async def first_delivery(db, url):
    nc = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1)
    try:
        js = nc.jetstream()
        await js.add_stream(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE)
        await js.add_consumer(STREAM, config=ConsumerConfig(
            durable_name=DURABLE, ack_policy=AckPolicy.EXPLICIT, ack_wait=1.5, max_ack_pending=1))
        ref, other, bad = REF, OTHER, BAD
        prepare(db, [ref, other, bad])
        for ticket in (ref, other, bad):
            assert accept(db, ticket, reply(ticket, "A-" + ticket))
            assert recovery_status(db, ticket) == "FOUND"
            assert ticket_status(db, ticket) == "AWAITING_RECEIPT"
        original = read_intent(db, ref)
        ack = await js.publish(SUBJECT, json.dumps(reply(ref, "B")).encode())
        assert ack.stream == STREAM and ack.seq == 1
        assert ticket_status(db, ref) == "AWAITING_RECEIPT"
        bind_publication(db, ref, ack)

        await interrupt(db, url, "before-stage", ack.seq, 1)
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1
        assert audit(db, ref) == (["MATCH"], 0)
        assert recovery_status(db, ref) == "FOUND" and ticket_status(db, ref) == "AWAITING_RECEIPT"
        print("PASS seq=1 delivery=1 killed before inbox: old FOUND, held AWAITING_RECEIPT")

        return ack, original
    finally:
        await nc.close()


async def recover(db, url, ack, original):
    ref, other, bad = REF, OTHER, BAD
    nc = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1)
    try:
        js = nc.jetstream()
        # No add_stream, consumer recreation or second publish of B on restart.
        assert (await js.stream_info(STREAM)).state.messages == 1
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1
        assert ticket_status(db, ref) == "AWAITING_RECEIPT"
        print("PASS server restart: file stream has 1 message, durable consumer still owes 1 ACK")
        await interrupt(db, url, "after-stage", ack.seq, 2)
        assert audit(db, ref) == (["MATCH", None], 0)
        assert ticket_status(db, ref) == "AWAITING_RECEIPT"
        print("PASS delivery=2 killed after inbox: one pending B, missing link holds ticket")

        await interrupt(db, url, "before-ack", ack.seq, 3)
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1
        assert audit(db, ref) == (["MATCH", None], 0)
        assert ticket_status(db, ref) == "REVIEW_REQUIRED"
        print("PASS delivery=3 killed after link: SQLite recovery before ACK -> REVIEW_REQUIRED")

        msg = await fetch(js)
        assert msg.metadata.sequence.stream == ack.seq and msg.metadata.num_delivered == 4
        assert await receive(db, msg) == "STORED"
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
        assert ticket_status(db, ref) == "REVIEW_REQUIRED"
        assert audit(db, ref) == (["MATCH", "CONFLICT"], 1)
        assert read_intent(db, ref) == original
        with closing(sqlite3.connect(db)) as store:
            accepted, incoming = store.execute(
                "SELECT accepted, incoming FROM receipt_conflict WHERE ref=?", (ref,)).fetchone()
            assert accepted == original[1] and json.loads(incoming)["parent"] == ["B"]
        print("PASS seq=1 delivery=4 ACK pending=0: A unchanged, B stored once, 1 conflict, review held")

        same = await js.publish(SUBJECT, json.dumps(reply(other, "A-" + other)).encode())
        early = await fetch(js)
        assert await receive(db, early) == "UNBOUND"
        assert ticket_status(db, other) == "AWAITING_RECEIPT"
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1
        bind_publication(db, other, same)
        replay = await fetch(js)
        assert replay.metadata.sequence.stream == same.seq and replay.metadata.num_delivered == 2
        # A local write failure must not consume the broker's copy, even on a matching replay.
        with closing(sqlite3.connect(db)) as store:
            store.execute("""CREATE TRIGGER fail_inbox BEFORE INSERT ON receipt_inbox
                             BEGIN SELECT RAISE(ABORT, 'inbox unavailable'); END""")
        try:
            await receive(db, replay)
        except sqlite3.IntegrityError as exc:
            assert str(exc) == "inbox unavailable"
        else:
            raise AssertionError("injected write failure was not propagated")
        assert ticket_status(db, other) == "AWAITING_RECEIPT"
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1
        with closing(sqlite3.connect(db)) as store:
            store.execute("DROP TRIGGER fail_inbox")
        retry = await fetch(js)
        assert retry.metadata.sequence.stream == same.seq and retry.metadata.num_delivered == 3
        assert await receive(db, retry) == "STORED"
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
        assert ticket_status(db, other) == "FOUND" and audit(db, other) == (["MATCH"], 0)
        assert ticket_status(db, ref) == "REVIEW_REQUIRED"
        print("PASS matching leg: unbound + inbox ABORT held, delivery=3 -> 1 canonical row, FOUND")

        # A delivered receipt still has to agree with the current local intent.
        _, saved = read_intent(db, other)
        changed = json.loads(saved)
        assert changed["parent"] == ["A-" + other]
        changed["parent"] = ["old-label"]
        with closing(sqlite3.connect(db)) as store, store:
            store.execute("UPDATE intent SET waybills=? WHERE ref=?", (json.dumps(changed), other))
        assert ticket_status(db, other) == "REVIEW_REQUIRED"
        assert audit(db, other) == (["MATCH"], 0)
        consumer = await js.consumer_info(STREAM, DURABLE)
        assert consumer.num_ack_pending == consumer.num_pending == 0
        # Test-only restoration of the saved fixture, not automatic dispute resolution.
        with closing(sqlite3.connect(db)) as store, store:
            store.execute("UPDATE intent SET waybills=? WHERE ref=?", (saved, other))
        assert ticket_status(db, other) == "FOUND" and ticket_status(db, ref) == "REVIEW_REQUIRED"
        print("PASS ACK pending=0, waiting=0: changed snapshot held; restore original -> FOUND on that leg only")

        wrong = await js.publish(SUBJECT, json.dumps(reply(other, "wrong")).encode())
        bind_publication(db, bad, wrong)
        invalid = await fetch(js)
        assert invalid.metadata.sequence.stream == wrong.seq
        assert await receive(db, invalid) == "INVALID"
        assert ticket_status(db, bad) == "AWAITING_RECEIPT"
        assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 1
        assert audit(db, bad) == audit(db, other) == (["MATCH"], 0)
        print("PASS wrong reference: no ACK, pending=1, no new row on either leg")
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        asyncio.run(worker(*sys.argv[2:]))
    elif len(sys.argv) == 2:
        with TemporaryDirectory(prefix="carrier-delivery-") as tmp:
            folder = Path(tmp)
            db = folder / "tickets.db"
            print("nats-py", version("nats-py"), "SQLite", sqlite3.sqlite_version)
            with broker(sys.argv[1], folder) as endpoint:
                ack, original = asyncio.run(first_delivery(db, endpoint))
            with broker(sys.argv[1], folder) as endpoint:
                asyncio.run(recover(db, endpoint, ack, original))
        assert not folder.exists()
        print("PASS server stopped and temporary store removed")
    else:
        raise SystemExit("usage: verify_delivery.py /path/to/nats-server")
