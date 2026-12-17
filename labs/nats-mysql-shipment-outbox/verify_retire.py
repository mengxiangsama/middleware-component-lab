"""Real JetStream retention pressure plus a transactional MySQL retirement gate."""
import asyncio
import json
from contextlib import closing
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.js.api import StreamConfig
from nats.js.errors import NotFoundError
import pymysql

from nats_runtime import start_nats
from outbox import body, claim, confirm, project, record_dispatch
from retire_outbox import retire
from run_lab import read
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
A, B = "shipment-dispatched:201", "shipment-dispatched:202"


async def prove(url, cfg):
    with closing(pymysql.connect(**cfg)) as setup:
        read(setup, "CREATE DATABASE retention_lab")
        setup.select_db("retention_lab")
        for file in ("schema-writer.sql", "schema-reader.sql"):
            for stmt in filter(str.strip, (HERE / file).read_text().split(";")):
                read(setup, stmt)
        read(setup, "CREATE TABLE shipment_outbox_history (event_id VARCHAR(80) CHARACTER SET ascii"
                    " COLLATE ascii_bin PRIMARY KEY,payload JSON NOT NULL) ENGINE=InnoDB")
        read(setup, "INSERT INTO shipment VALUES (201,'PACKED',2,3),(202,'PACKED',1,5)")
    cfg = dict(cfg, database="retention_lab")
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        js = nc.jetstream()
        stream, subject = "RETIRE_LAB", "shipments.dispatched"
        await js.add_stream(StreamConfig(name=stream, subjects=[subject], max_msgs=1))
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            for shipment in (201, 202):
                assert record_dispatch(db, shipment)
            assert retire(db, A) == "NOT_SENT"
            sequence = {}
            for event in (A, B):
                ticket = claim(db, "publisher", 1)
                assert ticket[0] == event
                ack = await js.publish(subject, ticket[1])
                sequence[event] = ack.seq
                assert confirm(db, ticket)
            try:
                await js.get_msg(stream, seq=sequence[A])
            except NotFoundError:
                pass
            else:
                raise AssertionError("first event was not evicted")
            assert (await js.stream_info(stream)).state.messages == 1
            assert read(observer, "SELECT * FROM inbox") == ()
            assert retire(db, A) == "WAIT_RECEIPT"
            assert read(observer, "SELECT sent FROM shipment_outbox WHERE event_id=%s", (A,)) == ((1,),)
            print("A got a real PubAck but broker retention evicted it; no inbox receipt => A remains recoverable")

            sub = await js.pull_subscribe(subject, durable="dispatch_projection", stream=stream)
            msg, = await sub.fetch(1, timeout=4)
            assert msg.metadata.sequence.stream == sequence[B]
            assert project(db, msg.data) == "applied"
            await msg.ack_sync(timeout=2)
            assert retire(db, B) == "ARCHIVED"
            assert retire(db, B) == "REPLAY"

            # Repair from the retained SQL payload; keep business ID. No Nats-Msg-Id is
            # used in this lab, so a fresh transport attempt is not broker-deduped.
            raw, = read(db, "SELECT payload FROM shipment_outbox WHERE event_id=%s", (A,))[0]
            payload = body(json.loads(raw))
            for action in ("applied", "duplicate"):
                repair = await js.publish(subject, payload)
                msg, = await sub.fetch(1, timeout=4)
                assert msg.metadata.sequence.stream == repair.seq
                assert project(db, msg.data) == action
                await msg.ack_sync(timeout=2)
            assert read(observer, "SELECT shipment_id,quantity FROM dispatched_units ORDER BY shipment_id") == (
                (201, 6), (202, 5))
            assert read(observer, "SELECT COUNT(*) FROM inbox") == ((2,),)

            # Negative fixture: a mismatched receipt is never proof of application.
            read(db, "UPDATE inbox SET quantity=60 WHERE event_id=%s", (A,))
            assert retire(db, A) == "RECEIPT_CONFLICT"
            read(db, "UPDATE inbox SET quantity=6 WHERE event_id=%s", (A,))

            def fault():
                assert read(observer, "SELECT 1 FROM shipment_outbox_history WHERE event_id=%s", (A,)) == ()
                raise RuntimeError("before live delete")

            try:
                retire(db, A, before_delete=fault)
            except RuntimeError as error:
                assert str(error) == "before live delete"
            else:
                raise AssertionError("archive did not roll back")
            assert read(observer, "SELECT sent FROM shipment_outbox WHERE event_id=%s", (A,)) == ((1,),)
            assert read(observer, "SELECT 1 FROM shipment_outbox_history WHERE event_id=%s", (A,)) == ()
            assert retire(db, A) == "ARCHIVED" and retire(db, A) == "REPLAY"
            assert read(observer, "SELECT COUNT(*) FROM shipment_outbox") == ((0,),)
            assert read(observer, "SELECT event_id FROM shipment_outbox_history ORDER BY event_id") == ((A,), (B,))
            print("repair applied A once (6 units), B=5; mismatch held; archive rollback and replay passed")
            print("MySQL", read(observer,"SELECT VERSION()")[0][0], "JetStream", nc.connected_server_version)
    finally:
        await nc.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="outbox-retire-nats-") as temp:
            with start_nats(broker, Path(temp), "normal") as url:
                asyncio.run(prove(url, cfg))
        assert not Path(temp).exists()
        print("temporary JetStream store removed")

    main(server, base, lib, exercise=exercise)
