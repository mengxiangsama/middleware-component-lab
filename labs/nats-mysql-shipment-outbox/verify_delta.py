"""Keep future revisions durably without applying noncontiguous deltas."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

import nats
import pymysql
from nats.js.api import ConsumerConfig, AckPolicy, StreamConfig
from nats_runtime import start_nats
from delta_inbox import InjectedFailure, accept, resolve
from outbox import body
from run_lab import read
from verify import interrupt, main


ATTENTION = Path(__file__).with_name("delta_attention.sql").read_text(encoding="utf-8")


def tally(db):
    row, = read(db, "SELECT last_applied,total_units FROM tally WHERE id=203")
    return row


def competing_reviews(cfg):
    ready = Barrier(2)

    def submit(units):
        with closing(pymysql.connect(**cfg)) as db:
            ready.wait(timeout=5)
            return units, resolve(db, 203, 5, (7, 70), units)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(pool.map(submit, (7, 70)))
    winner, = [u for u, result in results.items() if result == ("RESOLVED", (5, 6))]
    loser, = set(results) - {winner}
    assert results[loser] == ("DECIDED", ())
    return winner, loser


async def prove_review(cfg, fetch, handled, sub):
    candidates = (3, 30, 300)
    with closing(pymysql.connect(**cfg)) as db:
        await handled(db, 203, 3, 3, ("BUFFERED", ()))
        msg = await fetch(203, 3, 30)
        assert accept(db, msg.data) == ("CONFLICT", ())
        # Commit the conflict, then deliberately leave this delivery unacknowledged.
    with closing(pymysql.connect(**cfg)) as db:
        again, = await sub.fetch(1, timeout=8)
        assert again.metadata.sequence.stream == msg.metadata.sequence.stream
        assert again.metadata.num_delivered == 2
        assert accept(db, again.data) == ("CONFLICT", ())
        await again.ack_sync(timeout=2)
        assert read(db, "SELECT seq,units FROM delta_conflict WHERE id=203") == ((3, 30),)
        await handled(db, 203, 4, 6, ("BUFFERED", ()))
        await handled(db, 203, 5, 7, ("BUFFERED", ()))
        await handled(db, 203, 5, 70, ("CONFLICT", ()))
        await handled(db, 203, 6, 8, ("BUFFERED", ()))
        await handled(db, 203, 1, 4, ("APPLIED", (1,)))
        assert resolve(db, 203, 3, (3, 30), 30) == ("NOT_NEXT", ())
        await handled(db, 203, 2, 5, ("APPLIED", (2,)))
        assert tally(db) == (2, 9)
        assert (await sub.consumer_info()).num_ack_pending == 0
        assert read(db, ATTENTION, (203,)) == (
            (3, 3, 30, None, "REVIEW"), (5, 7, 70, None, "WAIT_TURN"))
        print("PASS conflict redelivered once, pending ACK=0, shipment=203 last=2 total=9")

        await handled(db, 203, 3, 300, ("CONFLICT", ()))
        assert resolve(db, 203, 3, (3, 30), 30) == ("STALE", ())
        assert read(db, ATTENTION, (203,))[:2] == (
            (3, 3, 30, None, "REVIEW"), (3, 3, 300, None, "REVIEW"))
        try:
            resolve(db, 203, 3, candidates, 99)
        except ValueError:
            pass
        else:
            raise AssertionError("quantity outside the reviewed set")
        try:
            resolve(db, 203, 3, candidates, 30, fault=True)
        except InjectedFailure:
            pass
        else:
            raise AssertionError("expected injected rollback")

    with closing(pymysql.connect(**cfg)) as db:
        assert tally(db) == (2, 9)
        assert not read(db, "SELECT * FROM delta_review")
        print("PASS stale review and unknown units rejected, rollback last=2 total=9 decisions=0")
        assert resolve(db, 203, 3, candidates, 30) == ("RESOLVED", (3, 4))
        assert tally(db) == (4, 45)
        assert read(db, "SELECT units FROM received WHERE id=203 AND seq=3") == ((3,),)
        assert resolve(db, 203, 3, (300, 3, 30), 30) == ("REPLAY", ())
        await handled(db, 203, 3, 3, ("DISMISSED", ()))
        await handled(db, 203, 3, 30, ("REPLAY", ()))
        await handled(db, 203, 3, 31, ("CONFLICT", ()))
        assert resolve(db, 203, 3, candidates, 30) == ("REPLAY", ())
        assert resolve(db, 203, 3, (*candidates, 31), 31) == ("DECIDED", ())
        assert read(db, "SELECT units FROM delta_conflict WHERE id=203 AND seq=3 ORDER BY units") == (
            (30,), (31,), (300,))
        assert tally(db) == (4, 45)
        assert read(db, ATTENTION, (203,)) == (
            (3, 3, 31, 30, "LATE"), (5, 7, 70, None, "REVIEW"))
        print("PASS chose 30, applied 3+4, held 5+6, late 31 recorded, last=4 total=45")

    winner, loser = await asyncio.to_thread(competing_reviews, cfg)
    with closing(pymysql.connect(**cfg)) as db:
        assert read(db, "SELECT seq,chosen FROM delta_review WHERE id=203 ORDER BY seq") == (
            (3, 30), (5, winner))
        assert resolve(db, 203, 5, (7, 70), winner) == ("REPLAY", ())
        await handled(db, 203, 5, loser, ("DISMISSED", ()))
        await handled(db, 203, 5, winner, ("REPLAY", ()))
        assert tally(db) == (6, 45 + winner + 8)
        assert resolve(db, 201, 3, (3, 30), 30) == ("ALREADY_APPLIED", ())
        assert read(db, "SELECT * FROM tally WHERE id<>203 ORDER BY id") == ((201, 3, 12), (202, 1, 2))
        assert read(db, ATTENTION, (201,)) == ((3, 3, 30, 3, "LATE"),)
        assert read(db, ATTENTION, (203,)) == ((3, 3, 31, 30, "LATE"),)
        print("PASS review queue: seq=5 WAIT_TURN -> REVIEW -> cleared, seq=3 LATE applied=30 new=31")
        info = await sub.consumer_info()
        assert info.num_ack_pending == info.num_pending == 0
        print(f"PASS concurrent seq=5 decisions=1 winner={winner} last=6 total={53 + winner} pending ACK=0")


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
        read(db, "CREATE TABLE delta_review(id BIGINT NOT NULL,seq BIGINT NOT NULL,"
                 "candidates JSON NOT NULL,chosen BIGINT NOT NULL,PRIMARY KEY(id,seq)) ENGINE=InnoDB")
        read(db, "INSERT INTO tally VALUES (201,0,0),(202,0,0),(203,0,0)")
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
            assert read(db, "SELECT * FROM tally WHERE id<>203 ORDER BY id") == ((201, 3, 12), (202, 1, 2))
            assert read(db, "SELECT * FROM delta_conflict") == ((201, 3, 30),)
            assert (await js.consumer_info(stream, durable)).num_ack_pending == 0
            print("201 receives 3,1,2: pending 3 survives new DB connection; tally=0,4,12")
            print("failed 2 rolled back before NAK; actual replay applies 2 and 3; conflict doesn't add; 202=2")
        await prove_review(cfg, fetch, handled, sub)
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
