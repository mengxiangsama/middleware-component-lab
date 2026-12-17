"""Actual MySQL repeatable reads and Redis atomic floor under delayed fills."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from roster_retention import activate_cache, collect, command, total_at
from roster_view import current, publish
from verify import fixture, isolated_redis, sql
from warehouse_reader import UnconfirmedStock

HERE = Path(__file__).resolve().parent


class Abort(Exception):
    pass


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as db:
        sql(db,"CREATE DATABASE retention_lab")
    cfg = dict(config,database="retention_lab")
    with (closing(pymysql.connect(**cfg)) as writer,
          closing(pymysql.connect(**cfg)) as slow,
          closing(pymysql.connect(**cfg)) as fresh,
          isolated_redis(redis_binary,data.parent) as cache):
        for stmt in filter(str.strip,(HERE/"warehouse-roster.sql").read_text().split(";")):
            sql(writer,stmt)
        sku=101
        sql(writer,"INSERT INTO warehouse_view_version VALUES(101,0)")
        assert publish(writer,sku,0,{"east":7,"west":3})
        activate_cache(writer,cache,sku)
        assert total_at(fresh,cache,sku,1)==(10,"CACHED")
        assert collect(writer,cache,sku,1)=="NOT_RETIRED"
        slow.begin()
        assert current(slow,sku)==1
        assert publish(writer,sku,1,{"west":3,"north":2})

        def abort():
            raise Abort()

        try:
            collect(writer,cache,sku,1,before_commit=abort)
        except Abort:
            pass
        else:
            raise AssertionError("expected failed retirement")
        assert not cache.exists("stock:retained:{101}:v:1")
        assert sql(fresh,"SELECT COUNT(*) FROM warehouse_view_units WHERE sku=101 AND epoch=1")==((2,),)
        assert total_at(slow,cache,sku,1)==(10,"NOT_CACHED")
        assert collect(writer,cache,sku,1)=="COLLECTED"
        assert sql(fresh,"SELECT COUNT(*) FROM warehouse_view_units WHERE sku=101 AND epoch=1")==((0,),)
        assert total_at(slow,cache,sku,1)==(10,"NOT_CACHED")
        slow.commit()
        try:
            total_at(fresh,cache,sku,1)
        except UnconfirmedStock:
            pass
        else:
            raise AssertionError("fresh request found a retired epoch")
        assert total_at(fresh,cache,sku,current(fresh,sku))==(5,"CACHED")
        print("PASS SQL rollback leaves old rows but no old refill; retry removes SQL history; old RR still reads 10")

        recorded=[]
        def delete_while_filling():
            assert publish(writer,sku,2,{"west":0,"north":0})
            assert collect(writer,cache,sku,2)=="COLLECTED"
            recorded.append(True)
        # Force a cache miss and pause once the row values have been read.
        cache.delete("stock:retained:{101}:v:2")
        assert total_at(fresh,cache,sku,2,before_fill=delete_while_filling)==(5,"NOT_CACHED")
        assert recorded and not cache.exists("stock:retained:{101}:v:2")
        assert total_at(fresh,cache,sku,current(fresh,sku))==(0,"CACHED")
        assert collect(writer,cache,sku,1)=="COLLECTED"
        assert cache.get("stock:retained:{101}:min")=="3"
        print("PASS delayed fill cannot recreate retired key; current complete zero remains 0; replay does not lower floor")

        # Simulate floor loss, not an RDB restoration. Missing floor denies cache.
        cache.delete("stock:retained:{101}:min")
        assert command(cache,sku,1,"fill",10,60) is None
        assert total_at(fresh,cache,sku,3)==(0,"NOT_CACHED")
        activate_cache(writer,cache,sku)
        assert command(cache,sku,2,"fill",5,60) is None
        assert total_at(fresh,cache,sku,3)==(0,"CACHE")
        print("PASS missing floor fails closed until reinitialized from MySQL primary")
        print("MySQL",sql(fresh,"SELECT VERSION()")[0][0],"Redis",cache.info("server")["redis_version"])


if __name__=="__main__":
    signal.signal(signal.SIGTERM,fixture["interrupt"])
    server,base,lib,redis_binary=(Path(arg).resolve() for arg in sys.argv[1:])
    fixture["main"](server,base,lib,exercise=lambda cfg,data:exercise(cfg,data,redis_binary))
