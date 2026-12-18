"""SIGKILL before publish, restart, and race independent recovery processes."""
import asyncio
from contextlib import asynccontextmanager, closing
import json
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

import nats
from nats.js.api import StorageType, StreamConfig

from generation import Archive, EPOCH_KEY, read_plan, save_plan
from intake_generation import initialize_inbox, receive
from resume_publication import Result, initialize_outbox, resume
from verify_delivery import broker, reply
from verify_intake_generation import fetch, inbox, provision

REF = "parcel-a"
RAW = json.dumps(reply(REF, "SYNTHETIC-17")).encode()


def plan(db, ref=REF):
    with closing(sqlite3.connect(db)) as conn:
        return read_plan(conn, ref)


async def barrier(stage):
    print(stage, flush=True)
    if await asyncio.to_thread(sys.stdin.readline) != "go\n":
        raise RuntimeError("parent stopped")


class SynchronizedArchive(Archive):
    """Pause after reading the real tail. No replacement replies or artificial errors."""
    paused = False

    async def stream_info(self, name):
        info = await super().stream_info(name)
        if not self.paused:
            self.paused = True
            assert info["state"]["last_seq"] == 0
            await barrier("EMPTY")
        return info


async def worker(db, endpoint, *save):
    address = urlsplit(endpoint)
    if endpoint != f"nats://127.0.0.1:{address.port}":
        raise ValueError("only the local fixture is supported")
    nc = await nats.connect(endpoint, allow_reconnect=False)
    try:
        archive = SynchronizedArchive(nc)
        if save:
            stream, subject = save
            archive = Archive(nc)
            await save_plan(db, archive, REF, stream, subject, uuid4().hex, RAW)
            await barrier("SAVED")
        print(*await resume(db, archive, REF), flush=True)
    finally:
        await nc.close()


@asynccontextmanager
async def child(db, endpoint, *save):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(db), endpoint, *save,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=8)
        assert line.strip() == (b"SAVED" if save else b"EMPTY"), line
        yield proc
    finally:
        if proc.returncode is None:
            proc.kill()
        await asyncio.wait_for(proc.wait(), timeout=4)


async def stop_before_send(db, endpoint):
    initialize_outbox(db)
    initialize_inbox(db)
    nc = await nats.connect(endpoint, allow_reconnect=False)
    try:
        js = nc.jetstream()
        _, stream, subject = await provision(js)
        async with child(db, endpoint, stream, subject) as sender:
            stored = plan(db)
            assert stored[4] == 1 and stored[-2:] == (RAW, 0)
            assert (await js.stream_info(stream)).state.messages == 0
        assert sender.returncode == -signal.SIGKILL
        assert plan(db) == stored and not inbox(db)
        print("PASS sender killed after SQLite commit: plan=1, messages=0, inbox=0")
        return stored
    finally:
        await nc.close()


async def race(db, endpoint, nc, stored):
    js = nc.jetstream()
    stream, generation, _, subject, seq, publication, raw, _ = stored
    assert plan(db) == stored
    try:
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE recovery_plan SET seq=seq+1 WHERE ref=?", (REF,))
    except sqlite3.IntegrityError as exc:
        assert "immutable publication plan" in str(exc)
    else:
        raise AssertionError("the saved slot changed")
    assert plan(db) == stored
    async with child(db, endpoint) as a, child(db, endpoint) as b:
        replies = await asyncio.wait_for(
            asyncio.gather(a.communicate(b"go\n"), b.communicate(b"go\n")), timeout=10)
        assert a.returncode == b.returncode == 0
    results = [out.decode().split() for out, _ in replies]
    assert sorted(x for x, _ in results) == ["RACED", "SENT"], results
    assert sorted(x for _, x in results) == ["BOUND", "REPLAY"], results
    assert plan(db) == (*stored[:-1], 1)
    assert (await js.stream_info(stream)).state.messages == 1
    msg = await fetch(js, stream)
    assert msg.data == raw and msg.subject == subject and msg.metadata.sequence.stream == seq
    assert msg.headers["X-Carrier-Publication"] == publication
    assert msg.headers["Nats-Expected-Last-Sequence"] == "0"
    assert msg.headers["Nats-Expected-Stream"] == stream
    assert not inbox(db) and (await js.consumer_info(stream, "intake")).ack_floor.stream_seq == 0
    print("PASS restart: both workers read tail 0, SENT + RACED (10071), BOUND + REPLAY, one message")
    assert await receive(db, None, msg) == "STORED"
    assert inbox(db) == [(REF, stream, generation, seq, raw)]
    assert (await js.consumer_info(stream, "intake")).ack_floor.stream_seq == 1
    assert await resume(db, Archive(nc), REF) == Result("LOOKUP", "REPLAY")
    assert (await js.stream_info(stream)).state.messages == 1
    print("PASS one receipt committed, ACK floor 0 -> 1, repeat=LOOKUP/REPLAY")


