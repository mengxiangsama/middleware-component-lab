"""Two stream lifetimes, two actual reviewer exits and one independent recovery scan."""
import asyncio
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType
import pymysql

from incident import EventConflict, handle, record
from integration import (
    BASELINE, CLOSED, PAID, STREAM, epoch_ms, publish_schedule, scan_once, seed, setup,
)
from nats_runtime import start_nats
from run_lab import state
from verify import interrupt, main
from verify_advisory_store import ARCHIVE, locate
from verify_max_deliver import ADVISORY, exhaust


SOURCE = "lab.account.default"
READER = "expiry_tickets"
EXIT_CODES = {"before": 71, "after": 72}


async def produce(url, cfg, oid, index):
    async with await nats.connect(url, allow_reconnect=False) as nc:
        js = nc.jetstream()
        if index == 1:
            await js.add_stream(name=ARCHIVE, subjects=[ADVISORY], storage=StorageType.FILE,
                                no_ack=True, max_msgs=100, max_age=3600)
        else:
            # Fault injection only: recreate the lab's *source*, keeping the archive intact.
            assert await js.delete_stream(STREAM)
        js, orders = await setup(nc, ack_wait=1, max_deliver=2)
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            due = epoch_ms() + 2500
            with db.cursor() as cur:
                cur.execute("UPDATE shop_order SET expires_at=%s WHERE id=%s", (due, oid))
            installed = await publish_schedule(js, oid, "original", due)
            original = await exhaust(orders, db, observer, due, {oid: installed})
            assert state(observer, oid) == BASELINE
        async with asyncio.timeout(4):
            while (await js.stream_info(ARCHIVE)).state.messages < index:
                await asyncio.sleep(.05)
        raw = (await js.get_msg(ARCHIVE, seq=index)).data
        event = json.loads(raw)
        assert event["stream_seq"] == original[oid] and event["deliveries"] == 2
        assert await locate(js, event) == oid
        return raw


async def reader(js, *, archive=ARCHIVE):
    return await js.pull_subscribe(
        ADVISORY, stream=archive, durable=READER,
        config=ConsumerConfig(durable_name=READER, ack_policy=AckPolicy.EXPLICIT,
                              ack_wait=1, max_ack_pending=1, max_deliver=-1))


async def with_exit(url, cfg, phase, expected):
    async with await nats.connect(url, allow_reconnect=False) as nc:
        reports = await reader(nc.jetstream())
        msg, = await reports.fetch(1, timeout=5)
        assert msg.data == expected and msg.metadata.num_delivered == 1
        with closing(pymysql.connect(**cfg)) as db:
            real_commit = db.commit

            def interrupt_commit():
                # Only the isolated review process exits. No finally, rollback or ACK.
                assert tickets(db)[expected] == ("OPEN", None)
                with closing(pymysql.connect(**cfg)) as independent:
                    assert expected not in tickets(independent)
                if phase == "after":
                    real_commit()
                os._exit(EXIT_CODES[phase])

            db.commit = interrupt_commit
            await handle(db, SOURCE, msg)
            raise AssertionError("reviewer should have exited")


def worker(*args):
    asyncio.run(with_exit(*args))


def run_worker(url, cfg, phase, expected):
    proc = multiprocessing.get_context("spawn").Process(
        target=worker, args=(url, cfg, phase, expected))
    proc.start()
    try:
        proc.join(12)
        assert proc.exitcode == EXIT_CODES[phase], proc.exitcode
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(3)
        proc.close()


def tickets(observer):
    with observer.cursor() as cur:
        cur.execute("SELECT raw_event,status,order_id FROM expiry_ticket")
        return {raw: (status, order) for raw, status, order in cur.fetchall()}


async def recover(url, cfg, expected, outcome, index):
    async with await nats.connect(url, allow_reconnect=False) as nc:
        js = nc.jetstream()
        info = await js.consumer_info(ARCHIVE, READER)
        assert info.num_ack_pending == 1 and info.config.max_ack_pending == 1
        reports = await reader(js)
        msg, = await reports.fetch(1, timeout=6)
        assert msg.metadata.sequence.stream == index and msg.metadata.num_delivered == 2
        assert msg.data == expected
        with closing(pymysql.connect(**cfg)) as db:
            assert await handle(db, SOURCE, msg) == outcome
        info = await js.consumer_info(ARCHIVE, READER)
        assert info.num_ack_pending == 0 and info.num_pending == 2 - index


