"""MySQL primary full snapshot vs per-warehouse pending floors and epoch changes."""
from contextlib import closing
from pathlib import Path
import signal
import sys
from uuid import uuid4

import pymysql
from verify import fixture, isolated_redis, sql
from verify_warehouse import EAST_START, HERE, KEY, LUA, change, full_rows


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin,"SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin,"CREATE DATABASE warehouse_refill")
    cfg = dict(config,database="warehouse_refill")
    with (closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader,
          isolated_redis(redis_binary,data.parent) as cache):
        for ddl in (HERE/"warehouse-schema.sql").read_text().split(";"):
            if ddl.strip():
                sql(writer,ddl)
        sql(writer,"INSERT INTO stock_by_warehouse VALUES (101,'east',%s,7),(101,'west',2,3)",(EAST_START,))

        def call(*args):
            return cache.eval(LUA,1,KEY,*map(str,args))

        def fill(token, snapshot):
            # Full consistent query on primary. Unknown/ineligible warehouse sets go to reconciliation.
            assert [item[0] for item in snapshot] == ["east","west"], snapshot
            return call("fill",token,*snapshot[0][1:],*snapshot[1][1:])

        def deliver(wh, rev):
            row = sql(reader,"SELECT warehouse,revision,units FROM warehouse_outbox "
                      "WHERE sku=101 AND warehouse=%s AND revision=%s",(wh,rev))[0]
            return call(*row)

        old_token = uuid4().hex
        assert call("begin",old_token) == ["LOAD",old_token]
        original = full_rows(reader)
        deadline = cache.execute_command("PEXPIRETIME",KEY)
        change(writer,"east",2)
        east_only = full_rows(reader)
        change(writer,"west",6)
        assert deliver("east",EAST_START+1) == "FENCED"
        assert deliver("west",3) == "FENCED"
        assert call("west",3,60) == "CONFLICT"
        assert call("west",2,3) == "FENCED"  # Cannot lower pending floor.
        assert cache.execute_command("PEXPIRETIME",KEY) == deadline
        assert fill(old_token,original) == "STALE"
        assert fill(old_token,east_only) == "STALE"  # East is fresh but west is not.
        assert call("begin",uuid4().hex) == ["LOAD",old_token]
        assert not cache.hexists(KEY,"total")
        assert call("fill",old_token,EAST_START+1,2) == "INVALID"

        fresh = full_rows(reader)
        assert fill(old_token,fresh) == "APPLIED"
        assert call("begin",uuid4().hex) == ["HIT","8"]
        assert cache.hget(KEY,"west:r") == "3"
        assert deliver("east",EAST_START+1) == "DUPLICATE"
        assert not cache.hexists(KEY,"west:fr") and not cache.hexists(KEY,"token")

        # A cache reset in the middle of a refill invalidates the former loading epoch.
        assert cache.delete(KEY) == 1
        lost = uuid4().hex
        assert call("begin",lost) == ["LOAD",lost]
        captured = full_rows(reader)
        assert cache.delete(KEY) == 1
        current = uuid4().hex
        assert call("begin",current) == ["LOAD",current]
        change(writer,"west",0)
        assert deliver("west",4) == "FENCED"
        assert fill(lost,captured) == "TOKEN_LOST"
        assert fill(current,captured) == "STALE"
        assert fill(current,full_rows(reader)) == "APPLIED"
        assert call("begin",lost) == ["HIT","2"]
        assert cache.hget(KEY,"west:q") == "0"
        print("fresh east/old west rejected; full primary east2+west6 gives total8")
        print("lost epoch rejected; reread east2+west0 gives total2, pending events never set totals")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,fixture["interrupt"])
    server,base,lib,redis_binary = (Path(arg).resolve() for arg in sys.argv[1:])
    fixture["main"](server,base,lib,exercise=lambda cfg,data: exercise(cfg,data,redis_binary))