async def rollback(db, archive):
    ref = "parcel-b"
    js = archive.js
    stream, _, _, subject, *_ = plan(db)
    raw = json.dumps(reply(ref, "SYNTHETIC-18")).encode()
    await save_plan(db, archive, ref, stream, subject, uuid4().hex, raw)
    assert plan(db, ref)[4] == 2
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TRIGGER fail_binding BEFORE UPDATE OF bound ON recovery_plan
            BEGIN SELECT RAISE(ABORT, 'binding unavailable'); END""")
    try:
        await resume(db, archive, ref)
    except sqlite3.IntegrityError as exc:
        assert "binding unavailable" in str(exc)
    else:
        raise AssertionError("binding should have rolled back")
    assert not plan(db, ref)[-1] and (await js.stream_info(stream)).state.messages == 2
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("DROP TRIGGER fail_binding")
    assert await resume(db, archive, ref) == Result("LOOKUP", "BOUND")
    assert (await js.stream_info(stream)).state.last_seq == 2
    assert await receive(db, None, await fetch(js, stream)) == "STORED"
    assert len(inbox(db)) == 2 and (await js.consumer_info(stream, "intake")).ack_floor.stream_seq == 2
    assert await resume(db, archive, REF) == Result("LOOKUP", "REPLAY")
    assert (await js.stream_info(stream)).state.last_seq == 2
    print("PASS seq 2 accepted, binding rolled back, lookup bound without seq 3, ACK floor=2")
    print("PASS plan update rejected, earlier ticket still read at seq 1 when tail=2")


async def controls(db, archive):
    js = archive.js
    assert await resume(db, archive, "never-saved") == Result("SKIPPED", "HOLD")
    original = plan(db)
    try:
        await save_plan(db, archive, "duplicate-id", original[0], original[3], original[5], RAW)
    except sqlite3.IntegrityError as exc:
        assert "recovery_plan.publication" in str(exc)
    else:
        raise AssertionError("publication ID reused")
    assert plan(db, "duplicate-id") is None
    for ref in ("occupied", "different-body", "removed", "recreated"):
        generation, stream, subject = await provision(js)
        pub = uuid4().hex
        body = json.dumps(reply(ref, "SYNTHETIC-19")).encode()
        await save_plan(db, archive, ref, stream, subject, pub, body)
        if ref == "recreated":
            await js.delete_stream(stream)
            await js.add_stream(config=StreamConfig(name=stream, subjects=[subject],
                                storage=StorageType.FILE, metadata={EPOCH_KEY: generation}))
            assert (await archive.stream_info(stream))["created"] != plan(db, ref)[2]
        else:
            ack = await js.publish(subject, body + (b" " if ref == "different-body" else b""),
                                   headers={"X-Carrier-Publication": uuid4().hex if ref == "occupied" else pub})
            assert ack.seq == 1
            if ref == "removed":
                assert await js.delete_msg(stream, 1)
        before = (await js.stream_info(stream)).state
        assert before.last_seq == (0 if ref == "recreated" else 1)
        expected = "SKIPPED" if ref == "recreated" else "LOOKUP"
        assert await resume(db, archive, ref) == Result(expected, "HOLD")
        after = (await js.stream_info(stream)).state
        assert (before.last_seq, before.messages) == (after.last_seq, after.messages)
        assert not plan(db, ref)[-1] and len(inbox(db)) == 2
    print("PASS no plan, other publisher, changed bytes, deleted message and recreated stream: HOLD")


async def lost_puback(db, archive):
    # Suppress only publisher acknowledgements on this disposable file stream.
    # This gives an actual client timeout without claiming a network outage.
    js = archive.js
    generation = uuid4().hex
    stream, subject = f"RECEIPTS_{generation}", f"carrier.recheck.{generation}"
    await js.add_stream(config=StreamConfig(
        name=stream, subjects=[subject], storage=StorageType.FILE,
        metadata={EPOCH_KEY: generation}, no_ack=True))
    ref = "no-ack"
    raw = json.dumps(reply(ref, "SYNTHETIC-20")).encode()
    await save_plan(db, archive, ref, stream, subject, uuid4().hex, raw)
    assert await resume(db, archive, ref) == Result("UNKNOWN", "BOUND")
    assert await resume(db, archive, ref) == Result("LOOKUP", "REPLAY")
    assert (await js.stream_info(stream)).state.messages == 1
    assert (await js.get_msg(stream, seq=1)).data == raw
    assert len(inbox(db)) == 2
    print("PASS NoAck: publisher timed out, read-back bound seq 1, repeat kept one, not yet in inbox")


async def competing_tickets(db, archive):
    js = archive.js
    _, stream, subject = await provision(js)
    refs = ("parcel-c", "parcel-d")
    for ref in refs:
        raw = json.dumps(reply(ref, "SYNTHETIC-" + ref)).encode()
        await save_plan(db, archive, ref, stream, subject, uuid4().hex, raw)
        assert plan(db, ref)[4] == 1

    # Both plans exist before either publish. The loser cannot reserve the next slot.
    results = await asyncio.gather(*(resume(db, archive, ref) for ref in refs))
    assert sorted(item.binding for item in results) == ["BOUND", "HOLD"]
    winner, loser = sorted(refs, key=lambda ref: -plan(db, ref)[-1])
    assert (plan(db, winner)[-1], plan(db, loser)[-1]) == (1, 0)
    assert await resume(db, archive, loser) == Result("LOOKUP", "HOLD")
    assert (await js.stream_info(stream)).state.last_seq == 1
    assert await receive(db, None, await fetch(js, stream)) == "STORED"
    records = {row[0]: row[-1] for row in inbox(db)}
    assert records[winner] == plan(db, winner)[-2] and loser not in records
    assert (await js.consumer_info(stream, "intake")).ack_floor.stream_seq == 1
    print("PASS two tickets wanted seq 1: one stored, loser held, no seq 2")


async def recover(db, endpoint, stored):
    nc = await nats.connect(endpoint, allow_reconnect=False)
    try:
        await race(db, endpoint, nc, stored)
        await rollback(db, Archive(nc))
        await controls(db, Archive(nc))
        await lost_puback(db, Archive(nc))
        await competing_tickets(db, Archive(nc))
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__ or sys.platform not in ("darwin", "linux"):
        raise SystemExit("requires assertions and macOS or Linux")
    if sys.argv[1:2] == ["--worker"]:
        asyncio.run(worker(*sys.argv[2:]))
    elif len(sys.argv) == 2:
        with TemporaryDirectory(prefix="carrier-resume-") as tmp:
            root = Path(tmp)
            db = root / "plans.db"
            with broker(sys.argv[1], root) as url:
                saved = asyncio.run(stop_before_send(db, url))
            with broker(sys.argv[1], root) as url:
                asyncio.run(recover(db, url, saved))
        assert not root.exists()
        print("PASS servers stopped and temporary store removed")
    else:
        raise SystemExit("usage: python3 -B verify_resume.py /path/to/nats-server")
