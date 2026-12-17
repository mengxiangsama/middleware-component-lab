import asyncio
from contextlib import closing
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

from nats.js.api import StreamConfig
import nats
import pymysql

from check import accept, mark_unknown
from destination_wakeup import body, consume, edit_and_queue, pending, relay_one, SUBJECT
from nats_runtime import start_nats
from verify import execute as sql, interrupt, main

HERE = Path(__file__).resolve().parent


def fault():
    raise RuntimeError("injected failure")


def fails(call):
    try:
        call()
    except RuntimeError as exc:
        assert str(exc) == "injected failure"
    else:
        raise AssertionError("expected failure")


async def prove(url, config):
    with closing(pymysql.connect(**config)) as admin:
        sql(admin, "CREATE DATABASE wakeup_lab")
    cfg = dict(config, database="wakeup_lab")
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        js = nc.jetstream()
        stream = "DESTINATION_EDITS"
        await js.add_stream(StreamConfig(name=stream, subjects=[SUBJECT], max_msgs=100))
        sub = await js.pull_subscribe(SUBJECT, durable="shipment_worker", stream=stream)
        with (closing(pymysql.connect(**cfg)) as edit, closing(pymysql.connect(**cfg)) as worker,
                closing(pymysql.connect(**cfg)) as see):
            for name in ("schema.sql", "destination-wakeup.sql"):
                for stmt in filter(str.strip, (HERE / name).read_text().split(";")):
                    sql(edit, stmt)
            sql(edit, "INSERT INTO member_address VALUES(7,'A')")
            assert accept(edit, 101, 7) == "QUEUED"
            # Model an old queued reminder for the original address.
            old = await js.publish(SUBJECT, body(101, 1))

            def rollback_edit():
                assert pending(see) == ()
                assert sql(see, "SELECT revision FROM shipment") == ((1,),)
                fault()

            fails(lambda: edit_and_queue(edit, 101, 7, 1, b"C", after_enqueue=rollback_edit))
            assert pending(see) == ()
            assert sql(see, "SELECT revision,address_ref FROM shipment_destination") == ((1, b"A"),)
            assert edit_and_queue(edit, 101, 7, 1, b"B") == "EDITED"
            assert pending(see) == ((101, 2),)
            assert edit_and_queue(edit, 101, 7, 1, b"B") == "STALE"

            try:
                await relay_one(edit, js, after_puback=fault)
            except RuntimeError as exc:
                assert str(exc) == "injected failure"
            else:
                raise AssertionError("did not interrupt after PubAck")
            assert pending(see) == ((101, 2),)
            print("Address edit rollback leaves neither new destination nor notification. Committed B still pending after lost local PubAck mark.")

            async def fetch(seq):
                msg, = await sub.fetch(1, timeout=4)
                assert msg.metadata.sequence.stream == seq
                return msg

            msg = await fetch(old.seq)
            assert consume(worker, msg.data) == "STALE"
            await msg.ack_sync(timeout=2)
            assert not sql(see, "SELECT 1 FROM handoff_intent")
            msg = await fetch(old.seq + 1)
            fails(lambda: consume(worker, msg.data, before_commit=fault))
            assert not sql(see, "SELECT 1 FROM handoff_intent")
            await msg.nak()
            msg = await fetch(old.seq + 1)
            assert msg.metadata.num_delivered == 2
            assert consume(worker, msg.data) == ("FIRST_INTENT", 2, b"B")
            await msg.ack_sync(timeout=2)
            assert mark_unknown(worker, 101, b"s:101:r:2") == 1
            after_retry = await relay_one(edit, js)
            assert after_retry == old.seq + 2
            assert not pending(see)
            msg = await fetch(after_retry)
            assert consume(worker, msg.data) == ("READBACK", "UNKNOWN", 2, b"B")
            await msg.ack_sync(timeout=2)
            assert edit_and_queue(edit, 101, 7, 2, b"C") == "RECONCILE_FIRST"
            assert await relay_one(edit, js) is None
            assert sql(see, "SELECT shipment_id,operation_id,revision FROM handoff_intent") == (
                (101, b"s:101:r:2", 2),)
            assert (await sub.consumer_info()).num_ack_pending == 0
            print("Old A created no intent. Failed B rolled back, actual redelivery created one B; republish read same UNKNOWN intent, no C wakeup.")
            print("MySQL", sql(see, "SELECT VERSION()")[0][0], "NATS", nc.connected_server_version)
    finally:
        await nc.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="destination-nats-") as temp:
            with start_nats(broker, Path(temp), "normal") as url:
                asyncio.run(prove(url, cfg))

    main(server, base, lib, exercise=exercise)
