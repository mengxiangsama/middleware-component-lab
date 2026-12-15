"""Keep delivery-limit evidence when the alert reader is offline. No automatic redrive."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType
from nats.js.errors import NotFoundError
import pymysql

from integration import (
    BASELINE, CLOSED, DURABLE, PAID, STREAM, TARGET, epoch_ms, publish_schedule,
    scan_once, seed, setup,
)
from nats_runtime import start_nats
from run_lab import state
from verify import interrupt, main
from verify_max_deliver import ADVISORY, exhaust

ARCHIVE = "EXPIRY_INCIDENTS"
READER = "expiry_review"


async def wait_for_archive(js):
    # A quiet pull consumer is not evidence that the separate archive finished storing.
    async with asyncio.timeout(4):
        while True:
            info = await js.stream_info(ARCHIVE)
            assert info.state.consumer_count == 0
            if info.state.messages >= 2:
                assert info.state.messages == 2
                return
            await asyncio.sleep(.05)


async def collect(url, mysql):
    async with await nats.connect(url, connect_timeout=2, allow_reconnect=False) as nc:
        js, orders = await setup(nc, ack_wait=1, max_deliver=2)
        first_due = epoch_ms() + 2500
        cfg = seed(mysql, first_due, "nats_timeout_archive")
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            with db.cursor() as cur:
                cur.execute("UPDATE shop_order SET expires_at=%s WHERE id IN (11,13,15)",
                            (first_due+60000,))

            # A live Core subscriber proves this advisory really fired before storage existed.
            witness = await nc.subscribe(ADVISORY)
            await nc.flush(timeout=2)
            installed = await publish_schedule(js, 14, "before", first_due)
            before = await exhaust(orders, db, observer, first_due, {14: installed})
            event = json.loads((await witness.next_msg(timeout=3)).data)
            assert (event["stream"], event["consumer"], event["stream_seq"],
                    event["deliveries"]) == (STREAM, DURABLE, before[14], 2)
            await witness.unsubscribe()
            await nc.flush(timeout=2)

            # Capture only subsequent incidents. No alert consumer is running now.
            info = await js.add_stream(name=ARCHIVE, subjects=[ADVISORY], storage=StorageType.FILE,
                                       no_ack=True, max_msgs=100, max_age=3600)
            assert info.config.subjects == [ADVISORY] and info.state.messages == 0
            assert info.state.consumer_count == 0
            assert info.config.no_ack and info.config.max_msgs == 100 and info.config.max_age == 3600
            print("PASS before archive: live advisory for 14, new stream starts empty")
            due = epoch_ms() + 2500
            with db.cursor() as cur:
                cur.execute("UPDATE shop_order SET expires_at=%s WHERE id IN (11,13)", (due,))
            schedules = {oid: await publish_schedule(js, oid, "archive", due) for oid in (11, 13)}
            assert epoch_ms() < due
            originals = await exhaust(orders, db, observer, due, schedules)
            assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
            await wait_for_archive(js)
            assert all(state(observer, oid) == BASELINE for oid in (11, 13, 14))
            print("PASS reader offline: 11 and 13 each rolled back twice, pending ACKs=0, archived=2")
            # Lab-only loss injection. No one has read the advisories yet.
            assert await js.delete_msg(STREAM, originals[13])
            return cfg, originals


async def locate(js, event):
    """Read-only diagnosis within a known, unchanged source stream lifetime."""
    if (event["stream"], event["consumer"]) != (STREAM, DURABLE):
        raise ValueError("unexpected delivery source")
    seq = event["stream_seq"]
    try:
        source = await js.get_msg(STREAM, seq=seq)
    except NotFoundError as error:
        if error.err_code != 10037:  # no message found, not a missing stream
            raise
        return None
    oid = int(source.data)
    if source.seq != seq or source.subject != f"{TARGET}.{oid}" or source.data != str(oid).encode():
        raise ValueError("source mismatch")
    return oid


async def review(url, originals):
    async with await nats.connect(url, connect_timeout=2, allow_reconnect=False) as nc:
        js = nc.jetstream()
        info = await js.stream_info(ARCHIVE)
        assert info.config.storage == StorageType.FILE and info.state.messages == 2
        assert info.state.consumer_count == 0
        reports = await js.pull_subscribe(ADVISORY, stream=ARCHIVE, durable=READER,
                                          config=ConsumerConfig(durable_name=READER,
                                                                ack_policy=AckPolicy.EXPLICIT))
        found = {}
        for _ in range(2):
            msg, = await reports.fetch(1, timeout=4)
            event = json.loads(msg.data)
            assert msg.subject == ADVISORY and event["deliveries"] == 2
            seq = event["stream_seq"]  # Original wake-up, not the advisory's own sequence.
            assert seq not in found and msg.metadata.stream == ARCHIVE
            found[seq] = await locate(js, event)
            await msg.ack_sync(timeout=2)
        # Only the test oracle knows which order's body was deleted.
        assert found == {originals[11]: 11, originals[13]: None}
        reader = await js.consumer_info(ARCHIVE, READER)
        assert reader.num_pending == reader.num_ack_pending == 0
        print("PASS same-store restart: read 2 advisories, located order 11, other body missing (10037)")


def check(observer):
    assert {oid: state(observer, oid) for oid in range(11, 17)} == {
        11: CLOSED, 12: PAID, 13: CLOSED, 14: CLOSED, 15: BASELINE, 16: BASELINE}


def exercise(config, broker):
    with TemporaryDirectory(prefix="order-advisory-") as directory:
        root = Path(directory)
        with start_nats(broker, root, "capture") as url:
            cfg, originals = asyncio.run(collect(url, config))
        # No Broker, no alert data and no list of affected IDs is passed to the scanner.
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            assert scan_once(db, epoch_ms(), limit=1) == [14, 11, 13]
            check(observer)
            assert scan_once(db, epoch_ms(), limit=1) == []
            print("PASS broker stopped: scan=[14, 11, 13], each 7/11 -> 10/15, next scan=[]")
            with start_nats(broker, root, "review") as url:
                asyncio.run(review(url, originals))
            check(observer)
            print("PASS review did not change orders or stock, paid and future untouched")
    assert not root.exists()
    print("temporary JetStream store removed")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda config, _: exercise(config, broker))
