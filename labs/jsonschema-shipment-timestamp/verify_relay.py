"""Run only against a new child NATS server on an OS-selected loopback port."""
import asyncio
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import nats
from nats.js.api import ConsumerConfig, StorageType

from receipts import Conflict, SCHEMA, record
from relay import REPORT, STREAM, SUBJECT, confirm, count_once, publish
from verify import valid
from verify_receipts import connect


async def exercise(root, port):
    source, report = root / "scan.db", root / "report.db"
    nc = await nats.connect(f"nats://127.0.0.1:{port}", allow_reconnect=False, connect_timeout=2)
    try:
        js = nc.jetstream()
        await js.add_stream(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE)
        sub = await js.pull_subscribe(SUBJECT, durable="audit", stream=STREAM,
                                      config=ConsumerConfig(ack_wait=1, max_ack_pending=1))
        with connect(source) as db:
            db.executescript(SCHEMA)
            for event in ("001", "002"):
                assert record(db, "east", event, json.dumps(valid)) == "stored"
            assert await publish(db, js) == ("east", "001")
            # Skip local confirmation after PubAck. The sender must retry the same key.
        with connect(source) as db:
            assert db.execute("SELECT count(*) FROM outbox").fetchone() == (2,)
            for event in ("001", "002"):
                key = await publish(db, js)
                assert key == ("east", event)
                confirm(db, key)
            assert await publish(db, js) is None
            assert db.execute("SELECT count(*) FROM scan").fetchone() == (2,)
        assert (await js.stream_info(STREAM)).state.messages == 3
        print("PubAck before local confirm: stored=2 stream=3 pending=0")

        first, = await sub.fetch(1, timeout=4)
        with connect(report) as db:
            db.executescript(REPORT)
            assert count_once(db, first.data)
        # No ACK after a successful database commit. Wait for real broker redelivery.
        again, = await sub.fetch(1, timeout=5)
        assert again.metadata.sequence.stream == first.metadata.sequence.stream
        assert again.metadata.num_delivered == 2
        with connect(report) as db:
            assert not count_once(db, again.data)
            await again.ack_sync()
            for expected in (False, True):
                msg, = await sub.fetch(1, timeout=4)
                assert count_once(db, msg.data) is expected
                await msg.ack_sync()
            altered = dict(json.loads(first.data), tracking="000022")
            try:
                count_once(db, json.dumps(altered).encode())
            except Conflict:
                assert not db.in_transaction
            else:
                raise AssertionError("conflict accepted")
            assert db.execute("SELECT source,event_id,tracking FROM counted ORDER BY event_id").fetchall() == [
                ("east", "001", "000021"), ("east", "002", "000021")]
        state = await js.consumer_info(STREAM, "audit")
        assert state.num_ack_pending == state.num_pending == 0
        print("deliveries=4 counted=2 conflict rejected; unacked=0")
    finally:
        await nc.close()


def run(binary):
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
                        asyncio.run(exercise(root, int(match[1])))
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
