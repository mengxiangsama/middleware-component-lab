"""Apply full shipment snapshots by the source revision, not broker arrival order."""
import asyncio
from contextlib import closing
from pathlib import Path
import json
import signal
import sys
from tempfile import TemporaryDirectory

import nats
import pymysql
from nats.js.api import ConsumerConfig, AckPolicy, StreamConfig
from nats_runtime import start_nats
from outbox import body, transaction
from run_lab import read
from verify import interrupt, main


def apply(db, raw):
    snapshot = json.loads(raw)
    id_, rev, state = (snapshot[k] for k in ("shipment_id", "revision", "state"))
    if type(id_) is not int or id_ <= 0 or type(rev) is not int or rev <= 0 or state not in (
            "DISPATCHED", "DELIVERED"):
        raise ValueError("invalid authorized snapshot contract")

    def update():
        rows = read(db, "SELECT rev,state FROM current_shipment WHERE id=%s FOR UPDATE", (id_,))
        if not rows:
            raise ValueError("shipment not initialized")
        old, previous = rows[0]
        if rev < old:
            return "STALE"
        if rev == old:
            if state == previous:
                return "REPLAY"
            read(db, "INSERT INTO snapshot_conflict VALUES (%s,%s,%s) "
                     "ON DUPLICATE KEY UPDATE state=snapshot_conflict.state", (id_, rev, state))
            return "CONFLICT"
        read(db, "UPDATE current_shipment SET rev=%s,state=%s WHERE id=%s", (rev, state, id_))
        return "APPLIED"

    return transaction(db, update)


async def prove(url, cfg):
    with closing(pymysql.connect(**cfg)) as admin:
        assert read(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert read(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(admin, "CREATE DATABASE projection_lab")
        admin.select_db("projection_lab")
        read(admin, "CREATE TABLE current_shipment(id BIGINT PRIMARY KEY, rev BIGINT NOT NULL,"
                    "state VARCHAR(16) NOT NULL) ENGINE=InnoDB")
        read(admin, "CREATE TABLE snapshot_conflict(id BIGINT NOT NULL, rev BIGINT NOT NULL,"
                    "state VARCHAR(16) NOT NULL, PRIMARY KEY(id,rev,state)) ENGINE=InnoDB")
        read(admin, "INSERT INTO current_shipment VALUES (201,0,'PENDING'),(202,0,'PENDING')")
    cfg = dict(cfg, database="projection_lab")
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        version = nc.connected_server_version
        assert (version.major, version.minor, version.patch) == (2, 15, 3)
        js = nc.jetstream()
        subject, stream, durable = "shipment.snapshot", "SHIP_SNAP_LAB", "snapshot_reader"
        await js.add_stream(StreamConfig(name=stream, subjects=[subject]))
        sub = await js.pull_subscribe(subject, stream=stream, durable=durable,
                                      config=ConsumerConfig(durable_name=durable,
                                                            ack_policy=AckPolicy.EXPLICIT,
                                                            ack_wait=1, max_ack_pending=1))
        with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
            async def receive(id_, rev, state, expected, *, ack=True):
                # No broker message-id dedup: each frame must reach the consumer for classification.
                sent = await js.publish(subject, body(dict(shipment_id=id_, revision=rev, state=state)))
                msg, = await sub.fetch(1, timeout=5)
                assert msg.metadata.sequence.stream == sent.seq
                assert apply(db, msg.data) == expected
                if ack:
                    await msg.ack_sync(timeout=2)
                return sent.seq

            first = await receive(201, 2, "DELIVERED", "APPLIED", ack=False)
            assert read(observer, "SELECT rev,state FROM current_shipment WHERE id=201") == ((2, "DELIVERED"),)
            retry, = await sub.fetch(1, timeout=5)
            assert retry.metadata.sequence.stream == first and retry.metadata.num_delivered == 2
            assert apply(db, retry.data) == "REPLAY"
            await retry.ack_sync(timeout=2)
            late = await receive(201, 1, "DISPATCHED", "STALE")
            assert late > first, "broker sequence differs from shipment revision"
            await receive(201, 2, "DISPATCHED", "CONFLICT")
            await receive(201, 2, "DISPATCHED", "CONFLICT")
            await receive(202, 1, "DISPATCHED", "APPLIED")
            assert read(observer, "SELECT * FROM current_shipment ORDER BY id") == (
                (201, 2, "DELIVERED"), (202, 1, "DISPATCHED"))
            assert read(observer, "SELECT * FROM snapshot_conflict") == ((201, 2, "DISPATCHED"),)
            assert (await js.consumer_info(stream, durable)).num_ack_pending == 0
            print(f"shipment 201: v2 delivered at broker seq={first}; v1 late at seq={late}, no regression")
            print("real redelivery replayed; repeated v2 conflict stored once; shipment 202 v1 applies independently")
    finally:
        await nc.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="shipment-snapshot-nats-") as temp:
            root = Path(temp)
            with start_nats(broker, root, "normal") as url:
                asyncio.run(prove(url, cfg))
        assert not root.exists()
        print("temporary JetStream store removed")

    main(server, base, lib, exercise=exercise)
