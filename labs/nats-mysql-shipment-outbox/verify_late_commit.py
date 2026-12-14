"""Real late commit on the source and real JetStream publication and projection."""
import asyncio
from contextlib import closing
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
import pymysql
from nats.js.api import AckPolicy, ConsumerConfig, StreamConfig
from nats_runtime import start_nats
from outbox import SUBJECT, STREAM, DURABLE, claim, confirm, project, publish, publisher, seed, stage_dispatch
from run_lab import read
from verify import interrupt, main


def cutoff_scan(db, after):
    # Incorrect if saved globally as a monotonically increasing watermark.
    return read(db, "SELECT allocation_id,event_id FROM shipment_outbox "
                    "WHERE allocation_id>%s ORDER BY allocation_id LIMIT 1", (after,))


async def prove(url, cfg):
    writer, reader = seed(cfg)
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        version = nc.connected_server_version
        assert (version.major, version.minor, version.patch) == (2, 15, 3)
        js = nc.jetstream()
        await js.add_stream(StreamConfig(name=STREAM, subjects=[SUBJECT]))
        sub = await js.pull_subscribe(SUBJECT, stream=STREAM, durable=DURABLE,
                                      config=ConsumerConfig(durable_name=DURABLE,
                                                            ack_policy=AckPolicy.EXPLICIT,
                                                            max_ack_pending=1))
        with closing(publisher(writer)) as a, closing(publisher(writer)) as b, \
             closing(publisher(writer)) as pump, closing(pymysql.connect(**reader)) as sink:
            assert read(a, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
            # Canary column for the bad scanner only. Actual event identity is unchanged.
            read(a, "ALTER TABLE shipment_outbox ADD COLUMN allocation_id BIGINT UNSIGNED "
                    "NOT NULL AUTO_INCREMENT, ADD UNIQUE KEY (allocation_id)")
            read(a, "UPDATE shipment SET packages=1,units_per_package=7 WHERE shipment_id=201")

            async def dispatch_visible(expected_id):
                ticket = claim(pump, "publisher", 100)
                assert ticket and ticket[0] == f"shipment-dispatched:{expected_id}"
                ack = await publish(js, ticket)
                assert not ack.duplicate and confirm(pump, ticket)
                msg, = await sub.fetch(1, timeout=5)
                assert msg.metadata.sequence.stream == ack.seq
                assert project(sink, msg.data) == "applied"
                await msg.ack_sync(timeout=2)
                return ack.seq

            # A gets the smaller allocation number but does not commit yet.
            a.begin()
            try:
                assert stage_dispatch(a, 201)
                low, = read(a, "SELECT allocation_id FROM shipment_outbox WHERE shipment_id=201")
                b.begin()
                try:
                    assert stage_dispatch(b, 202)
                    b.commit()
                except BaseException:
                    b.rollback()
                    raise
                ((high, event_b),) = cutoff_scan(pump, 0)
                assert low[0] < high and event_b == "shipment-dispatched:202"
                assert read(pump, "SELECT state FROM shipment WHERE shipment_id=201") == (("PACKED",),)
                b_seq = await dispatch_visible(202)
                assert read(sink, "SELECT * FROM dispatched_units") == ((202, 12),)
                a.commit()
            except BaseException:
                a.rollback()
                raise

            assert read(pump, "SELECT state FROM shipment WHERE shipment_id=201") == (("DISPATCHED",),)
            assert cutoff_scan(pump, high) == ()
            assert read(pump, "SELECT shipment_id,sent FROM shipment_outbox ORDER BY shipment_id") == (
                (201, 0), (202, 1))
            print(f"MySQL late commit: {low[0]} allocated before {high}; checkpoint {high} misses 201; "
                  "only 202/12 in JetStream projection before recovery")

            a_seq = await dispatch_visible(201)
            assert b_seq < a_seq
            assert claim(pump, "publisher", 100) is None
            assert read(pump, "SELECT shipment_id,sent FROM shipment_outbox ORDER BY shipment_id") == (
                (201, 1), (202, 1))
            assert read(sink, "SELECT * FROM dispatched_units ORDER BY shipment_id") == ((201, 7), (202, 12))
            assert read(sink, "SELECT COUNT(*) FROM inbox") == ((2,),)
            assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
            print(f"pending scan recovers 201/7; broker sequence {b_seq} then {a_seq}; "
                  "two business rows once, zero pending ACK")
    finally:
        await nc.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="shipment-outbox-late-commit-") as temp:
            root = Path(temp)
            with start_nats(broker, root, "normal") as url:
                asyncio.run(prove(url, cfg))
        assert not root.exists()
        print("temporary JetStream store removed")

    main(server, base, lib, exercise=exercise)
