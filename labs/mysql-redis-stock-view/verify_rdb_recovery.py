"""Redis restored from an old RDB: a new cache namespace, not a reverted business state."""
from contextlib import closing
import hashlib
from pathlib import Path
import signal
import sys
from uuid import uuid4

import pymysql

from verify import HERE, INITIAL, SKU, event, fixture, isolated_redis, publish, snapshot, sql, tx


def exercise(config, data, redis_binary):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE stock_restore")
    cfg = dict(config, database="stock_restore")
    lua = (HERE / "stock_view.lua").read_text()
    root = data.parent / "redis-owned"
    root.mkdir()
    rdb = root / "dump.rdb"

    def key(epoch):
        return f"stock:view:v2:recovery:{epoch}:{SKU}"

    def act(cache, name, mode, token="", *values):
        return cache.eval(lua, 1, name, mode, token, *map(str, values))

    def hit(cache, name):
        return act(cache, name, "begin", uuid4().hex)

    def seed(cache, name, row, ttl):
        state, token = hit(cache, name)
        assert state == "LOAD", state
        assert act(cache, name, "fill", token, *row, ttl) == ["APPLIED"]

    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader:
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                sql(writer, ddl)
        sql(writer, """CREATE TABLE stock_cache_epoch(
                      id INT PRIMARY KEY, generation BIGINT UNSIGNED NOT NULL) ENGINE=InnoDB""")
        sql(writer, "INSERT INTO stock_cache_epoch VALUES (1,1)")
        sql(writer, "INSERT INTO sku_stock_view VALUES (%s,%s,1,3)", (SKU, INITIAL))

        def generation():
            return sql(reader, "SELECT generation FROM stock_cache_epoch WHERE id=1")[0][0]

        def page(cache, admitted_epoch):
            # The application obtains this from its rollout configuration, not the client.
            # Per-call authority check for this fixture; in production also stop/drain
            # old admissions during the switch (a check alone is not a global barrier).
            if admitted_epoch != generation():
                return ("RELOAD_REQUIRED", None)
            name = key(admitted_epoch)
            state = hit(cache, name)
            if state[0] == "LOAD":
                assert act(cache, name, "fill", state[1], *snapshot(reader), 120000) == ["APPLIED"]
                state = hit(cache, name)
            kind, _rev, listed, units = state
            assert kind == "HIT"
            return ("SELLABLE", int(units)) if listed == "1" else ("HIDDEN", None)

        with isolated_redis(redis_binary, root) as cache:
            assert generation() == 1
            seed(cache, key(1), snapshot(reader), 120000)
            assert page(cache, 1) == ("SELLABLE", 3)
            old_deadline = cache.execute_command("PEXPIRETIME", key(1))
            first_run = cache.info("server")["run_id"]
            assert cache.save() and rdb.is_file()
            saved_sha = hashlib.sha256(rdb.read_bytes()).hexdigest()
            with tx(writer):
                old_on = publish(writer, 1, 5)
            with tx(writer):
                hidden = publish(writer, 0, 5)
            assert act(cache, key(1), "event", "", *event(reader, hidden)) == ["APPLIED"]
            assert act(cache, key(1), "event", "", *event(reader, old_on)) == ["STALE"]
            assert page(cache, 1) == ("HIDDEN", None)
            assert cache.execute_command("PEXPIRETIME", key(1)) == old_deadline
            cache.shutdown(nosave=True)

        assert hashlib.sha256(rdb.read_bytes()).hexdigest() == saved_sha
        with isolated_redis(redis_binary, root) as cache:
            assert cache.info("server")["run_id"] != first_run
            assert hashlib.sha256(rdb.read_bytes()).hexdigest() == saved_sha
            assert hit(cache, key(1)) == ["HIT", str(INITIAL), "1", "3"]
            assert cache.execute_command("PEXPIRETIME", key(1)) == old_deadline
            assert snapshot(reader) == (hidden, 0, 5)
            # Negative control only: re-opening traffic directly against gen 1 would show stock.
            assert page(cache, 1) == ("SELLABLE", 3)
            print("RDB restart: MySQL still hidden, old Redis key again sellable 3; fixed deadline unchanged")

            # Controlled recovery: keep readers closed; persist a new namespace outside Redis.
            with tx(writer):
                sql(writer, "UPDATE stock_cache_epoch SET generation=generation+1 WHERE id=1")
                assert generation() == 1
            assert generation() == 2
            assert page(cache, 1) == ("RELOAD_REQUIRED", None)
            assert not cache.exists(key(2))
            # Captured work can only touch its original namespace; the new cold key isn't an event target.
            assert act(cache, key(1), "event", "", *event(reader, old_on)) == ["APPLIED"]
            assert act(cache, key(2), "event", "", *event(reader, old_on)) == ["COLD"]
            assert not cache.exists(key(2))
            assert page(cache, 2) == ("HIDDEN", None)
            assert act(cache, key(2), "event", "", *event(reader, old_on)) == ["STALE"]
            assert hit(cache, key(1)) == ["HIT", str(old_on), "1", "5"]
            assert cache.execute_command("PEXPIRETIME", key(1)) == old_deadline
            print("New generation: old reader denied; old writer stays old; primary refill hides SKU")
            with tx(writer):
                relisted = publish(writer, 1, 2)
            assert act(cache, key(2), "event", "", *event(reader, relisted)) == ["APPLIED"]
            assert page(cache, 2) == ("SELLABLE", 2) and snapshot(reader) == (relisted, 1, 2)
            assert page(cache, 1) == ("RELOAD_REQUIRED", None)
            assert len(sql(reader, "SELECT revision FROM sku_stock_outbox")) == 3
            print("Fresh committed relist: active generation shows 2; no deletion of prior Redis key")
    print("MySQL 8.0.46 + Redis 7.4.12, two isolated launches; no production data")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    server, base, lib, redis_binary = (Path(p).resolve() for p in sys.argv[1:])
    fixture["main"](server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, redis_binary))
