"""Move stock atomically in MySQL and publish an entire SKU view atomically in Redis."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from redis.exceptions import WatchError

from verify import HERE, fixture, isolated_redis, sql, tx

SKU = 101
INITIAL = 2**53-1
KEY = "stock:view:whole-transfer:101"
FIELDS = ("revision", "east", "west", "total")


class Injected(Exception):
    pass


def primary(db):
    return sql(db, """SELECT h.revision,e.units,w.units FROM sku_transfer_head h
                       JOIN sku_balance e ON e.sku=h.sku AND e.warehouse='east'
                       JOIN sku_balance w ON w.sku=h.sku AND w.warehouse='west'
                       WHERE h.sku=%s""", (SKU,))[0]


def outbox(db, revision):
    return sql(db, """SELECT revision,east,west FROM sku_snapshot_outbox
                       WHERE sku=%s AND revision=%s""", (SKU, revision))


def move(db, ref, source, units, *, fault=False):
    """Caller owns transaction. All SKU writers must follow the head-lock contract."""
    assert source in ("east","west") and 0 < units <= 2**32-1
    target = "west" if source == "east" else "east"
    ((current,),) = sql(db, "SELECT revision FROM sku_transfer_head WHERE sku=%s FOR UPDATE", (SKU,))
    previous = sql(db, """SELECT source_wh,units,revision FROM sku_transfer_receipt
                          WHERE sku=%s AND reference=%s FOR UPDATE""", (SKU,ref))
    if previous:
        prior_source, prior_qty, revision = previous[0]
        return ("REPLAY", revision) if (prior_source,prior_qty)==(source,units) else ("CONFLICT",None)
    with db.cursor() as c:
        changed = c.execute("""UPDATE sku_balance SET units=units-%s WHERE sku=%s AND warehouse=%s AND units>=%s""",
                            (units, SKU, source, units))
        if not changed:
            return ("INSUFFICIENT", None)
    if fault:
        raise Injected("before crediting the destination")
    sql(db, "UPDATE sku_balance SET units=units+%s WHERE sku=%s AND warehouse=%s", (units,SKU,target))
    sql(db, "UPDATE sku_transfer_head SET revision=revision+1 WHERE sku=%s", (SKU,))
    snapshot = primary(db)
    assert snapshot[0] == current+1
    sql(db, "INSERT INTO sku_transfer_receipt VALUES (%s,%s,%s,%s,%s)",
        (SKU,ref,source,units,snapshot[0]))
    sql(db, "INSERT INTO sku_snapshot_outbox VALUES (%s,%s,%s,%s)", (SKU,*snapshot))
    return ("APPLIED",snapshot[0])


def view(r):
    return tuple(int(x) if x is not None else None for x in r.hmget(KEY, FIELDS))


def snapshot_mapping(row):
    revision, east, west = row
    assert type(revision) is int and 0 < revision <= 2**64-1
    assert all(type(q) is int and 0 <= q <= 2**32-1 for q in (east,west))
    return dict(zip(FIELDS, (revision,east,west,east+west)))


def publish_warm(cache, row, *, before_exec=None):
    """One complete snapshot per event; no cold event can initialize a key."""
    new = snapshot_mapping(row)
    for _ in range(3):
        with cache.pipeline() as p:
            try:
                p.watch(KEY)
                old = view(p)
                if old == (None,)*4:
                    return "COLD"
                if None in old or old[1]+old[2] != old[3]:
                    return "INCOMPLETE"
                if new["revision"] < old[0]:
                    return "STALE"
                if new["revision"] == old[0]:
                    return "DUPLICATE" if tuple(new.values()) == old else "CONFLICT"
                if before_exec:
                    callback, before_exec = before_exec, None
                    callback()
                p.multi()
                p.hset(KEY,mapping=new)
                p.execute()
                return "APPLIED"
            except WatchError:
                continue
    return "UNKNOWN_RETRY_LIMIT"


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as db:
        assert sql(db,"SELECT VERSION(),@@default_storage_engine") == (("8.0.46","InnoDB"),)
        assert sql(db,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db,"CREATE DATABASE transfer_view")
    cfg = dict(config,database="transfer_view")
    with (closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader,
          isolated_redis(redis_binary,data.parent) as cache, cache.client() as observer):
        for ddl in filter(str.strip,(HERE/"transfer-schema.sql").read_text().split(";")):
            sql(writer,ddl)
        sql(writer,"INSERT INTO sku_transfer_head VALUES (101,%s)",(INITIAL,))
        sql(writer,"INSERT INTO sku_balance VALUES (101,'east',7),(101,'west',3)")
        original = primary(reader)
        cache.hset(KEY,mapping=snapshot_mapping(original))
        cache.pexpire(KEY,60000)
        deadline = observer.execute_command("PEXPIRETIME",KEY)
        assert view(observer) == (INITIAL,7,3,10)

        try:
            with tx(writer):
                move(writer,b"failed","east",4,fault=True)
        except Injected:
            pass
        else:
            raise AssertionError("expected transfer rollback")
        assert primary(reader) == original and not outbox(reader,INITIAL+1)
        assert not sql(reader,"SELECT reference FROM sku_transfer_receipt")
        with tx(writer):
            assert move(writer,b"first","east",4) == ("APPLIED",INITIAL+1)
            assert primary(reader) == original and not outbox(reader,INITIAL+1)
        first, = outbox(reader,INITIAL+1)
        assert first == primary(reader) == (INITIAL+1,3,7)

        legacy = (HERE/"warehouse_event.lua").read_text()
        for key, legs, expected in (
            ("fixture:legs:east-first",[("east",3),("west",7)],[6,10]),
            ("fixture:legs:west-first",[("west",7),("east",3)],[14,10]),
        ):
            assert cache.eval(legacy,1,key,"begin","private-load") == ["LOAD","private-load"]
            assert cache.eval(legacy,1,key,"fill","private-load",INITIAL,7,INITIAL,3) == "APPLIED"
            for (wh,qty),total in zip(legs,expected):
                assert cache.eval(legacy,1,key,wh,INITIAL+1,qty) == "APPLIED"
                assert int(observer.hget(key,"total")) == total
        assert publish_warm(cache,first) == "APPLIED"
        assert view(observer) == (INITIAL+1,3,7,10)
        assert publish_warm(observer,first) == "DUPLICATE"
        assert publish_warm(observer,(INITIAL+1,3,8)) == "CONFLICT"
        assert observer.execute_command("PEXPIRETIME",KEY) == deadline
        print("two warehouse legs expose 6 or 14; one complete snapshot applies 3+7=10; before commit/rollback invisible")

        with tx(writer):
            assert move(writer,b"first","east",4) == ("REPLAY",INITIAL+1)
            assert move(writer,b"first","east",5) == ("CONFLICT",None)
            assert move(writer,b"too-large","west",8) == ("INSUFFICIENT",None)
            assert move(writer,b"second","west",1) == ("APPLIED",INITIAL+2)
        second, = outbox(reader,INITIAL+2)
        assert second == primary(reader) == (INITIAL+2,4,6)
        # Simulate another delivery after the first client's WATCH but before EXEC.
        cache.hset(KEY,mapping=snapshot_mapping(original))
        def interleave():
            assert publish_warm(observer,second) == "APPLIED"
        assert publish_warm(cache,first,before_exec=interleave) == "STALE"
        assert view(observer) == (INITIAL+2,4,6,10)
        assert observer.execute_command("PEXPIRETIME",KEY) == deadline
        assert cache.delete(KEY) == 1
        assert publish_warm(cache,first) == "COLD" and not cache.exists(KEY)
        assert sql(reader,"SELECT COUNT(*) FROM sku_snapshot_outbox") == ((2,),)
        print("overlap at WATCH/EXEC keeps newer adjacent BIGINT revision; no TTL extension or cold recreation")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,fixture["interrupt"])
    server,base,lib,binary = (Path(arg).resolve() for arg in sys.argv[1:])
    fixture["main"](server,base,lib,exercise=lambda cfg,data: exercise(cfg,data,binary))
