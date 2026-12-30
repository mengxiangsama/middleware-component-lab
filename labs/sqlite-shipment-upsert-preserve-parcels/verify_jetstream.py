"""Run only against a new child NATS server on an OS-selected loopback port."""
import asyncio
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import nats
from nats.js.api import ConsumerConfig, StorageType

from contextlib import closing

from verify import SCHEMA, connect, outcome
from verify_callback import REVIEW, deliver_snapshot

STREAM = "SHIPMENTS"
SUBJECT = "shipment.snapshot"


async def process(db, msg, *, omit_ack=False):
    """Only trusted, prevalidated full snapshots in this isolated stream."""
    doc = json.loads(msg.data)
    result = await asyncio.to_thread(deliver_snapshot, db, doc["tracking"],
                                     doc["rev"], doc["status"])
    if result not in ("updated", "stale", "replay"):
        raise RuntimeError(f"manual handling required: {result}")
    if not omit_ack:
        await msg.ack_sync(timeout=2)
    return result


async def exercise(root, port):
    db = root / "shipment.db"
    nc = await nats.connect(f"nats://127.0.0.1:{port}", allow_reconnect=False, connect_timeout=2)
    try:
        js = nc.jetstream()
        await js.add_stream(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE)
        sub = await js.pull_subscribe(SUBJECT, durable="status", stream=STREAM,
                                      config=ConsumerConfig(ack_wait=1, max_ack_pending=1))
        body = json.dumps(dict(tracking="000021", rev=2, status="scanned")).encode()

        async def receive(seq, attempt):
            msg, = await sub.fetch(1, timeout=5)
            assert msg.metadata.sequence.stream == seq
            assert msg.metadata.num_delivered == attempt
            assert msg.data == body
            return msg

        with closing(connect(db)) as writer:
            writer.executescript(SCHEMA + REVIEW)
            before = outcome(db)
            writer.execute("BEGIN IMMEDIATE")
            seq = (await js.publish(SUBJECT, body, stream=STREAM)).seq
            try:
                await process(db, await receive(seq, 1))
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
            else:
                raise AssertionError("expected exhausted retries")
            assert outcome(db) == before
            assert (await sub.consumer_info()).num_ack_pending == 1
            writer.rollback()
        print("busy: accepted v1, ack_pending=1")

        changed = await process(db, await receive(seq, 2), omit_ack=True)
        assert changed == "updated"
        committed = outcome(db)
        assert committed == ((501, "000021", 2, "scanned"), [(101, 2), (102, 5)], 7, [])
        assert (await sub.consumer_info()).num_ack_pending == 1
        print("delivery 2: scanned v2, ack_pending=1")

        replay = await process(db, await receive(seq, 3))
        assert replay == "replay" and outcome(db) == committed
        info = await sub.consumer_info()
        assert (info.num_pending, info.num_ack_pending) == (0, 0)
        assert info.ack_floor.stream_seq == seq
        assert (await js.stream_info(STREAM)).state.messages == 1
        print("delivery 3: replay, parcels=2 units=7 pending=0 ack_pending=0 stream=1")
    finally:
        await nc.close()


def run(binary, scenario=exercise):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        log = root / "server.log"
        with log.open("wb") as out:
            proc = subprocess.Popen([binary, "-js", "-a", "127.0.0.1", "-p", "-1",
                                     "-sd", str(root / "store")], stdout=out, stderr=out)
            try:
                for _ in range(100):
                    text = log.read_text()
                    match = re.search(r"Listening for client connections on 127[.]0[.]0[.]1:([0-9]+)", text)
                    if match and "Server is ready" in text:
                        print("local server pid", proc.pid, "port", match[1])
                        asyncio.run(scenario(root, int(match[1])))
                        break
                    if proc.poll() is not None:
                        raise RuntimeError("isolated NATS exited")
                    time.sleep(0.05)
                else:
                    raise TimeoutError("isolated NATS startup")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    run(sys.argv[1])
