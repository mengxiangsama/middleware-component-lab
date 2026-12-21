"""Persist per-event publish backoff without holding locks across broker calls."""
import asyncio
import json
import signal
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import nats
import pymysql
from nats.js.api import StreamConfig
from nats.js.errors import NoStreamResponseError
from nats_runtime import start_nats
from outbox import HERE, body, confirm, project, publisher, record_dispatch, seed, transaction
from run_lab import read
from verify import interrupt, main

RETRY_DELAY = 10
MAX_FAILURES = 2


def claim(db, worker, now):
    def action():
        with db.cursor() as cur:
            cur.execute("""
                SELECT event_id,payload,generation FROM shipment_outbox
                WHERE sent=FALSE AND parked=FALSE AND retry_at<=%s AND lease_until<=%s
                ORDER BY retry_at,event_id LIMIT 1 FOR UPDATE SKIP LOCKED
            """, (now, now))
            row = cur.fetchone()
            if row is None:
                return None
            eid, payload, gen = row
            cur.execute("""
                UPDATE shipment_outbox SET owner=%s,lease_until=%s,generation=%s
                WHERE event_id=%s
            """, (worker, now+5, gen+1, eid))
            return eid, body(json.loads(payload)), worker, gen+1
    return transaction(db, action)


def defer(db, ticket, now):
    eid, _, owner, gen = ticket

    def action():
        with db.cursor() as cur:
            cur.execute("""
                SELECT failures FROM shipment_outbox
                WHERE event_id=%s AND sent=FALSE AND parked=FALSE AND owner=%s AND generation=%s
                FOR UPDATE
            """, (eid, owner, gen))
            row = cur.fetchone()
            if row is None:
                return False
            failures = row[0]+1
            parked = failures >= MAX_FAILURES
            cur.execute("""
                UPDATE shipment_outbox SET failures=%s,retry_at=%s,parked=%s,
                  last_failure='no-stream-response',owner=NULL,lease_until=0
                WHERE event_id=%s
            """, (failures, now if parked else now+RETRY_DELAY, parked, eid))
            return True
    return transaction(db, action)


def redrive(db, eid, expected_gen, now):
    """Call only after route repair/approval; stale approval cannot change a newer generation."""
    with db.cursor() as cur:
        return cur.execute("""
            UPDATE shipment_outbox SET parked=FALSE,failures=0,retry_at=%s,generation=generation+1
            WHERE event_id=%s AND generation=%s AND sent=FALSE AND parked=TRUE
        """, (now,eid,expected_gen)) == 1


def status(db):
    return read(db,"""
        SELECT shipment_id,sent,owner,generation,failures,retry_at,parked
        FROM shipment_outbox ORDER BY shipment_id
    """)


async def to_broker(js, ticket, subject, stream):
    eid, data, _, _ = ticket
    return await js.publish(subject,data,stream=stream,headers={"Nats-Msg-Id":eid},timeout=1)


async def missing_route(js, ticket):
    try:
        await to_broker(js,ticket,"dispatch.zone.a","ZONE_A")
    except NoStreamResponseError:
        return
    raise AssertionError("missing route unexpectedly accepted")


async def prove(url, cfg):
    writer, reader = seed(cfg)
    nc = await nats.connect(url,connect_timeout=2,allow_reconnect=False)
    try:
        version = nc.connected_server_version
        assert (version.major, version.minor, version.patch)==(2,15,3), version
        js = nc.jetstream()
        await js.add_stream(StreamConfig(name="ZONE_B",subjects=["dispatch.zone.b"]))
        b = await js.pull_subscribe("dispatch.zone.b",stream="ZONE_B",durable="project_b")
        with closing(publisher(writer)) as a, closing(publisher(writer)) as w, \
             closing(pymysql.connect(**reader)) as sink:
            read(a,(HERE/"retry-schedule.sql").read_text())
            assert record_dispatch(a,201) and record_dispatch(a,202)
            t1 = claim(a,"old-worker",100)
            assert t1[0].endswith(":201")
            await missing_route(js,t1)
            t2 = claim(w,"replacement",105)
            assert t2[0:2] == t1[0:2] and t2[3]==2
            assert not defer(a,t1,105)
            assert status(a)[0]==(201,0,"replacement",2,0,0,0)

            await missing_route(js,t2)
            assert defer(w,t2,105) and not defer(w,t2,105)
            assert status(a)[0]==(201,0,None,2,1,115,0)
            tb = claim(a,"healthy",106)
            assert tb[0].endswith(":202")
            ack = await to_broker(js,tb,"dispatch.zone.b","ZONE_B")
            assert not ack.duplicate and confirm(a,tb)
            msg, = await b.fetch(1,timeout=2)
            assert msg.metadata.sequence.stream==ack.seq and project(sink,msg.data)=="applied"
            await msg.ack_sync(timeout=2)
            assert claim(w,"poll",114) is None
            assert read(sink,"SELECT * FROM dispatched_units")==((202,12),)

            t3 = claim(w,"retry",115)
            assert t3[0:2]==t1[0:2] and t3[3]==3
            await missing_route(js,t3)
            assert defer(w,t3,115)
            assert status(a)[0]==(201,0,None,3,2,115,1)
            assert claim(a,"poll",999) is None

            await js.add_stream(StreamConfig(name="ZONE_A",subjects=["dispatch.zone.a"]))
            s = await js.pull_subscribe("dispatch.zone.a",stream="ZONE_A",durable="project_a")
            assert not redrive(a,t3[0],2,120)
            assert redrive(a,t3[0],3,120)
            assert not redrive(w,t3[0],3,120)
            t4 = claim(w,"approved",120)
            assert t4[0:2]==t1[0:2] and t4[3]==5
            ack = await to_broker(js,t4,"dispatch.zone.a","ZONE_A")
            msg, = await s.fetch(1,timeout=2)
            assert msg.metadata.sequence.stream==ack.seq and project(sink,msg.data)=="applied"
            await msg.ack_sync(timeout=2)
            replay = await to_broker(js,t4,"dispatch.zone.a","ZONE_A")
            assert replay.duplicate and replay.seq==ack.seq
            assert confirm(w,t4) and not defer(a,t3,121)
            assert status(a)==((201,1,None,5,0,120,0),(202,1,None,1,0,0,0))
            assert read(sink,"SELECT * FROM dispatched_units ORDER BY shipment_id")==((201,12),(202,12))
            print("PASS: 201 no route -> stale failure refused; retry due 115; 202 independently booked 12")
            print("PASS: 201 parked after second current-generation failure; repaired route + approved replay booked 12 once")
    finally:
        await nc.close()


if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    server,base,lib,broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(cfg,_data):
        with TemporaryDirectory(prefix="outbox-retry-") as temp:
            with start_nats(broker,Path(temp),"normal") as url:
                asyncio.run(prove(url,cfg))
        assert not Path(temp).exists()

    main(server,base,lib,exercise=exercise)
