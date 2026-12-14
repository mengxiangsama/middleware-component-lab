"""Keep future revisions durably without applying noncontiguous deltas."""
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


class InjectedFailure(Exception):
    pass


def accept(db, raw, fault=False):
    item = json.loads(raw)
    id_, seq, units = (item[k] for k in ("shipment_id", "seq", "units"))
    if any(type(x) is not int or x <= 0 for x in (id_, seq, units)):
        raise ValueError("invalid positive-unit event")

    def write():
        rows = read(db, "SELECT last_applied,total_units FROM tally WHERE id=%s FOR UPDATE", (id_,))
        if not rows:
            raise ValueError("shipment was not initialized")
        last, total = rows[0]
        old = read(db, "SELECT units FROM received WHERE id=%s AND seq=%s FOR UPDATE", (id_, seq))
        if old:
            if old == ((units,),):
                return "REPLAY", ()
            read(db, "INSERT INTO delta_conflict VALUES (%s,%s,%s) "
                     "ON DUPLICATE KEY UPDATE units=delta_conflict.units", (id_, seq, units))
            return "CONFLICT", ()
        if seq <= last:
            raise RuntimeError("missing historical receipt; cannot apply")
        read(db, "INSERT INTO received VALUES (%s,%s,%s)", (id_, seq, units))
        applied = []
        while rows := read(db, "SELECT units FROM received WHERE id=%s AND seq=%s FOR UPDATE",
                           (id_, last + 1)):
            last += 1
            total += rows[0][0]
            applied.append(last)
        if applied:
            read(db, "UPDATE tally SET last_applied=%s,total_units=%s WHERE id=%s", (last, total, id_))
        if fault:
            raise InjectedFailure("before committing receipts and tally")
        return ("APPLIED" if applied else "BUFFERED"), tuple(applied)

    return transaction(db, write)


async def prove(url, cfg):
    with closing(pymysql.connect(**cfg)) as db:
        assert read(db, "SELECT VERSION()") == (("8.0.46",),)
        assert read(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(db, "CREATE DATABASE delta_lab")
        db.select_db("delta_lab")
        read(db, "CREATE TABLE tally(id BIGINT PRIMARY KEY,last_applied BIGINT NOT NULL,"
                 "total_units BIGINT NOT NULL) ENGINE=InnoDB")
        read(db, "CREATE TABLE received(id BIGINT NOT NULL,seq BIGINT NOT NULL,"
                 "units BIGINT NOT NULL,PRIMARY KEY(id,seq)) ENGINE=InnoDB")
        read(db, "CREATE TABLE delta_conflict(id BIGINT NOT NULL,seq BIGINT NOT NULL,"
                 "units BIGINT NOT NULL,PRIMARY KEY(id,seq,units)) ENGINE=InnoDB")
        read(db, "INSERT INTO tally VALUES (201,0,0),(202,0,0)")
    cfg = dict(cfg, database="delta_lab")
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        version = nc.connected_server_version
        assert (version.major, version.minor, version.patch) == (2, 15, 3)
        js = nc.jetstream()
        subject, stream, durable = "shipment.delta", "DELTA_LAB", "delta_reader"
        await js.add_stream(StreamConfig(name=stream, subjects=[subject]))
        sub = await js.pull_subscribe(subject, stream=stream, durable=durable,
                                      config=ConsumerConfig(durable_name=durable, ack_wait=4,
                                                            ack_policy=AckPolicy.EXPLICIT))
        async def fetch(id_, seq, units):
            sent = await js.publish(subject, body(dict(shipment_id=id_, seq=seq, units=units)))
            msg, = await sub.fetch(1, timeout=5)
            assert msg.metadata.sequence.stream == sent.seq
            return msg

        async def handled(db, id_, seq, units, expected):
            msg = await fetch(id_, seq, units)
            assert accept(db, msg.data) == expected
            await msg.ack_sync(timeout=2)

        with closing(pymysql.connect(**cfg)) as db:
            await handled(db, 201, 3, 3, ("BUFFERED", ()))
        with closing(pymysql.connect(**cfg)) as db:
            assert read(db, "SELECT seq,units FROM received WHERE id=201") == ((3, 3),)
            assert read(db, "SELECT last_applied,total_units FROM tally WHERE id=201") == ((0, 0),)
            await handled(db, 202, 1, 2, ("APPLIED", (1,)))
            await handled(db, 201, 1, 4, ("APPLIED", (1,)))
            assert read(db, "SELECT last_applied,total_units FROM tally WHERE id=201") == ((1, 4),)
            msg = await fetch(201, 2, 5)
            try:
                accept(db, msg.data, fault=True)
            except InjectedFailure:
                pass
            else:
                raise AssertionError("expected fault")
            assert read(db, "SELECT seq FROM received WHERE id=201 ORDER BY seq") == ((1,), (3,))
            assert read(db, "SELECT last_applied,total_units FROM tally WHERE id=201") == ((1, 4),)
            await msg.nak()
            again, = await sub.fetch(1, timeout=5)
            assert again.metadata.sequence.stream == msg.metadata.sequence.stream
            assert again.metadata.num_delivered == 2
            assert accept(db, again.data) == ("APPLIED", (2, 3))
            await again.ack_sync(timeout=2)
            await handled(db, 201, 3, 3, ("REPLAY", ()))
            await handled(db, 201, 3, 30, ("CONFLICT", ()))
            assert read(db, "SELECT * FROM tally ORDER BY id") == ((201, 3, 12), (202, 1, 2))
            assert read(db, "SELECT * FROM delta_conflict") == ((201, 3, 30),)
            assert (await js.consumer_info(stream, durable)).num_ack_pending == 0
            print("201 receives 3,1,2: pending 3 survives new DB connection; tally=0,4,12")
            print("failed 2 rolled back before NAK; actual replay applies 2 and 3; conflict doesn't add; 202=2")
    finally:
        await nc.close()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg, _data):
        with TemporaryDirectory(prefix="shipment-delta-nats-") as temp:
            root = Path(temp)
            with start_nats(broker, root, "normal") as url:
                asyncio.run(prove(url, cfg))
        assert not root.exists()
        print("temporary JetStream store removed")

    main(server, base, lib, exercise=exercise)