async def reproduce_collision(url, first, second):
    a, b = json.loads(first), json.loads(second)
    assert a["id"] != b["id"] and a["stream_seq"] == b["stream_seq"]
    async with await nats.connect(url, allow_reconnect=False) as nc:
        js = nc.jetstream()
        # Deliberately violate locate's unchanged-stream precondition.
        assert await locate(js, a) == await locate(js, b) == 13
        assert (await js.stream_info(ARCHIVE)).state.messages == 2
    print("PASS same-name recreation: old order 11 now resolves to 13 by sequence alone,"
          " two distinct event IDs")


def review(url, cfg, observer):
    first = asyncio.run(produce(url, cfg, 11, 1))
    second = asyncio.run(produce(url, cfg, 13, 2))
    asyncio.run(reproduce_collision(url, first, second))

    run_worker(url, cfg, "before", first)
    assert tickets(observer) == {}
    asyncio.run(recover(url, cfg, first, "CREATED", 1))
    assert tickets(observer) == {first: ("OPEN", None)}
    print("PASS exit before commit: 0 tickets, delivery 2 created one OPEN ticket and ACKed")

    run_worker(url, cfg, "after", second)
    assert tickets(observer) == {first: ("OPEN", None), second: ("OPEN", None)}
    with observer.cursor() as cur:
        cur.execute("UPDATE expiry_ticket SET status='REVIEWING' WHERE source_key=%s AND event_id=%s",
                    (SOURCE.encode(), json.loads(second)["id"].encode()))
        assert cur.rowcount == 1
    asyncio.run(recover(url, cfg, second, "REPLAY", 2))
    expected = {first: ("OPEN", None), second: ("REVIEWING", None)}
    assert tickets(observer) == expected
    print("PASS exit after commit before ACK: delivery 2 preserved REVIEWING, 2 tickets, 0 pending")

    # Synthetic collision check only. No counterfeit event is sent to the broker.
    changed = dict(json.loads(first), stream_seq=999)
    with closing(pymysql.connect(**cfg)) as db:
        try:
            record(db, SOURCE, ADVISORY, json.dumps(changed).encode())
        except EventConflict:
            pass
        else:
            raise AssertionError("same ID with other bytes was accepted")
    with closing(pymysql.connect(**cfg)) as db:
        db.begin()
        with db.cursor() as cur:
            cur.execute("UPDATE expiry_ticket SET status='RESOLVED'")
            assert cur.rowcount == 2
        try:
            record(db, SOURCE, ADVISORY, first)
        except RuntimeError as error:
            assert "idle connection" in str(error)
        else:
            raise AssertionError("writer accepted a caller transaction")
        assert all(status == "RESOLVED" for status, _ in tickets(db).values())
        assert tickets(observer) == expected
        db.rollback()
    assert tickets(observer) == expected
    print("PASS caller transaction refused without committing or rolling it back")
    assert all(state(observer, oid) == BASELINE for oid in (11, 13))
    print("PASS conflicting payload rejected, both order IDs NULL, both orders PENDING with stock 7/11")
    return expected


def exercise(mysql, broker):
    cfg = seed(mysql, epoch_ms() + 180000, "nats_timeout_incidents")
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
        with db.cursor() as cur:
            cur.execute(Path(__file__).with_name("incident.sql").read_text(encoding="utf-8"))
        with TemporaryDirectory(prefix="order-incidents-") as directory:
            with start_nats(broker, Path(directory), "tickets") as url:
                expected = review(url, cfg, observer)
        assert not Path(directory).exists()
        assert scan_once(db, epoch_ms(), limit=1) == [11, 13]
        assert scan_once(db, epoch_ms(), limit=1) == []
        assert {oid: state(observer, oid) for oid in range(11, 17)} == {
            11: CLOSED, 12: PAID, 13: CLOSED, 14: BASELINE, 15: BASELINE, 16: BASELINE}
        assert tickets(observer) == expected
        print("PASS broker stopped: scan=[11, 13], stock 10/15 once, next=[], paid and future untouched")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda config, _: exercise(config, broker))
