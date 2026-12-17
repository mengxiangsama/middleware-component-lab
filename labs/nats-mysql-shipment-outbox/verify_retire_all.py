"""Run two distinct JetStream durables and one isolated InnoDB instance."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.js.api import StreamConfig
from nats.js.errors import NotFoundError
import pymysql

from nats_runtime import start_nats
from outbox import body, claim, confirm, stage_dispatch, transaction
from projection_retirement import apply_projection, retire_all, stage_with_roster
from run_lab import read
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
A = "shipment-dispatched:201"
B = "shipment-dispatched:202"
C = "shipment-dispatched:203"
DISPLAY, BILLING = "display-v1", "billing-v1"


def fault():
    raise RuntimeError("injected transaction failure")


def rollback_expected(action):
    try:
        action()
    except RuntimeError as exc:
        assert str(exc) == "injected transaction failure"
    else:
        raise AssertionError("expected rollback")


async def prove(url, cfg):
    with closing(pymysql.connect(**cfg)) as setup:
        read(setup, "CREATE DATABASE multi_retire")
        setup.select_db("multi_retire")
        for file in ("schema-writer.sql", "projection-retirement.sql"):
            for stmt in filter(str.strip, (HERE / file).read_text().split(";")):
                read(setup, stmt)
        read(setup, "INSERT INTO shipment VALUES (201,'PACKED',2,3),(202,'PACKED',1,5),(203,'PACKED',1,1)")
    cfg = dict(cfg, database="multi_retire")
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        js = nc.jetstream()
        stream, subject = "MULTI_RETIRE", "shipments.dispatched"
        await js.add_stream(StreamConfig(name=stream, subjects=[subject], max_msgs=1))
        display = await js.pull_subscribe(subject, durable="display_v1", stream=stream)
        billing = await js.pull_subscribe(subject, durable="billing_v1", stream=stream)
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            def stage_then_fail():
                assert stage_with_roster(db, 201, (DISPLAY, BILLING))
                fault()

            rollback_expected(lambda: transaction(db, stage_then_fail))
            assert read(observer, "SELECT state FROM shipment WHERE shipment_id=201") == (("PACKED",),)
            assert read(observer, "SELECT * FROM shipment_outbox") == ()
            assert read(observer, "SELECT * FROM dispatch_required_projection") == ()
            assert transaction(db, lambda: stage_with_roster(db, 201, (DISPLAY, BILLING)))

            async def send(event_id):
                ticket = claim(db, "publisher", 1)
                assert ticket[0] == event_id
                ack = await js.publish(subject, ticket[1])
                assert confirm(db, ticket)
                return ack.seq

            async def fetch(sub, seq):
                message, = await sub.fetch(1, timeout=4)
                assert message.metadata.sequence.stream == seq
                return message

            seq_a = await send(A)
            msg = await fetch(display, seq_a)
            assert apply_projection(db, DISPLAY, msg.data) == "APPLIED"
            await msg.ack_sync(timeout=2)
            # The next dispatch uses a different business roster; never overwrite A's roster.
            assert transaction(db, lambda: stage_with_roster(db, 202, (DISPLAY,)))
            seq_b = await send(B)
            try:
                await js.get_msg(stream, seq=seq_a)
            except NotFoundError:
                pass
            else:
                raise AssertionError("A must be evicted")
            msg = await fetch(display, seq_b)
            assert apply_projection(db, DISPLAY, msg.data) == "APPLIED"
            await msg.ack_sync(timeout=2)
            msg = await fetch(billing, seq_b)
            assert apply_projection(db, BILLING, msg.data) == "NOT_REQUIRED"
            await msg.ack_sync(timeout=2)
            assert retire_all(db, B) == "ARCHIVED"
            assert retire_all(db, A) == "WAIT:" + BILLING
            assert read(observer, "SELECT projection,quantity FROM dispatch_projection_units "
                        "WHERE shipment_id=201") == ((DISPLAY, 6),)
            raw, = read(observer, "SELECT payload FROM shipment_outbox WHERE event_id=%s", (A,))[0]
            print("A: display=6, billing missing, stream evicted; retain A. New display-only B archived.")
            bad = dict(json.loads(raw), quantity=60)
            bad_seq = (await js.publish(subject, body(bad))).seq
            msg = await fetch(display, bad_seq)
            assert apply_projection(db, DISPLAY, msg.data) == "CONFLICT"
            await msg.ack_sync(timeout=2)
            msg = await fetch(billing, bad_seq)
            assert apply_projection(db, BILLING, msg.data) == "SOURCE_CONFLICT"
            await msg.ack_sync(timeout=2)
            assert retire_all(db, A) == "WAIT:" + BILLING
            for expected in ("APPLIED", "DUPLICATE"):
                repaired = await js.publish(subject, body(json.loads(raw)))
                msg = await fetch(display, repaired.seq)
                assert apply_projection(db, DISPLAY, msg.data) == "DUPLICATE"
                await msg.ack_sync(timeout=2)
                msg = await fetch(billing, repaired.seq)
                if expected == "APPLIED":
                    rollback_expected(lambda: apply_projection(db, BILLING, msg.data, before_receipt=fault))
                    assert read(observer, "SELECT 1 FROM dispatch_projection_units WHERE projection=%s", (BILLING,)) == ()
                    assert retire_all(db, A) == "WAIT:" + BILLING
                    await msg.nak()
                    msg = await fetch(billing, repaired.seq)
                    assert msg.metadata.num_delivered == 2
                assert apply_projection(db, BILLING, msg.data) == expected
                await msg.ack_sync(timeout=2)
            # Deliberate inconsistent fixture. A row existing for the right consumer is not enough.
            read(db, "UPDATE dispatch_projection_receipt SET quantity=60 WHERE event_id=%s AND projection=%s", (A, BILLING))
            assert retire_all(db, A) == "CONFLICT:" + BILLING
            read(db, "UPDATE dispatch_projection_receipt SET quantity=6 WHERE event_id=%s AND projection=%s", (A, BILLING))
            rollback_expected(lambda: retire_all(db, A, before_delete=fault))
            assert read(observer, "SELECT 1 FROM shipment_outbox_history WHERE event_id=%s", (A,)) == ()
            assert read(observer, "SELECT 1 FROM shipment_outbox WHERE event_id=%s", (A,)) == ((1,),)
            assert retire_all(db, A) == "ARCHIVED" and retire_all(db, A) == "REPLAY"
            assert apply_projection(db, BILLING, body(json.loads(raw))) == "DUPLICATE"
            assert transaction(db, lambda: stage_dispatch(db, 203))  # old writer omitted roster
            await send(C)
            assert retire_all(db, C) == "ROSTER_MISSING"
            assert read(observer, "SELECT projection,shipment_id,quantity FROM dispatch_projection_units "
                        "ORDER BY projection,shipment_id") == ((BILLING, 201, 6), (DISPLAY, 201, 6), (DISPLAY, 202, 5))
            print("A: billing rollback then actual redelivery; display=6, billing=6 once; mismatch held, archive rollback/replay passed; roster omission held.")
            print("MySQL", read(observer, "SELECT VERSION()")[0][0], "JetStream", nc.connected_server_version)
    finally:
        await nc.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="outbox-multi-nats-") as temp:
            with start_nats(broker, Path(temp), "normal") as url:
                asyncio.run(prove(url, cfg))
        assert not Path(temp).exists()

    main(server, base, lib, exercise=exercise)
