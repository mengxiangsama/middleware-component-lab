"""Real MySQL source and consumer schemas plus real JetStream, no production inputs."""
import asyncio
import hashlib
import json
import signal
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import nats
import pymysql
from nats_runtime import start_nats
from nats.js.api import AckPolicy, ConsumerConfig, StreamConfig
from run_lab import read
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
CLAIM, CONFIRM = ((HERE / f"{name}.sql").read_text() for name in ("claim", "confirm"))
SUBJECT, STREAM, DURABLE = "shipments.dispatched", "SHIPMENTS_LAB", "dispatch_projection"
EVENT = "shipment-dispatched:201"
DEDUP_WINDOW = 5


def body(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def transaction(db, action):
    db.begin()
    try:
        value = action()
        db.commit()
        return value
    except BaseException:
        db.rollback()
        raise


def stage_dispatch(db, shipment, fail=False):
    """Update business row and insert event within a caller-owned transaction."""
    with db.cursor() as cur:
        if not cur.execute("UPDATE shipment SET state='DISPATCHED' WHERE shipment_id=%s AND state='PACKED'",
                           (shipment,)):
            return False
        cur.execute("SELECT packages * units_per_package FROM shipment WHERE shipment_id=%s", (shipment,))
        quantity, = cur.fetchone()
        event = f"shipment-dispatched:{shipment}"
        data = body(dict(event_id=event, shipment_id=shipment, quantity=quantity))
        cur.execute("INSERT INTO shipment_outbox(event_id,shipment_id,payload) VALUES(%s,%s,%s)",
                    (event, shipment, data.decode()))
        if fail:
            raise RuntimeError("before dispatch commit")
        return True


def record_dispatch(db, shipment, fail=False):
    return transaction(db, lambda: stage_dispatch(db, shipment, fail))


def lock_claim(db, worker, now, duration=10):
    """Caller provides a short transaction; no broker I/O occurs inside it."""
    with db.cursor() as cur:
        cur.execute(CLAIM, (now,))
        row = cur.fetchone()
        if not row:
            return None
        event, payload, generation = row
        next_gen = generation+1
        cur.execute("UPDATE shipment_outbox SET owner=%s,lease_until=%s,generation=%s WHERE event_id=%s",
                    (worker, now+duration, next_gen, event))
        return event, body(json.loads(payload)), worker, next_gen


def claim(db, worker, now):
    return transaction(db, lambda: lock_claim(db,worker,now))


def confirm(db, ticket):
    eid, _, owner, gen = ticket
    with db.cursor() as cur:
        return cur.execute(CONFIRM,(eid,owner,gen)) == 1


def project(db, payload, fail=False):
    data = json.loads(payload)
    eid, shipment, qty = (data[key] for key in ("event_id","shipment_id","quantity"))
    if type(shipment) is not int or type(qty) is not int or qty<=0 or eid != f"shipment-dispatched:{shipment}":
        raise ValueError("invalid event contract")

    def action():
        with db.cursor() as cur:
            try:
                cur.execute("INSERT INTO inbox VALUES(%s,%s,%s)",(eid,shipment,qty))
            except pymysql.err.IntegrityError as error:
                if error.args[0] != 1062:
                    raise
                cur.execute("SELECT shipment_id,quantity FROM inbox WHERE event_id=%s FOR UPDATE",(eid,))
                if cur.fetchone() == (shipment,qty):
                    return "duplicate"
                payload_hash = hashlib.sha256(body(data)).hexdigest()
                cur.execute("INSERT INTO event_conflict VALUES(%s,%s,%s) "
                            "ON DUPLICATE KEY UPDATE conflicting_quantity=event_conflict.conflicting_quantity",
                            (eid,payload_hash,qty))
                return "quarantined"
            if fail:
                raise RuntimeError("after inbox write")
            cur.execute("INSERT INTO dispatched_units VALUES(%s,%s)",(shipment,qty))
            return "applied"

    return transaction(db,action)


def seed(config):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(),@@default_storage_engine")
        assert cur.fetchone() == ("8.0.46","InnoDB")
        for role in ("writer","reader"):
            schema = f"outbox_{role}"
            cur.execute(f"CREATE DATABASE {schema}")
            db.select_db(schema)
            for ddl in (HERE/f"schema-{role}.sql").read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        db.select_db("outbox_writer")
        cur.executemany("INSERT INTO shipment VALUES(%s,'PACKED',3,4)",[(201,),(202,)])
    return dict(config,database="outbox_writer"),dict(config,database="outbox_reader")


def publisher(config):
    db = pymysql.connect(**config)
    with db.cursor() as cur:
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    return db


async def publish(js,ticket):
    eid, data, _, _ = ticket
    return await js.publish(SUBJECT,data,headers={"Nats-Msg-Id":eid},timeout=2)


async def prove(url,config):
    writer,reader = seed(config)
    nc = await nats.connect(url,connect_timeout=2,allow_reconnect=False)
    try:
        version=nc.connected_server_version
        assert (version.major,version.minor,version.patch)==(2,15,3),version
        js=nc.jetstream()
        await js.add_stream(StreamConfig(name=STREAM,subjects=[SUBJECT],duplicate_window=DEDUP_WINDOW))
        sub=await js.pull_subscribe(SUBJECT,stream=STREAM,durable=DURABLE,
                                    config=ConsumerConfig(durable_name=DURABLE,filter_subject=SUBJECT,
                                                          ack_policy=AckPolicy.EXPLICIT,ack_wait=1.2,
                                                          max_ack_pending=1))
        with closing(publisher(writer)) as w, closing(pymysql.connect(**writer)) as source_obs:
            assert record_dispatch(w,201)
            assert not record_dispatch(w,201)
            try:
                record_dispatch(w,202,fail=True)
            except RuntimeError as ex:
                assert str(ex)=="before dispatch commit"
            else:
                raise AssertionError("expected source rollback")
            assert read(source_obs,"SELECT shipment_id,state FROM shipment ORDER BY shipment_id")==(
                (201,"DISPATCHED"),(202,"PACKED"))
            assert read(source_obs,"SELECT event_id,shipment_id FROM shipment_outbox")==((EVENT,201),)
            with closing(publisher(writer)) as other:
                w.begin()
                try:
                    first=lock_claim(w,"worker-a",100)
                    assert first and first[3]==1
                    assert claim(other,"overlapping-worker",100) is None
                finally:
                    w.commit()
                assert claim(other,"too-early",109) is None
            ack1=await publish(js,first)
            assert ack1.seq>0 and not ack1.duplicate
            dedup_started=time.monotonic()
            # Stop this connection without recording the already received broker confirmation.
        with closing(publisher(writer)) as w, closing(pymysql.connect(**reader)) as sink, \
             closing(pymysql.connect(**reader)) as sink_obs:
            assert read(w,"SELECT sent,owner,generation FROM shipment_outbox")==((0,"worker-a",1),)
            second=claim(w,"worker-b",110)
            assert second and second[0:2]==first[0:2] and second[3]==2
            assert not confirm(w,first)
            ack2=await publish(js,second)
            assert ack2.duplicate and ack2.seq==ack1.seq
            first_delivery,=await sub.fetch(1,timeout=5)
            assert first_delivery.metadata.sequence.stream==ack1.seq
            assert first_delivery.metadata.num_delivered==1
            try:
                project(sink,first_delivery.data,fail=True)
            except RuntimeError as ex:
                assert str(ex)=="after inbox write"
            else:
                raise AssertionError("expected sink rollback")
            assert read(sink_obs,"SELECT * FROM inbox")==()
            assert read(sink_obs,"SELECT * FROM dispatched_units")==()
            await first_delivery.nak(delay=.15)
            delivered,=await sub.fetch(1,timeout=5)
            assert delivered.metadata.sequence.stream==ack1.seq and delivered.metadata.num_delivered==2
            assert project(sink,delivered.data)=="applied"
            assert read(sink_obs,"SELECT * FROM dispatched_units")==((201,12),)
            # Deliberately do not ACK the committed delivery.
            retried,=await sub.fetch(1,timeout=5)
            assert retried.metadata.sequence.stream==ack1.seq and retried.metadata.num_delivered==3
            assert project(sink,retried.data)=="duplicate"
            await retried.ack_sync(timeout=2)
            # Broker's five-second idempotence is not the business retention window.
            await asyncio.sleep(max(0,DEDUP_WINDOW+1-(time.monotonic()-dedup_started)))
            third=claim(w,"worker-c",120)
            assert third and third[0:2]==first[0:2] and third[3]==3
            assert not confirm(w,second)
            ack3=await publish(js,third)
            assert not ack3.duplicate and ack3.seq!=ack1.seq
            assert confirm(w,third)
            assert claim(w,"next-after-sent",999) is None
            post_window,=await sub.fetch(1,timeout=5)
            assert post_window.metadata.sequence.stream==ack3.seq and post_window.metadata.num_delivered==1
            assert project(sink,post_window.data)=="duplicate"
            await post_window.ack_sync(timeout=2)
            # A malformed replay is not silently treated as an equivalent one.
            conflict=await js.publish(SUBJECT,body(dict(event_id=EVENT,shipment_id=201,quantity=99)),timeout=2)
            msg,=await sub.fetch(1,timeout=5)
            assert msg.metadata.sequence.stream==conflict.seq
            assert project(sink,msg.data)=="quarantined"
            await msg.ack_sync(timeout=2)
            assert read(sink_obs,"SELECT shipment_id,quantity FROM inbox")==((201,12),)
            assert read(sink_obs,"SELECT * FROM dispatched_units")==((201,12),)
            assert read(sink_obs,"SELECT event_id,conflicting_quantity FROM event_conflict")==((EVENT,99),)
            assert read(w,"SELECT sent,owner,generation FROM shipment_outbox")==((1,None,3),)
            assert (await js.consumer_info(STREAM,DURABLE)).num_ack_pending==0
            print(f"PASS: source committed 12 units; publisher sequence {ack1.seq}/{ack2.seq}/{ack3.seq}; "
                  "generation 1/2 cannot confirm 3")
            print("consumer: rollback then applied 12 once; same/new stream sequence duplicate; "
                  "99-unit payload quarantined; Zero pending ACK")
    finally:
        await nc.close()


if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    server,base,lib,broker=(Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg,_data):
        with TemporaryDirectory(prefix="shipment-outbox-jetstream-") as temp:
            root=Path(temp)
            with start_nats(broker,root,"normal") as url:
                asyncio.run(prove(url,cfg))
        assert not root.exists()
        print("temporary JetStream store removed")

    main(server,base,lib,exercise=exercise)
