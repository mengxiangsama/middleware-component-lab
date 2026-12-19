"""Real JetStream once-schedule + InnoDB, with synthetic independent orders."""
import asyncio
import re
import signal
import sys
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import nats
import pymysql
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import AckPolicy, ConsumerConfig, RetentionPolicy, StorageType, StreamConfig
from nats_runtime import start_nats
from run_lab import (
    HERE as MYSQL_LAB, SCAN, attempt_close, attempt_payment, check, commit_attempt, read, state,
)
from verify import interrupt, main

STREAM = "ORDERS_LAB"
DURABLE = "expiry_worker"
TARGET = "orders.expiry"
SCHEDULE = "orders.schedule"
BASELINE = ("PENDING", ((0, 7), (0, 11)))
PAID = ("PAID", ((0, 7), (0, 11)))
CLOSED = ("CLOSED", ((1, 10), (1, 15)))


def epoch_ms():
    return time.time_ns() // 1_000_000


class InvalidWakeup(ValueError):
    """A delivery cannot identify one order unambiguously."""


def wakeup_order(subject, data):
    # Reject aliases before int() can normalize whitespace, signs or underscores.
    if not isinstance(data, bytes) or not re.fullmatch(rb"[1-9][0-9]{0,18}", data):
        raise InvalidWakeup("expected a canonical positive order number")
    order = int(data)
    if order > 2**63 - 1 or subject != f"{TARGET}.{order}":
        raise InvalidWakeup("out of range or conflicting expiry target")
    return order


def apply_wakeup(db, msg, cutoff):
    """Acknowledge separately, only after the transaction returns successfully."""
    order = wakeup_order(msg.subject, msg.data)
    return commit_attempt(db, attempt_close, order, cutoff)


