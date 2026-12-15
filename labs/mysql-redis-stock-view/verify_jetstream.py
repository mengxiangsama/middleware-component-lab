"""Stock display: durable pending row, real Broker restart, and versioned Redis projection."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import signal
import socket
import sys
from urllib.parse import urlparse
from uuid import uuid4

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType, StreamConfig
from nats_runtime import start_nats
import pymysql

from verify import HERE, INITIAL, KEY, SKU, fixture, isolated_redis, publish, snapshot, sql, tx

SUBJECT, STREAM, DURABLE = "stock.snapshot", "STOCK_LAB", "stock_display"


def pending(db):
    return sql(db, """
        SELECT o.revision,o.listed,o.available
        FROM sku_stock_outbox o
        LEFT JOIN sku_stock_published p USING (sku_id,revision)
        WHERE o.sku_id=%s AND p.revision IS NULL
        ORDER BY o.revision LIMIT 10
    """, (SKU,))


def payload(row):
    revision, listed, units = row
    # Decimal string avoids loss in JS consumers and Redis Lua.
    return json.dumps([SKU, str(revision), listed, units], separators=(",", ":")).encode()


def headers_for(row):
    return {"Nats-Msg-Id": f"{SKU}:{row[0]}"}


class PublicationConflict(ValueError):
    """The stream's original event cannot certify this Outbox row."""


async def send_pending(js, db, row):
    body = payload(row)
    event_id = headers_for(row)["Nats-Msg-Id"]
    ack = await js.publish(SUBJECT, body, headers=headers_for(row), stream=STREAM, timeout=3)
    if ack.stream != STREAM or type(ack.seq) is not int or ack.seq <= 0:
        raise PublicationConflict("unexpected stream or sequence")
    if ack.duplicate:
        # Deduplication matches IDs, not bodies. A failed lookup also leaves the row pending.
        stored = await js.get_msg(STREAM, seq=ack.seq)
        if (stored.seq != ack.seq or stored.subject != SUBJECT
                or (stored.headers or {}).get("Nats-Msg-Id") != event_id or stored.data != body):
            raise PublicationConflict("duplicate ID does not match the stored stock event")
    sql(db, "INSERT INTO sku_stock_published VALUES (%s,%s)", (SKU, row[0]))
    return ack


async def relay(js, db):
    # Single publisher for this fixture. SQL results are from committed rows.
    return [(await send_pending(js, db, row)).seq for row in pending(db)]


async def connect(url):
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    version = nc.connected_server_version
    assert (version.major, version.minor, version.patch) == (2,15,3), version
    return nc


async def consume(sub, cache, lua, expected, sequence, status, deliveries=1, ack=True):
    msg, = await sub.fetch(1, timeout=6)
    assert msg.data == payload(expected)
    assert msg.metadata.sequence.stream == sequence and msg.metadata.num_delivered == deliveries
    sku, revision, listed, units = json.loads(msg.data)
    assert sku == SKU and isinstance(revision,str)
    assert cache.eval(lua, 1, KEY, "event", "", revision, str(listed), str(units)) == [status]
    if ack:
        await msg.ack_sync(timeout=2)


