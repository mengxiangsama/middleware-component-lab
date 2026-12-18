"""Check CAS races, ambiguous result recovery and a clean broker restart."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import signal
import sys

import nats
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import KeyValueConfig, StorageType
from nats.js.errors import KeyWrongLastSequenceError

from receipted_progress import initial, record

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "nats-mysql-order-timeout"))
from nats_runtime import start_nats

KEY = "batch-42"
BUCKET = "SHIPMENT_PROGRESS"
PLAN = {k: (n, sha256(k.encode()).hexdigest()) for k, n in (("first", 10), ("A", 2), ("B", 3))}


class FirstReadBarrier:
    def __init__(self):
        self.ready = asyncio.Event()
        self.revisions = []
        self.rejected = 0


class RacingClient:
    def __init__(self, kv, gate):
        self.kv, self.gate, self.first = kv, gate, True

    async def get(self, key):
        entry = await self.kv.get(key)
        if self.first:
            self.first = False
            self.gate.revisions.append(entry.revision)
            if len(self.gate.revisions) == 2:
                self.gate.ready.set()
            await asyncio.wait_for(self.gate.ready.wait(), 4)
        return entry

    async def update(self, *args, **kwargs):
        try:
            return await self.kv.update(*args, **kwargs)
        except KeyWrongLastSequenceError:
            self.gate.rejected += 1
            raise


class MaskedResult:
    def __init__(self, kv):
        self.kv = kv
        self.get = kv.get

    async def update(self, *args, **kwargs):
        await self.kv.update(*args, **kwargs)
        # Real broker committed the update. Simulate the caller not seeing the ACK.
        raise NatsTimeout()


async def first_run(url):
    c1 = await nats.connect(url, connect_timeout=2)
    c2 = await nats.connect(url, connect_timeout=2)
    try:
        a = await c1.jetstream(timeout=3).create_key_value(
            KeyValueConfig(bucket=BUCKET, storage=StorageType.FILE, history=1))
        b = await c2.jetstream(timeout=3).key_value(BUCKET)
        await a.create(KEY, initial(PLAN))
        assert await record(MaskedResult(a), KEY, "first", *PLAN["first"], attempts=1) == ("UNKNOWN", None)
        receipt = await b.get(KEY)
        assert json.loads(receipt.value)["completed"] == 10
        assert await record(b, KEY, "first", *PLAN["first"]) == ("ALREADY_COUNTED", 10)
        assert (await b.get(KEY)).revision == receipt.revision
        print("PASS confirmed broker write + simulated lost result: fresh retry preserves 10")

        gate = FirstReadBarrier()
        results = await asyncio.gather(record(RacingClient(a, gate), KEY, "A", *PLAN["A"]),
                                       record(RacingClient(b, gate), KEY, "B", *PLAN["B"]))
        assert gate.revisions == [receipt.revision] * 2 and gate.rejected == 1, gate.revisions
        assert all(status == "COUNTED" for status, _ in results)
        assert sorted(total for _, total in results) in ([12, 15], [13, 15])
        final = await a.get(KEY)
        assert json.loads(final.value)["done"] == ["A", "B", "first"]
        assert await record(b, KEY, "A", 2, "f" * 64) == ("RECEIPT_MISMATCH", 15)
        assert await record(a, KEY, "foreign", *PLAN["A"]) == ("RECEIPT_MISMATCH", 15)
        assert await record(b, KEY, "A", *PLAN["A"]) == ("ALREADY_COUNTED", 15)
        assert (await b.get(KEY)).revision == final.revision
        print("PASS both read 10; one real CAS refusal; A+B reach 15; changed/foreign/duplicate unchanged")
    finally:
        await c2.close()
        await c1.close()


async def after_restart(url):
    c = await nats.connect(url, connect_timeout=2)
    try:
        kv = await c.jetstream(timeout=3).key_value(BUCKET)
        assert await record(kv, KEY, "A", *PLAN["A"]) == ("ALREADY_COUNTED", 15)
        assert len(json.loads((await kv.get(KEY)).value)["done"]) == 3
        print("PASS file-storage restart retained 3 receipts and total 15 with history=1")
    finally:
        await c.close()


def stop(_signal, _frame):
    raise SystemExit(143)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    path, work = (Path(argv).resolve() for argv in sys.argv[1:])
    with start_nats(path, work, "initial") as url:
        asyncio.run(first_run(url))
    with start_nats(path, work, "restarted") as url:
        asyncio.run(after_restart(url))
