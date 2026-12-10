"""Real MySQL warehouse events and Redis aggregation, no broker or checkout calls."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import fixture, isolated_redis, sql, tx

HERE = Path(__file__).resolve().parent
KEY = "stock:warehouse-total:101"
LUA = (HERE / "warehouse_event.lua").read_text()
EAST_START = 2**53


def full_rows(conn):
    return sql(conn,"SELECT warehouse,revision,units FROM stock_by_warehouse WHERE sku=101 ORDER BY warehouse")


def change(writer, warehouse, units):
    with tx(writer):
        sql(writer,"UPDATE stock_by_warehouse SET revision=revision+1,units=%s WHERE sku=101 AND warehouse=%s",
            (units,warehouse))
        rows = sql(writer,"SELECT sku,warehouse,revision,units FROM stock_by_warehouse WHERE sku=101 AND warehouse=%s",
                   (warehouse,))
        sql(writer,"INSERT INTO warehouse_outbox VALUES(%s,%s,%s,%s)",rows[0])


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin,"SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin,"CREATE DATABASE warehouse_total")
    cfg = dict(config,database="warehouse_total")
    with (closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader,
          isolated_redis(redis_binary,data.parent) as cache):
        for ddl in (HERE/"warehouse-schema.sql").read_text().split(";"):
            if ddl.strip():
                sql(writer,ddl)
        sql(writer,"INSERT INTO stock_by_warehouse VALUES (101,'east',%s,7),(101,'west',2,3)",(EAST_START,))
        # Only initial warm-up before any events are produced; not a concurrent cache-fill algorithm.
        key_values = {"ready":1, "total":0}
        for name, rev, units in full_rows(reader):
            key_values[name+":r"], key_values[name+":q"] = rev,units
            key_values["total"] += units
        with cache.pipeline(transaction=True) as pipe:
            pipe.hset(KEY,mapping=key_values)
            pipe.pexpire(KEY,30000)
            pipe.execute()
        assert cache.hget(KEY,"total") == "10"
        original_deadline = cache.execute_command("PEXPIRETIME",KEY)

        change(writer,"west",6)
        change(writer,"east",5)
        change(writer,"east",2)

        def get(wh, rev):
            return sql(reader,"SELECT warehouse,revision,units FROM warehouse_outbox "
                       "WHERE sku=101 AND warehouse=%s AND revision=%s",(wh,rev))[0]

        def deliver(*event):
            return cache.eval(LUA,1,KEY,*map(str,event))

        east_new, east_stale, west_new = get("east",EAST_START+2), get("east",EAST_START+1), get("west",3)
        assert deliver(*east_new) == "APPLIED" and cache.hget(KEY,"total") == "5"
        assert west_new[1] < east_new[1]  # A global max gate would incorrectly leave this total at 5.
        assert deliver(*west_new) == "APPLIED" and cache.hget(KEY,"total") == "8"
        assert deliver(*east_stale) == "STALE"
        assert deliver(*west_new) == "DUPLICATE"
        assert deliver("west",3,30) == "CONFLICT"
        assert deliver("north",1,7) == "INVALID"
        assert deliver("west",4,-1) == "INVALID"
        assert cache.hget(KEY,"total") == str(sum(row[2] for row in full_rows(reader))) == "8"
        assert cache.execute_command("PEXPIRETIME",KEY) == original_deadline

        # Zero is a real warehouse snapshot, not absent; full key loss must read primary.
        change(writer,"west",0)
        assert deliver(*get("west",4)) == "APPLIED" and cache.hget(KEY,"total") == "2"
        assert cache.hget(KEY,"west:q") == "0"
        assert cache.hdel(KEY,"west:q") == 1  # A malformed partial hash is not a fresh empty warehouse.
        assert deliver("west",5,3) == "INCOMPLETE" and cache.hget(KEY,"total") == "2"
        assert cache.delete(KEY) == 1
        assert deliver(*east_stale) == "COLD" and deliver(*west_new) == "COLD"
        assert not cache.exists(KEY) and sum(row[2] for row in full_rows(reader)) == 2
        print("MySQL + Redis: east revisions >2^53, west revision 3 accepted after latest east; total 5 -> 8")
        print("stale/duplicate/conflicting events did not change total or TTL; west zero -> 2; cold -> primary 2")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,fixture["interrupt"])
    server,base,lib,redis_binary = (Path(arg).resolve() for arg in sys.argv[1:])
    fixture["main"](server,base,lib,exercise=lambda cfg,data: exercise(cfg,data,redis_binary))
