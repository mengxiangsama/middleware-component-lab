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
    scan_once, seed, setup,
)
from nats_runtime import start_nats
from run_lab import attempt_close, commit_attempt, state
from verify import interrupt, main

ADVISORY = f"$JS.EVENT.ADVISORY.CONSUMER.MAX_DELIVERIES.{STREAM}.{DURABLE}"


async def exercise(url, mysql):
    async with await nats.connect(url, connect_timeout=2, allow_reconnect=False) as nc:
        advisory_sub = await nc.subscribe(ADVISORY)
        await nc.flush(timeout=2)
        js, orders = await setup(nc, ack_wait=.45, max_deliver=2)
        assert (await js.consumer_info(STREAM, DURABLE)).config.max_deliver == 2
        due = epoch_ms() + 2500
        cfg = seed(mysql, due, "nats_timeout_cap")
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            with db.cursor() as cur:
                cur.execute("UPDATE shop_order SET expires_at=%s WHERE id IN (13,14,15)",
                            (due+60000,))
            installed = await publish_schedule(js, 11, "cap", due)
            stable_sequence = None
            for count in (1, 2):
                msg, = await orders.fetch(1, timeout=8)
                assert msg.subject == f"{TARGET}.11" and msg.data == b"11" and epoch_ms() >= due
                seq = msg.metadata.sequence.stream
                assert seq != installed and (stable_sequence is None or stable_sequence == seq)
                stable_sequence = seq
                assert msg.metadata.num_delivered == count
                try:
                    commit_attempt(db, lambda *a: attempt_close(*a, fail_after_first=True), 11, epoch_ms())
                except RuntimeError as error:
                    assert str(error) == "injected failure after first SKU"
                else:
                    raise AssertionError("the business transaction should have failed")
                assert state(observer, 11) == BASELINE
                await msg.nak(delay=.12)

            try:
                await orders.fetch(1, timeout=1.3)
            except NatsTimeout:
                pass
            else:
                raise AssertionError("delivery limit did not stop the third attempt")
            received = await advisory_sub.next_msg(timeout=5)
            advisory = json.loads(received.data)
            assert (received.subject, advisory["stream"], advisory["consumer"],
                    advisory["stream_seq"], advisory["deliveries"]) == (
                        ADVISORY, STREAM, DURABLE, stable_sequence, 2), advisory
            old = await js.get_msg(STREAM, seq=stable_sequence)
            assert old.data == b"11" and old.subject == f"{TARGET}.11"
            assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
            assert state(observer,11) == BASELINE
            print("two real deliveries rolled back; max-deliver advisory for the original sequence; "
                  "no third delivery even though order is still PENDING and message remains")

            # Independent scan uses the authoritative order table; it need not receive the advisory.
            assert scan_once(db, epoch_ms(), limit=1) == [11]
            assert state(observer,11) == CLOSED and state(observer,12) == PAID
            assert state(observer,16) == BASELINE
            assert scan_once(db, epoch_ms(), limit=1) == []
            # Synthetic manual replay to the normal subject. This is not an automatic redrive policy.
            replay = await js.publish(f"{TARGET}.11", b"11", timeout=2)
            again, = await orders.fetch(1, timeout=3)
            assert again.metadata.sequence.stream == replay.seq != stable_sequence
            assert not commit_attempt(db, attempt_close, 11, epoch_ms())
            await again.ack_sync(timeout=2)
            assert state(observer,11) == CLOSED
            assert (await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0
            print("DB scan closed order 11 once, restored stock 7/11 -> 10/15; replay no-op; paid and future untouched")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def run(config, _data):
        with TemporaryDirectory(prefix="order-delivery-cap-") as directory:
            root = Path(directory)
            with start_nats(broker, root, "delivery-cap") as url:
                asyncio.run(exercise(url, config))
        assert not root.exists()
        print("temporary JetStream store removed")

    main(server, base, lib, exercise=run)
