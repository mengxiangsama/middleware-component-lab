"""Real isolated MySQL -> outbox-row fixtures -> Redis stock display."""
from contextlib import closing, contextmanager
from pathlib import Path
import runpy
import signal
import socket
import subprocess
import sys
import time
from uuid import uuid4

import pymysql
import redis


HERE = Path(__file__).resolve().parent
fixture = runpy.run_path(str(HERE.parent / "mysql-commission-settlement" / "verify.py"))
sql, tx = fixture["execute"], fixture["tx"]
SKU = 101
INITIAL = 9007199254740991
KEY = f"stock:view:{SKU}"


@contextmanager
def isolated_redis(binary, root):
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # Disable persistence; this Redis instance belongs only to the example.
    with (root / "redis-test.log").open("w+") as log:
        proc = subprocess.Popen([str(binary), "--bind", "127.0.0.1", "--port", str(port),
                                 "--save", "", "--appendonly", "no",
                                 "--dir", str(root), "--daemonize", "no"],
                                stdout=log, stderr=log)
        try:
            with redis.Redis(host="127.0.0.1", port=port, decode_responses=True,
                             socket_connect_timeout=1, socket_timeout=2) as cache:
                until = time.monotonic() + 6
                while proc.poll() is None and time.monotonic() < until:
                    try:
                        if cache.ping():
                            break
                    except redis.exceptions.ConnectionError:
                        time.sleep(0.04)
                else:
                    raise RuntimeError("isolated Redis did not start")
                assert cache.info("server")["redis_version"] == "7.4.12"
                yield cache
        except Exception:
            log.seek(0)
            print(log.read()[-2000:], file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)


def snapshot(db):
    return sql(db, "SELECT revision,listed,available FROM sku_stock_view WHERE sku_id=%s", (SKU,))[0]


def publish(db, listed, units):
    """Business update and full event are in the caller's same InnoDB transaction."""
    sql(db, """UPDATE sku_stock_view SET revision=revision+1, listed=%s, available=%s
              WHERE sku_id=%s""", (listed, units, SKU))
    record = snapshot(db)
    sql(db, "INSERT INTO sku_stock_outbox VALUES (%s,%s,%s,%s)", (SKU, *record))
    return record[0]


def event(db, revision):
    rows = sql(db, """SELECT revision,listed,available FROM sku_stock_outbox
                     WHERE sku_id=%s AND revision=%s""", (SKU, revision))
    return rows[0] if rows else None


def cases(writer, reader, cache):
    lua = (HERE / "stock_view.lua").read_text()
    def act(mode, token="", values=()):
        return cache.eval(lua, 1, KEY, mode, token, *(str(n) for n in values))

    def begin():
        return act("begin", uuid4().hex)

    def apply(revision):
        values = event(reader, revision)
        assert values is not None
        return act("event", values=values)

    def page(fetch=lambda: snapshot(reader), observe=lambda _: None):
        state = begin()
        for _ in range(3):  # bounded cache epochs/reads, no serving a rejected snapshot
            if state[0] == "HIT":
                break
            if state[0] != "LOAD":
                raise RuntimeError(f"unexpected begin status: {state[0]}")
            outcome = act("fill", state[1], fetch())[0]
            observe(outcome)
            if outcome not in {"APPLIED", "DUPLICATE", "STALE", "TOKEN_LOST"}:
                raise RuntimeError(f"invalid stock cache refill: {outcome}")
            state = begin()
        if state[0] != "HIT":
            raise RuntimeError("stock view not confirmed within retry bound")
        if state[2] == "0":
            return int(state[1]), ("下架", None)
        units = int(state[3])
        return int(state[1]), ("可售" if units else "缺货", units)

    assert page() == (INITIAL, ("可售", 7))
    with tx(writer):
        low = publish(writer, 1, 5)
        assert event(reader, low) is None
    with tx(writer):
        hidden = publish(writer, 0, 5)
    assert (low, hidden) == (2**53, 2**53 + 1)
    assert apply(hidden) == ["APPLIED"]
    assert apply(low) == ["STALE"] and apply(hidden) == ["DUPLICATE"]
    assert act("event", values=(hidden, 1, 5)) == ["CONFLICT"]
    assert page() == (hidden, ("下架", None))
    print("ordered by exact BIGINT: newest hides SKU; late inventory event stale, replay duplicate, conflict rejected")

    assert cache.delete(KEY) == 1
    assert apply(low) == ["COLD"] and not cache.exists(KEY)
    assert page() == (hidden, ("下架", None))
    print("removed cache: old event writes nothing; primary DB refill returns hidden status")

    assert cache.delete(KEY) == 1
    relisted = None

    def publish_while_read_is_in_flight():
        nonlocal relisted
        captured = snapshot(reader)
        if relisted is None:
            assert captured == (hidden, 0, 5)
            with tx(writer):
                relisted = publish(writer, 1, 2)
            assert apply(relisted) == ["FENCED"]
            assert apply(low) == ["FENCED"]  # older event cannot lower pending floor
        return captured

    outcomes = []
    assert page(publish_while_read_is_in_flight, outcomes.append) == (hidden + 1, ("可售", 2))
    assert relisted == hidden + 1 and outcomes == ["STALE", "APPLIED"]
    print("pending reload observed a newer event: rejects stale primary snapshot, accepts newer revision")

    assert cache.delete(KEY) == 1
    mode, expired_token = begin()
    assert mode == "LOAD"
    old = snapshot(reader)
    assert cache.delete(KEY) == 1  # remove an in-flight marker, not a real maxmemory run
    with tx(writer):
        off_again = publish(writer, 0, 2)
    assert page() == (off_again, ("下架", None))
    assert act("fill", expired_token, old) == ["TOKEN_LOST"]
    assert page() == (off_again, ("下架", None))
    writer.begin()
    try:
        vanished = publish(writer, 1, 9)
        assert event(reader, vanished) is None
    finally:
        writer.rollback()
    assert event(reader, vanished) is None and snapshot(reader) == (off_again, 0, 2)
    assert page() == (off_again, ("下架", None))
    print("recreated cache token rejects in-flight older refill; rolled-back source/outbox never visible")


def exercise(cfg, data, redis_binary):
    with closing(pymysql.connect(**cfg)) as admin:
        version, = sql(admin, "SELECT VERSION()")[0]
        assert version == "8.0.46"
        sql(admin, "CREATE DATABASE lab")
    config = dict(cfg, database="lab")
    with closing(pymysql.connect(**config)) as writer, closing(pymysql.connect(**config)) as reader, \
            isolated_redis(redis_binary, data.parent) as cache:
        for statement in (HERE / "schema.sql").read_text().strip().rstrip(";").split(";"):
            sql(writer, statement)
        sql(writer, "INSERT INTO sku_stock_view VALUES (%s,%s,1,7)", (SKU, INITIAL))
        cases(writer, reader, cache)
    print("MySQL 8.0.46 + Redis 7.4.12 validated; isolated Redis stopped")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    server, base, lib, redis_binary = map(lambda p: Path(p).resolve(), sys.argv[1:])
    fixture["main"](server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, redis_binary))
