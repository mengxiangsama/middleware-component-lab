"""A capped JetStream delivery is not a closed order: verify the MySQL recovery path."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.errors import TimeoutError as NatsTimeout
import pymysql

from integration import (
    BASELINE, CLOSED, DURABLE, PAID, STREAM, TARGET, epoch_ms, publish_schedule,
    apply_wakeup, scan_once, seed, setup, wakeup_order,
)
from nats_runtime import start_nats
from run_lab import attempt_close, check, commit_attempt, state
from verify import interrupt, main

ADVISORY = f"$JS.EVENT.ADVISORY.CONSUMER.MAX_DELIVERIES.{STREAM}.{DURABLE}"


async def exhaust(orders, db, observer, due, schedules):
    """Fail both deliveries per order. Neither interleaving nor sequence order is fixed."""
    seen = {oid: [] for oid in schedules}
    for _ in range(2 * len(seen)):
        msg, = await orders.fetch(1, timeout=8)
        oid = wakeup_order(msg.subject, msg.data)
        check(oid in seen and epoch_ms() >= due)
        seq = msg.metadata.sequence.stream
        check(seq not in schedules.values())
        check(msg.metadata.num_delivered == len(seen[oid]) + 1 <= 2)
        seen[oid].append(seq)
        try:
            commit_attempt(db, lambda *a: attempt_close(*a, fail_after_first=True), oid, epoch_ms())
        except RuntimeError as error:
            check(str(error) == "injected failure after first SKU")
        else:
            raise AssertionError("the business transaction should have failed")
        check(state(observer, oid) == BASELINE)
        await msg.nak(delay=.12)

    try:
        await orders.fetch(1, timeout=1.3)
    except NatsTimeout:
        pass
    else:
        raise AssertionError("delivery limit did not stop the third attempt")
    check(all(len(pair) == 2 and pair[0] == pair[1] for pair in seen.values()))
    originals = {oid: pair[0] for oid, pair in seen.items()}
    check(len(set(originals.values())) == len(seen))
    return originals


async def exercise(url, mysql, *, expected_version="8.0.46"):
    async with await nats.connect(url, connect_timeout=2, allow_reconnect=False) as nc:
        advisory_sub = await nc.subscribe(ADVISORY)
        await nc.flush(timeout=2)
        js, orders = await setup(nc, ack_wait=.45, max_deliver=2)
        check((await js.consumer_info(STREAM, DURABLE)).config.max_deliver == 2)
        due = epoch_ms() + 2500
        cfg = seed(mysql, due, "nats_timeout_cap", expected_version=expected_version)
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            with db.cursor() as cur:
                cur.execute("UPDATE shop_order SET expires_at=%s WHERE id IN (13,14,15)",
                            (due+60000,))
            installed = await publish_schedule(js, 11, "cap", due)
            sequences = await exhaust(orders, db, observer, due, {11: installed})
            stable_sequence = sequences[11]
            received = await advisory_sub.next_msg(timeout=5)
            advisory = json.loads(received.data)
            check((received.subject, advisory["stream"], advisory["consumer"],
                    advisory["stream_seq"], advisory["deliveries"]) == (
                        ADVISORY, STREAM, DURABLE, stable_sequence, 2), advisory)
            old = await js.get_msg(STREAM, seq=stable_sequence)
            check(old.data == b"11" and old.subject == f"{TARGET}.11")
            check((await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0)
            check(state(observer,11) == BASELINE)
            print("two real deliveries rolled back; max-deliver advisory for the original sequence; "
                  "no third delivery even though order is still PENDING and message remains")

            # Independent scan uses the authoritative order table; it need not receive the advisory.
            check(scan_once(db, epoch_ms(), limit=1) == [11])
            check(state(observer,11) == CLOSED and state(observer,12) == PAID)
            check(state(observer,16) == BASELINE)
            check(scan_once(db, epoch_ms(), limit=1) == [])
            # Synthetic manual replay to the normal subject. This is not an automatic redrive policy.
            replay = await js.publish(f"{TARGET}.11", b"11", timeout=2)
            again, = await orders.fetch(1, timeout=3)
            check(again.metadata.sequence.stream == replay.seq != stable_sequence)
            check(not apply_wakeup(db, again, epoch_ms()))
            await again.ack_sync(timeout=2)
            check(state(observer,11) == CLOSED)
            check((await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0)
            print("DB scan closed order 11 once, restored stock 7/11 -> 10/15; replay no-op; paid and future untouched")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def run(config, _data):
        with TemporaryDirectory(prefix="order-delivery-cap-") as directory:
            root = Path(directory)
            with start_nats(broker, root, "delivery-cap") as url:
                asyncio.run(exercise(url, config))
        check(not root.exists())
        print("temporary JetStream store removed")

    main(server, base, lib, exercise=run)
