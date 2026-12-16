"""Real InnoDB outbox and Redis damage, competing repair and bounded rereads."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
import time
from threading import Barrier
from uuid import uuid4

import pymysql

from verify import fixture, isolated_redis, sql
from verify_warehouse import EAST_START, HERE, KEY, change
from warehouse_reader import LUA, UnconfirmedStock, primary_rows, read_total


def expire_west(cache, key):
    # Real Redis field expiry. The rest of the hash, including its original TTL, survives.
    deadline = cache.execute_command("PEXPIRETIME", key)
    assert cache.execute_command("HPEXPIRE", key, 80, "FIELDS", 1, "west:q") == [1]
    until = time.monotonic() + 3
    while cache.hexists(key, "west:q"):
        if time.monotonic() >= until:
            raise AssertionError("west:q did not expire")
        time.sleep(0.01)
    assert cache.execute_command("PEXPIRETIME", key) == deadline
    assert cache.hmget(key, "ready", "west:r", "west:q", "total") == ["1", "2", None, "10"]


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE warehouse_repair")
    cfg = dict(config, database="warehouse_repair")
    with (closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader,
          isolated_redis(redis_binary, data.parent) as cache):
        for ddl in (HERE / "warehouse-schema.sql").read_text().split(";"):
            if ddl.strip():
                sql(writer, ddl)
        sql(writer, "INSERT INTO stock_by_warehouse VALUES (101,'east',%s,7),(101,'west',2,3)",
            (EAST_START,))
        assert reader.get_autocommit()

        def call(*args):
            return cache.eval(LUA, 1, KEY, *args)

        def primary(sku):
            return primary_rows(reader, sku)

        def event(wh, revision):
            row, = sql(reader, "SELECT warehouse,revision,units FROM warehouse_outbox "
                       "WHERE sku=101 AND warehouse=%s AND revision=%s", (wh, revision))
            return row

        def state():
            return cache.hgetall(KEY), cache.execute_command("PEXPIRETIME", KEY)

        def reject(update):
            before = state()
            assert call(*update) == "INCOMPLETE"
            assert call("begin", uuid4().hex) == ["INCOMPLETE"]
            assert state() == before

        def unavailable(read, reason, attempts=3, sku=101):
            try:
                read_total(cache, sku, read, attempts=attempts)
            except UnconfirmedStock as exc:
                assert str(exc) == reason
            else:
                raise AssertionError("unconfirmed stock exposed")
            assert not cache.hexists(f"stock:warehouse-total:{sku}", "total")

        assert read_total(cache, 101, primary) == 10
        change(writer, "east", 2)
        east = event("east", EAST_START + 1)
        expire_west(cache, KEY)
        reject(east)
        assert read_total(cache, 101, primary) == 5
        assert call(*east) == "DUPLICATE"
        cache.hset(KEY, "total", 19)
        reject(east)  # Even a replay must not acknowledge a broken view.
        assert cache.hdel(KEY, "east:r") == 1
        reject(("west", 2, 3))
        assert cache.hset(KEY, "east:r", EAST_START + 1) == 1
        change(writer, "east", 4)
        newer = event("east", EAST_START + 2)
        reject(newer)
        print("PASS west field expired or wrong total: INCOMPLETE, no event write or TTL change")

        # Both readers see damage before either submits repair on its own connection.
        gate = Barrier(2, timeout=5)

        def race(proposed):
            with cache.client() as client:
                assert client.eval(LUA, 1, KEY, "begin", proposed) == ["INCOMPLETE"]
                gate.wait()
                return client.eval(LUA, 1, KEY, "repair", proposed)

        proposals = [uuid4().hex, uuid4().hex]
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.map(race, proposals)
        assert a == b and a[0] == "LOAD" and a[1] in proposals
        token = a[1]
        assert cache.hgetall(KEY) == {"token": token}
        captured = primary(101)
        assert [row[2] for row in captured] == [4, 3]
        lifetime = state()[1]
        change(writer, "west", 0)
        west = event("west", 3)
        assert call(*west) == "FENCED" and call(*newer) == "FENCED"
        waiting = state()
        assert waiting[1] == lifetime and "total" not in waiting[0]
        assert call("repair", uuid4().hex) == ["LOAD", token] and state() == waiting
        assert call("fill", token, *captured[0][1:], *captured[1][1:]) == "STALE"
        assert state() == waiting
        assert read_total(cache, 101, primary) == 4
        done = state()
        assert done[0]["west:q"] == "0" and done[0]["east:r"] == str(EAST_START + 2)
        assert call("repair", uuid4().hex) == ["HIT", "4"]
        assert call("fill", token, *captured[0][1:], *captured[1][1:]) == "TOKEN_LOST"
        assert call(*west) == "DUPLICATE" and call(*east) == "STALE" and state() == done
        print("PASS two readers share a load; west 3 -> 0 blocks 7, fresh total 4; late repair keeps 4")

        # Drop the ready flag, then let genuine events win each race against the reader.
        assert cache.hdel(KEY, "ready") == 1
        reject(west)
        reads = []

        def overtake(sku):
            rows = primary(sku)
            reads.append(rows)
            change(writer, "west", len(reads))
            assert call(*event("west", 3 + len(reads))) == "FENCED"
            return rows

        unavailable(overtake, "retry budget exhausted", attempts=2)
        assert len(reads) == 2 and [rows[1][2] for rows in reads] == [0, 1]
        assert read_total(cache, 101, primary) == 6
        print("PASS two stale reads return unavailable; later primary 4 + 2 = 6")

        # An interrupted loading hash must not silently lose half of its revision floor.
        assert cache.persist(KEY)
        reject(newer)
        old = uuid4().hex
        assert call("repair", old) == ["LOAD", old]
        assert call(*west) == "FENCED"
        assert cache.hdel(KEY, "west:fq") == 1
        reject(newer)
        assert call("fill", old, *captured[0][1:], *captured[1][1:]) == "INCOMPLETE"
        assert call("repair", old) == ["INVALID"]
        fresh = uuid4().hex
        assert call("repair", fresh) == ["LOAD", fresh]
        assert call("fill", old, *captured[0][1:], *captured[1][1:]) == "TOKEN_LOST"
        assert read_total(cache, 101, primary) == 6 and cache.pttl(KEY) > 0
        assert call("begin", uuid4().hex) == ["HIT", "6"]
        print("PASS lost TTL and torn floor rejected; new load restores 6")

        # A missing row in a real primary snapshot is different from a committed zero.
        sql(writer, "INSERT INTO stock_by_warehouse VALUES (102,'east',1,0)")
        unavailable(primary, "missing or unexpected warehouse", sku=102)
        sql(writer, "INSERT INTO stock_by_warehouse VALUES (102,'west',1,0)")
        assert read_total(cache, 102, primary) == 0
        assert cache.hget("stock:warehouse-total:102", "total") == "0"
        assert read_total(cache, 101, primary) == 6
        print("PASS SKU 102 missing west: unavailable; both zero: 0; SKU 101 still 6")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    server, base, lib, binary = (Path(arg).resolve() for arg in sys.argv[1:])
    fixture["main"](server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, binary))
