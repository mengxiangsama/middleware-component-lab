"""Real loopback disconnects around JetStream persistence, with an ID collision control."""
import asyncio
from contextlib import closing
import json
from urllib.parse import urlparse
from uuid import uuid4

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType, StreamConfig
import pymysql

from verify import HERE, INITIAL, KEY, SKU, isolated_redis, publish, snapshot, sql, tx
from verify_jetstream import (
    DURABLE, STREAM, SUBJECT, PublicationConflict, connect, consume, headers_for,
    payload, pending, run_jetstream, send_pending, start_nats,
)


async def interrupted(url, db, row, *, after_store):
    """One local publishing connection, one HPUB, no other subscriptions or traffic."""
    target = urlparse(url)
    assert target.hostname == "127.0.0.1"
    accepted = asyncio.get_running_loop().create_future()

    def accept(reader, writer):
        if accepted.done():
            writer.close()
        else:
            accepted.set_result((reader, writer))

    async def on_error(exc):
        # The expected EOF is checked via client state and the observed cut below.
        if not isinstance(exc, nats.errors.UnexpectedEOF):
            errors.append(type(exc).__name__)

    errors = []
    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        client = asyncio.create_task(nats.connect(
            f"nats://127.0.0.1:{port}", allow_reconnect=False, connect_timeout=2, error_cb=on_error))
        worker, downstream = await asyncio.wait_for(accepted, 3)
    finally:
        server.close()
    broker, upstream = await asyncio.open_connection("127.0.0.1", target.port)
    cuts = []

    async def forward():
        while line := await worker.readline():
            if line.startswith(b"HPUB "):
                assert line.split()[1].decode() == SUBJECT
                packet = await worker.readexactly(int(line.split()[-1]) + 2)
                assert packet.endswith(b"\r\n\r\n" + payload(row) + b"\r\n")
                if not after_store:
                    cuts.append("unsent")
                    downstream.close()
                    upstream.close()
                    return
                line += packet
            upstream.write(line)
            await upstream.drain()

    async def reply():
        while line := await broker.readline():
            if line.startswith(b"MSG "):
                body = await broker.readexactly(int(line.split()[-1]) + 2)
                ack = json.loads(body)
                assert after_store and ack["stream"] == STREAM and not ack.get("duplicate")
                cuts.append(ack["seq"])
                downstream.close()
                upstream.close()
                return
            downstream.write(line)
            await downstream.drain()

    tasks = [asyncio.create_task(forward()), asyncio.create_task(reply())]
    nc = None
    try:
        nc = await asyncio.wait_for(client, 4)
        try:
            await send_pending(nc.jetstream(), db, row)
        except (nats.errors.TimeoutError, nats.errors.ConnectionClosedError):
            assert nc.is_closed and not errors, errors
        else:
            raise AssertionError("disconnected publisher recorded a success")
    finally:
        downstream.close()
        upstream.close()
        if nc is not None:
            await nc.close()
        await asyncio.wait_for(asyncio.gather(*tasks), 3)
        await asyncio.gather(downstream.wait_closed(), upstream.wait_closed(), server.wait_closed())
    assert pending(db) == (row,)
    cut, = cuts
    return cut


