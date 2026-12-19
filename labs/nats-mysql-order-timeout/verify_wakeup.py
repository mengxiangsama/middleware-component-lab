"""A bad expiry wakeup must not choose between two different due orders."""
from contextlib import closing
from datetime import UTC, datetime
import json

import nats
from nats.errors import TimeoutError as NatsTimeout
import pymysql

from integration import (
    BASELINE, CLOSED, DURABLE, PAID, SCHEDULE, STREAM, TARGET, InvalidWakeup, apply_wakeup,
    epoch_ms, scan_once, seed, setup, wakeup_order,
)
from run_lab import check, state
from verify_max_deliver import ADVISORY


def check_contract():
    maximum = 2**63 - 1
    check(wakeup_order(f"{TARGET}.{maximum}", str(maximum).encode()) == maximum)
    for suffix, data in (
        ("11", b"13"), ("011", b"11"), ("11", b"011"), ("11", b"1_1"),
        ("11", b"+11"), ("11", b"11\n"), ("0", b"0"), ("11", b""),
        ("11", b"\xff"), (str(maximum + 1), str(maximum + 1).encode()),
    ):
        try:
            wakeup_order(f"{TARGET}.{suffix}", data)
        except InvalidWakeup:
            continue
        raise AssertionError("accepted ambiguous order number")


async def reject_twice(js, orders, alerts, db, observer, due, body, published, *, scheduled):
    # MaxDeliver applies to each delivered stream message, not the schedule request.
    sequence = None
    for attempt in (1, 2):
        msg, = await orders.fetch(1, timeout=8)
        meta = msg.metadata
        check(msg.subject == f"{TARGET}.11" and msg.data == body and epoch_ms() >= due)
        check(meta.num_delivered == attempt)
        if attempt == 1:
            sequence = meta.sequence.stream
            check(sequence > published if scheduled else sequence == published)
        check(meta.sequence.stream == sequence)
        try:
            apply_wakeup(db, msg, epoch_ms())
        except InvalidWakeup:
            await msg.nak(delay=.12)
        else:
            raise AssertionError("an ambiguous wakeup reached the order transaction")
        check(state(observer, 11) == state(observer, 13) == BASELINE)

    # Request another delivery to let JetStream process the delivery limit.
    try:
        await orders.fetch(1, timeout=1.3)
    except NatsTimeout:
        pass
    else:
        raise AssertionError("unexpected third delivery")
    received = await alerts.next_msg(timeout=4)
    check(received.subject == ADVISORY)
    alert = json.loads(received.data)
    check((alert["stream"], alert["consumer"], alert["stream_seq"], alert["deliveries"])
          == (STREAM, DURABLE, sequence, 2))
    original = await js.get_msg(STREAM, seq=sequence)
    check(original.subject == f"{TARGET}.11" and original.data == body)
    check((await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0)
    print(f"IDENTITY target=11 body={body.decode()} seq={sequence} deliveries=2 "
          "advisory=1 pending_acks=0 orders=11,13:PENDING/7/11")


async def valid(js, orders, db, order, expected):
    ack = await js.publish(f"{TARGET}.{order}", str(order).encode(), timeout=2)
    msg, = await orders.fetch(1, timeout=3)
    check(msg.metadata.sequence.stream == ack.seq)
    check(apply_wakeup(db, msg, epoch_ms()) is expected)
    await msg.ack_sync(timeout=2)


async def exercise(url, mysql, expected_version):
    check_contract()
    async with await nats.connect(url, connect_timeout=2, allow_reconnect=False) as nc:
        alerts = await nc.subscribe(ADVISORY)
        await nc.flush(timeout=2)
        js, orders = await setup(nc, ack_wait=1, max_deliver=2)
        check((await js.consumer_info(STREAM, DURABLE)).config.max_deliver == 2)
        due = epoch_ms() + 3000
        cfg = seed(mysql, due, "nats_timeout_identity", expected_version=expected_version)
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            with db.cursor() as cur:
                cur.execute("UPDATE shop_order SET expires_at=%s WHERE id=15", (due + 60000,))
            check(epoch_ms() < due)
            stamp = datetime.fromtimestamp(due / 1000, UTC).isoformat(timespec="milliseconds")
            bad = await js.publish(f"{SCHEDULE}.11.conflict", b"13", timeout=2, headers={
                "Nats-Schedule": f"@at {stamp}", "Nats-Schedule-Target": f"{TARGET}.11",
            })
            check(bad.stream == STREAM and epoch_ms() < due)
            await reject_twice(js, orders, alerts, db, observer, due, b"13", bad.seq, scheduled=True)
            # int(b"011") would silently select order 11 even in a non-optimized process.
            alias = await js.publish(f"{TARGET}.11", b"011", timeout=2)
            await reject_twice(js, orders, alerts, db, observer, due, b"011", alias.seq, scheduled=False)
            await valid(js, orders, db, 14, True)
            check(state(observer, 14) == CLOSED)
            check(state(observer, 11) == state(observer, 13) == BASELINE)
            check(scan_once(db, epoch_ms(), limit=1) == [11, 13])
            check(scan_once(db, epoch_ms(), limit=1) == [])
            for order in (11, 13):
                check(state(observer, order) == CLOSED)
                await valid(js, orders, db, order, False)
            check({oid: state(observer, oid) for oid in range(11, 17)} == {
                11: CLOSED, 12: PAID, 13: CLOSED, 14: CLOSED, 15: BASELINE, 16: BASELINE})
            check((await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0)
            print("IDENTITY valid=14 scans=[11,13],[] late=11,13:no-op closed=10/15 "
                  "paid=12 future=15,16 untouched=7/11")
