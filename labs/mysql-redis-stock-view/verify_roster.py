"""MySQL membership changes and delayed Redis refills, with real components."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from roster_view import current, publish, total_at
from verify import fixture, isolated_redis, sql
from warehouse_reader import UnconfirmedStock

HERE = Path(__file__).resolve().parent


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as db:
        sql(db, "CREATE DATABASE roster_lab")
    cfg = dict(config, database="roster_lab")
    with (closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader,
          isolated_redis(redis_binary, data.parent) as cache):
        for stmt in filter(str.strip, (HERE / "warehouse-roster.sql").read_text().split(";")):
            sql(writer, stmt)
        sku = 101
        sql(writer, "INSERT INTO warehouse_view_version VALUES(101,0)")
        assert publish(writer, sku, 0, {"east": 7, "west": 3})
        slow = current(reader, sku)
        assert slow == 1

        def stop_before_commit():
            assert current(reader, sku) == 1
            raise RuntimeError("before roster commit")

        try:
            publish(writer, sku, 1, {"west": 3, "north": 2}, staged=stop_before_commit)
        except RuntimeError as exc:
            assert str(exc) == "before roster commit"
        else:
            raise AssertionError("failed roster publish not rejected")
        assert sql(reader, "SELECT COUNT(*) FROM warehouse_view_member WHERE epoch=2") == ((0,),)
        assert sql(reader, "SELECT COUNT(*) FROM warehouse_view_units WHERE epoch=2") == ((0,),)
        assert publish(writer, sku, 1, {"west": 3, "north": 2})
        assert not publish(writer, sku, 1, {"east": 99})
        fresh = current(reader, sku)
        assert fresh == 2 and total_at(reader, cache, sku, fresh) == 5
        assert total_at(reader, cache, sku, slow) == 10
        assert cache.mget("stock:roster:101:1", "stock:roster:101:2") == ["10", "5"]
        assert total_at(reader, cache, sku, current(reader, sku)) == 5
        print("old East+West=10; published West+North=5; late refill of old epoch cannot overwrite new view")

        # Disjoint failure fixture: active roster includes a warehouse whose count never arrived.
        sql(writer, "INSERT INTO warehouse_view_version VALUES(102,1)")
        sql(writer, "INSERT INTO warehouse_view_member VALUES(102,1,'west'),(102,1,'north')")
        sql(writer, "INSERT INTO warehouse_view_units VALUES(102,1,'west',0)")
        try:
            total_at(reader, cache, 102, current(reader, 102))
        except UnconfirmedStock:
            assert not cache.exists("stock:roster:102:1")
        else:
            raise AssertionError("incomplete roster was displayed as zero")
        assert publish(writer, 102, 1, {"west": 0, "north": 0})
        assert total_at(reader, cache, 102, current(reader, 102)) == 0
        print("missing North: unconfirmed; complete all-zero roster: 0; rollback and stale publication rejected")
        print("MySQL", sql(reader, "SELECT VERSION()")[0][0], "Redis", cache.info("server")["redis_version"])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    server, base, lib, redis_binary = (Path(arg).resolve() for arg in sys.argv[1:])
    fixture["main"](server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, redis_binary))