async def prove_disconnect(config, root, redis_binary, nats_binary):
    lua = (HERE / "stock_view.lua").read_text()
    with closing(pymysql.connect(**config)) as writer, closing(pymysql.connect(**config)) as reader, \
            isolated_redis(redis_binary, root) as cache, \
            start_nats(nats_binary, root / "tcp-store", "disconnect") as url:
        for name in ("schema.sql", "jetstream-relay.sql"):
            for stmt in (HERE / name).read_text().strip().rstrip(";").split(";"):
                sql(writer, stmt)
        sql(writer, "INSERT INTO sku_stock_view VALUES (%s,%s,1,7)", (SKU, INITIAL))
        token = uuid4().hex
        assert cache.eval(lua, 1, KEY, "begin", token) == ["LOAD", token]
        assert cache.eval(lua, 1, KEY, "fill", token, str(INITIAL), "1", "7", "90000") == ["APPLIED"]
        expires = cache.pexpiretime(KEY)
        assert expires > 0

        def view(row):
            hit = cache.eval(lua, 1, KEY, "begin", uuid4().hex)
            assert hit == ["HIT", *map(str, row)], hit
            assert cache.pexpiretime(KEY) == expires

        def change(listed, units):
            with tx(writer):
                row = (publish(writer, listed, units), listed, units)
            assert snapshot(reader) == row
            return row

        async with await connect(url) as nc:
            js = nc.jetstream()
            await js.add_stream(StreamConfig(name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE,
                                             duplicate_window=60.0))
            sub = await js.pull_subscribe(SUBJECT, stream=STREAM, durable=DURABLE, config=ConsumerConfig(
                durable_name=DURABLE, filter_subject=SUBJECT, ack_policy=AckPolicy.EXPLICIT, ack_wait=10))

            async def deliver(row, seq):
                ack = await send_pending(js, reader, row)
                assert not ack.duplicate and ack.seq == seq
                await consume(sub, cache, lua, row, seq, "APPLIED")
                view(row)

            first = change(0, 0)
            assert await interrupted(url, reader, first, after_store=False) == "unsent"
            assert (await js.stream_info(STREAM)).state.messages == 0
            view((INITIAL, 1, 7))
            await deliver(first, 1)
            assert pending(reader) == ()
            print("PASS TCP before store: pending=1 stream=0, retry seq=1, Redis off/0")

            second = change(1, 3)
            await deliver(second, 2)
            third = change(0, 0)
            assert await interrupted(url, reader, third, after_store=True) == 3
            assert (await js.get_msg(STREAM, seq=3)).data == payload(third)
            view(second)
            await consume(sub, cache, lua, third, 3, "APPLIED")
            view(third)
            assert pending(reader) == (third,)
            ack = await send_pending(js, reader, third)
            assert ack.duplicate and ack.seq == 3 and pending(reader) == ()
            assert (await js.stream_info(STREAM)).state.messages == 3
            print("PASS TCP after store: Redis off/0 while pending=1, matched duplicate seq=3, pending=0")

            fourth = change(1, 3)
            await deliver(fourth, 4)
            fifth = change(0, 0)
            wrong = (fifth[0], 1, 7)
            bad = await js.publish(SUBJECT, payload(wrong), headers=headers_for(fifth))
            assert bad.seq == 5 and not bad.duplicate
            await consume(sub, cache, lua, wrong, 5, "APPLIED")
            dup = await js.publish(SUBJECT, payload(fifth), headers=headers_for(fifth))
            assert dup.duplicate and dup.seq == 5
            assert (await js.get_msg(STREAM, seq=5)).data == payload(wrong)
            try:
                await send_pending(js, reader, fifth)
            except PublicationConflict:
                assert pending(reader) == (fifth,)
            else:
                raise AssertionError("same ID, different stock was marked sent")
            assert cache.eval(lua, 1, KEY, "event", "", *map(str, fifth)) == ["CONFLICT"]
            view(wrong)
            print("PASS ID collision: duplicate seq=5, MySQL off/0 pending, Redis on/7 CONFLICT")

            # Operator repair with the normal relay paused. Keep the bad revision for audit.
            with tx(writer):
                locked = sql(writer, """SELECT revision,listed,available FROM sku_stock_view
                                        WHERE sku_id=%s FOR UPDATE""", (SKU,))
                assert locked == (fifth,)
                repair = (publish(writer, 0, 0), 0, 0)
            await deliver(repair, 6)
            assert snapshot(reader) == repair and pending(reader) == (fifth,)
            assert cache.eval(lua, 1, KEY, "event", "", *map(str, wrong)) == ["STALE"]
            view(repair)
            sent = sql(reader, "SELECT revision FROM sku_stock_published WHERE sku_id=%s ORDER BY revision",
                       (SKU,))
            assert sent == tuple((v[0],) for v in (first, second, third, fourth, repair))
            state = await sub.consumer_info()
            assert state.num_pending == state.num_ack_pending == 0
            assert (await js.stream_info(STREAM)).state.messages == 6
            print("PASS higher revision: seq=6 Redis off/0, replay STALE, expiry fixed, sent=5 conflict=1")


if __name__ == "__main__":
    run_jetstream(prove_disconnect)