async def prove(config, root, redis_binary, nats_binary):
    lua = (HERE/"stock_view.lua").read_text()
    with closing(pymysql.connect(**config)) as writer, closing(pymysql.connect(**config)) as reader, \
            isolated_redis(redis_binary, root) as cache:
        for name in ("schema.sql", "jetstream-relay.sql"):
            for stmt in (HERE/name).read_text().strip().rstrip(";").split(";"):
                sql(writer, stmt)
        sql(writer, "INSERT INTO sku_stock_view VALUES (%s,%s,1,7)", (SKU, INITIAL))

        def fill():
            token = uuid4().hex
            assert cache.eval(lua, 1, KEY, "begin", token) == ["LOAD",token]
            rev, listed, units = snapshot(reader)
            assert cache.eval(lua, 1, KEY, "fill", token, str(rev), str(listed), str(units),
                              "90000") == ["APPLIED"]

        def view(rev, listed, units):
            hit = cache.eval(lua, 1, KEY, "begin", uuid4().hex)
            assert hit == ["HIT", str(rev), str(listed), str(units)], hit

        fill()
        with start_nats(nats_binary, root/"stock-broker", "first") as url:
            nc = await connect(url)
            try:
                js = nc.jetstream()
                await js.add_stream(StreamConfig(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE))
                sub = await js.pull_subscribe(SUBJECT, stream=STREAM, durable=DURABLE, config=ConsumerConfig(
                    durable_name=DURABLE, filter_subject=SUBJECT, ack_policy=AckPolicy.EXPLICIT,
                    ack_wait=1.5, max_ack_pending=1))
                with tx(writer):
                    stock_rev = publish(writer, 1, 3)
                old = (stock_rev,1,3)
                old_seq, = await relay(js, reader)
                await consume(sub, cache, lua, old, old_seq, "APPLIED")
                view(*old)
            finally:
                await nc.close()
        old_endpoint = urlparse(url)
        try:
            with socket.create_connection((old_endpoint.hostname,old_endpoint.port), timeout=1):
                raise AssertionError("fixture Broker is still accepting connections")
        except ConnectionRefusedError:
            pass

        # Source can still commit while Broker is gone; uncommitted candidates are not published.
        writer.begin()
        try:
            revoked = publish(writer, 0, 0)
            assert pending(reader) == ()
        finally:
            writer.rollback()
        assert snapshot(reader) == old and pending(reader) == ()
        with tx(writer):
            rev = publish(writer, 0, 0)
        assert rev == revoked and rev == stock_rev+1
        delist = (rev,0,0)
        assert snapshot(reader) == delist and pending(reader) == (delist,)
        view(*old)
        print(f"Broker stopped: revision {rev} MySQL off/0, Redis on/3, exactly one unsent row")

        with start_nats(nats_binary, root/"stock-broker", "second") as url:
            nc = await connect(url)
            try:
                js = nc.jetstream()
                assert (await js.stream_info(STREAM)).state.last_seq == old_seq
                sub = await js.pull_subscribe(SUBJECT, stream=STREAM, durable=DURABLE)
                deadline_before = cache.pexpiretime(KEY)
                assert deadline_before > 0
                seq, = await relay(js, reader)
                assert seq == old_seq+1 and pending(reader) == ()
                await consume(sub, cache, lua, delist, seq, "APPLIED", ack=False)
                view(*delist)
                await consume(sub, cache, lua, delist, seq, "DUPLICATE", deliveries=2)
                # Publish the original old payload again without its previous broker dedup ID.
                stale = await js.publish(SUBJECT, payload(old), timeout=3)
                assert not stale.duplicate and stale.seq == seq+1
                await consume(sub, cache, lua, old, stale.seq, "STALE")
                view(*delist)
                assert cache.pexpiretime(KEY) == deadline_before
                assert cache.delete(KEY) == 1
                cold = await js.publish(SUBJECT, payload(old), timeout=3)
                assert cold.seq == stale.seq+1
                await consume(sub, cache, lua, old, cold.seq, "COLD")
                assert not cache.exists(KEY)
                fill()
                view(*delist)
                assert (await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0
                assert sql(reader, "SELECT revision FROM sku_stock_published ORDER BY revision") == (
                    (stock_rev,), (rev,))
                print(f"Broker resumed: sequences {old_seq}/{seq}, actual second delivery of {seq} "
                      f"was DUPLICATE; old copies {stale.seq}/{cold.seq} STALE/COLD; "
                      "original TTL unchanged; primary refill off/0; no pending source rows")
            finally:
                await nc.close()


async def discard_puback(publisher, observer, row):
    # Send the same headers and bytes through the real broker, but route the
    # response to the test observer, not to the publishing worker. Not a TCP
    # proxy: the test deliberately discards a real PubAck at the reply boundary.
    inbox = observer.new_inbox()
    siphon = await observer.subscribe(inbox)
    await observer.flush(timeout=2)
    try:
        await publisher.publish(SUBJECT, payload(row), reply=inbox, headers=headers_for(row))
        ack = json.loads((await siphon.next_msg(timeout=3)).data)
        assert ack["stream"] == STREAM and ack["seq"] > 0 and not ack.get("duplicate"), ack
        return ack["seq"]
    finally:
        await siphon.unsubscribe()


async def prove_lost_puback(config, root, redis_binary, nats_binary):
    window = 3.0
    lua = (HERE/"stock_view.lua").read_text()
    with closing(pymysql.connect(**config)) as writer, closing(pymysql.connect(**config)) as reader, \
            isolated_redis(redis_binary, root) as cache, start_nats(nats_binary, root/"puback-store", "puback") as url:
        for name in ("schema.sql", "jetstream-relay.sql"):
            for stmt in (HERE/name).read_text().strip().rstrip(";").split(";"):
                sql(writer, stmt)
        sql(writer, "INSERT INTO sku_stock_view VALUES (%s,%s,1,7)", (SKU, INITIAL))
        token = uuid4().hex
        assert cache.eval(lua, 1, KEY, "begin", token) == ["LOAD", token]
        rev, listed, units = snapshot(reader)
        assert cache.eval(lua, 1, KEY, "fill", token, str(rev), str(listed), str(units), "90000") == ["APPLIED"]
        expires = cache.pexpiretime(KEY)
        assert expires > 0

        def view(expected):
            rev, listed, units = expected
            assert cache.eval(lua, 1, KEY, "begin", uuid4().hex) == ["HIT", str(rev), str(listed), str(units)]
            assert cache.pexpiretime(KEY) == expires

        tap = await connect(url)
        try:
            js = tap.jetstream()
            await js.add_stream(StreamConfig(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE,
                                             duplicate_window=window))
            sub = await js.pull_subscribe(SUBJECT, stream=STREAM, durable=DURABLE, config=ConsumerConfig(
                durable_name=DURABLE, filter_subject=SUBJECT, ack_policy=AckPolicy.EXPLICIT, ack_wait=5))
            async def orphaned(row):
                first_worker = await connect(url)
                try:
                    seq = await discard_puback(first_worker, tap, row)
                    assert (await js.get_msg(STREAM, seq=seq)).data == payload(row)
                    assert pending(reader) == (row,) and snapshot(reader) == row
                    return seq
                finally:
                    # A new connection will retry from persisted SQL state.
                    await first_worker.close()

            with tx(writer):
                within = (publish(writer, 0, 0), 0, 0)
            view((INITIAL, 1, 7))
            already_stored = await orphaned(within)
            await consume(sub, cache, lua, within, already_stored, "APPLIED")
            view(within)
            replacement = await connect(url)
            try:
                row, = pending(reader)
                got = await send_pending(replacement.jetstream(), reader, row)
                assert got.duplicate and got.seq == already_stored and pending(reader) == ()
                assert (await js.stream_info(STREAM)).state.messages == 1
                print(f"in window: one stored delist, undispatched PubAck keeps pending; retry duplicate seq={got.seq}")
                with tx(writer):
                    stock = (publish(writer, 1, 3), 1, 3)
                seq, = await relay(replacement.jetstream(), reader)
                await consume(sub, cache, lua, stock, seq, "APPLIED")
                view(stock)
                with tx(writer):
                    outside = (publish(writer, 0, 0), 0, 0)
                already_stored = await orphaned(outside)
                await consume(sub, cache, lua, outside, already_stored, "APPLIED")
                view(outside)
                # Real expiry, not replacing the original business ID with a new one.
                await asyncio.sleep(window + .7)
                row, = pending(reader)
                got = await send_pending(replacement.jetstream(), reader, row)
                assert not got.duplicate and got.seq == already_stored + 1 and pending(reader) == ()
                await consume(sub, cache, lua, outside, got.seq, "DUPLICATE")
                stale = await js.publish(SUBJECT, payload(stock), timeout=3)
                await consume(sub, cache, lua, stock, stale.seq, "STALE")
                view(outside)
                assert (await js.stream_info(STREAM)).state.messages == 5
                assert (await js.consumer_info(STREAM, DURABLE)).num_ack_pending == 0
                assert sql(reader, "SELECT revision FROM sku_stock_published ORDER BY revision") == (
                    (within[0],), (stock[0],), (outside[0],))
                print(f"after window: same delist stored twice ({already_stored}/{got.seq}); Redis DUPLICATE, "
                      f"old stock {stale.seq} STALE; stock stays off/0, fixed TTL, only 3 sent source rows")
            finally:
                await replacement.close()
        finally:
            await tap.close()


def run_jetstream(check):
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    server, base, lib, redis_binary, nats_binary = (Path(x).resolve() for x in sys.argv[1:6])

    def exercise(config, data):
        with closing(pymysql.connect(**config)) as admin:
            assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
            sql(admin, "CREATE DATABASE lab")
        asyncio.run(check(dict(config, database="lab"), data.parent, redis_binary, nats_binary))

    fixture["main"](server, base, lib, exercise=exercise)


if __name__ == "__main__":
    mode = sys.argv[6:]
    assert mode in ([], ["--jetstream-puback"])
    run_jetstream(prove_lost_puback if mode else prove)