def seed(config, due, database="nats_timeout_lab", *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        check(cur.fetchone() == (expected_version, "InnoDB"), "unexpected MySQL version or engine")
        cur.execute(f"CREATE DATABASE {database}")  # Only fixed lab names call seed.
        db.select_db(database)
        for ddl in (MYSQL_LAB / "schema.sql").read_text().split(";"):
            if ddl.strip():
                cur.execute(ddl)
        for oid in range(11, 17):
            # Keep the early check separate from all normally due orders.
            expires = due + 60000 if oid == 16 else due
            cur.execute("INSERT INTO shop_order VALUES (%s,'PENDING',%s)", (oid, expires))
            cur.executemany("INSERT INTO sku_stock VALUES (%s,%s)", [(oid*10+1, 7), (oid*10+2, 11)])
            cur.executemany("INSERT INTO reservation(order_id,sku_id,quantity) VALUES (%s,%s,%s)",
                            [(oid, oid*10+1, 3), (oid, oid*10+2, 4)])
        check(commit_attempt(db, attempt_payment, 12, due-1))
    return dict(config, database=database)


def scan_once(db, cutoff, limit=2):
    """Start each cycle at the beginning; the database handles duplicate calls."""
    cursor_at, cursor_id = -1, 0
    closed = []
    while True:
        rows = read(db, SCAN, (cutoff, cursor_at, cursor_at, cursor_id, limit))
        if not rows:
            return closed
        for order, _ in rows:
            if commit_attempt(db, attempt_close, order, cutoff):
                closed.append(order)
        cursor_id, cursor_at = rows[-1]


async def publish_schedule(js, order, suffix, due):
    # Use one stable scheduler subject per business schedule identity in production.
    # This experiment uses two distinct scheduler subjects deliberately for order 11.
    timestamp = datetime.fromtimestamp(due/1000, UTC).isoformat(timespec="milliseconds")
    ack = await js.publish(f"{SCHEDULE}.{order}.{suffix}", str(order).encode(),
                           headers={"Nats-Schedule": f"@at {timestamp}",
                                    "Nats-Schedule-Target": f"{TARGET}.{order}"},
                           timeout=2)
    check(ack.stream == STREAM)
    return ack.seq


async def setup(nc, *, ack_wait=1.5, max_deliver=None):
    version = nc.connected_server_version
    check((version.major, version.minor, version.patch) == (2, 15, 3), version)
    js = nc.jetstream()
    created = await js.add_stream(StreamConfig(
        name=STREAM, subjects=[SCHEDULE + ".*.*", TARGET + ".*"],
        storage=StorageType.FILE, retention=RetentionPolicy.LIMITS, allow_msg_schedules=True,
    ))
    check(created.config.allow_msg_schedules is True, "server did not enable schedules")
    check(created.config.storage == StorageType.FILE and created.config.retention == RetentionPolicy.LIMITS)
    sub = await js.pull_subscribe(TARGET+".*", stream=STREAM, durable=DURABLE,
                                 config=ConsumerConfig(durable_name=DURABLE,
                                                       filter_subject=TARGET+".*",
                                                       ack_policy=AckPolicy.EXPLICIT, ack_wait=ack_wait,
                                                       max_deliver=max_deliver))
    return js, sub


async def prove(url, mysql, *, expected_version="8.0.46"):
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        js, sub = await setup(nc)
        due = ((epoch_ms()+6500)//1000)*1000
        config = seed(mysql, due, expected_version=expected_version)
        with closing(pymysql.connect(**config)) as db, closing(pymysql.connect(**config)) as observer:
            early = await js.publish(f"{TARGET}.16", b"16", timeout=2)
            msg, = await sub.fetch(1, timeout=2)
            check(msg.metadata.sequence.stream == early.seq)
            check(wakeup_order(msg.subject, msg.data) == 16)
            check(not apply_wakeup(db, msg, epoch_ms()))
            await msg.ack_sync(timeout=2)
            check(state(observer,16) == BASELINE)
            installed = set()
            for oid, suffix in [(11,"one"),(11,"two"),(12,"one"),(14,"one"),(15,"one")]:
                installed.add(await publish_schedule(js, oid, suffix, due))
            check(len(installed)==5 and due-epoch_ms() > 1200)
            try:
                await sub.fetch(1, timeout=0.45)
            except NatsTimeout:
                pass
            else:
                raise AssertionError("delivered before scheduled time")
            check(epoch_ms() < due and state(observer,11) == BASELINE)

            observations = {11: [], 12: [], 14: [], 15: []}
            done = 0
            while done < 7:
                msg, = await sub.fetch(1, timeout=12)
                oid = wakeup_order(msg.subject, msg.data)
                delivered = msg.metadata.num_delivered
                now = epoch_ms()
                check(now >= due)
                check(msg.metadata.sequence.stream not in installed)
                if oid == 15 and delivered == 1:
                    try:
                        commit_attempt(db,lambda *a: attempt_close(*a,fail_after_first=True),oid,now)
                    except RuntimeError as error:
                        check(str(error) == "injected failure after first SKU")
                    else:
                        raise AssertionError("expected business rollback")
                    check(state(observer,oid) == BASELINE)
                    observations[oid].append((delivered,"rollback"))
                    await msg.nak(delay=.18)
                else:
                    closed = apply_wakeup(db, msg, now)
                    observations[oid].append((delivered,closed))
                    if not (oid==14 and delivered==1):
                        await msg.ack_sync(timeout=2)
                    else:
                        check(state(observer,oid) == CLOSED)
                        # No ACK: prove real redelivery after a committed transaction.
                done += 1
            check(observations[11] == [(1,True),(1,False)], observations)
            check(observations[12] == [(1,False)], observations)
            check(observations[14] == [(1,True),(2,False)], observations)
            check(observations[15] == [(1,"rollback"),(2,True)], observations)
            check(state(observer,13) == BASELINE)
            # Two normal timer ticks after the message path. The second sweep is a no-op.
            async def scan_cycles():
                results = []
                for _ in range(2):
                    await asyncio.sleep(.08)
                    results.append(scan_once(db,epoch_ms()))
                return results
            check(await scan_cycles() == [[13],[]])
            check({oid:state(observer,oid) for oid in range(11,17)} == {
                11:CLOSED,12:PAID,13:CLOSED,14:CLOSED,15:CLOSED,16:BASELINE})
            check((await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0)
            print(f"PASS: JetStream 2.15.3 @at -> MySQL {expected_version}; no premature close")
            print("published schedules", len(installed), "actual deliveries", observations)
            print("scanner: missing=13 repaired once, next scan empty; every closed SKU pair 10/15")
    finally:
        await nc.close()


async def prove_restart(binary, mysql, root, *, expected_version="8.0.46"):
    # Keep the same file store across a deliberate, graceful Broker stoppage.
    with start_nats(binary, root, "before-stop") as url:
        nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
        try:
            js, _ = await setup(nc)
            due = ((epoch_ms() + 6500)//1000)*1000
            config = seed(mysql, due, "nats_timeout_restart", expected_version=expected_version)
            seq = await publish_schedule(js, 11, "outage", due)
            check(seq > 0 and due-epoch_ms() > 1500)
        finally:
            await nc.close()
    check(epoch_ms() < due)
    await asyncio.sleep((due-epoch_ms()+350)/1000)
    with closing(pymysql.connect(**config)) as db:
        check(state(db,11) == BASELINE)
        caught = scan_once(db,epoch_ms())
        check(caught == [11,13,14,15] and state(db,11) == CLOSED)
        with start_nats(binary, root, "after-restart") as url:
            nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
            try:
                js = nc.jetstream()
                sub = await js.pull_subscribe(TARGET+".*", stream=STREAM, durable=DURABLE)
                msg, = await sub.fetch(1, timeout=10)
                check(msg.data == b"11" and msg.metadata.sequence.stream > seq)
                check(not apply_wakeup(db, msg, epoch_ms()))
                await msg.ack_sync(timeout=2)
                check(state(db,11) == CLOSED)
                check((await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0)
            finally:
                await nc.close()
    print("restart: broker stopped before due; scanner closed 11 during downtime;"
          " same-store restart delivered old wake, no second release")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(config, _data):
        with TemporaryDirectory(prefix="order-timeout-jetstream-") as directory:
            root = Path(directory)
            with start_nats(broker, root/"initial", "normal") as url:
                asyncio.run(prove(url, config))
            asyncio.run(prove_restart(broker, config, root/"restart"))
        check(not root.exists())
        print("temporary JetStream stores removed")

    main(server, base, lib, exercise=exercise)
