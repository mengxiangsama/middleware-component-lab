"""Real Redis Streams 7.4.12 and MySQL. No carrier, external call, or live shipment."""
import json
import os
import secrets
import socket
from contextlib import closing, contextmanager
from pathlib import Path
import signal
import subprocess
import sys
import time

import pymysql

from verify import interrupt, main

LAB = Path(__file__).resolve().parent
ACK = LAB.parent / "redis-stream-owner-ack-guard" / "ack.lua"
STREAM = "lab:ship:wake"
GROUP = "shipping"


def sql(conn, query, args=()):
    with conn.cursor() as cur:
        cur.execute(query, args)
        return cur.fetchall()


@contextmanager
def isolated_redis(server, cli, root, *, aof=False, process_ready=lambda _: None):
    version = subprocess.check_output([str(server), "--version"], text=True, timeout=5)
    assert " v=7.4.12 " in version, version
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    password = secrets.token_hex(24)
    auth_env = dict(os.environ, REDISCLI_AUTH=password)
    with (root / "redis.log").open("w+") as log:
        proc = subprocess.Popen([str(server), "--port", str(port), "--bind", "127.0.0.1",
                                 "--requirepass", password, "--dir", str(root),
                                 "--save", "", "--appendonly", "yes" if aof else "no",
                                 "--appendfsync", "always" if aof else "everysec",
                                 "--auto-aof-rewrite-percentage", "0"],
                                stdout=log, stderr=log)
        try:
            def raw(*args):
                return subprocess.run([str(cli), "-h", "127.0.0.1", "-p", str(port),
                                       "-2", "-e", "--json", *map(str, args)], env=auth_env,
                                      capture_output=True, text=True, check=True, timeout=5).stdout

            def call(*args):
                return json.loads(raw(*args))

            deadline = time.monotonic() + 5
            while True:
                if proc.poll() is not None or time.monotonic() >= deadline:
                    log.seek(0)
                    raise RuntimeError(log.read())
                try:
                    if call("PING") == "PONG":
                        break
                except subprocess.SubprocessError:
                    pass
                time.sleep(0.025)
            process_ready(proc)
            yield call
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def apply_local(conn, task_id):
    # Only for a local DB effect. A carrier call is not part of this transaction.
    conn.begin()
    try:
        rows = sql(conn, "SELECT status FROM shipment_task WHERE task_id=%s FOR UPDATE", (task_id,))
        if not rows:
            conn.rollback()
            return "UNKNOWN"
        if rows[0][0] == "DONE":
            if sql(conn, "SELECT parcel_count FROM shipment_effect WHERE task_id=%s", (task_id,)) != ((1,),):
                raise ValueError("DONE without matching local effect")
            conn.commit()
            return "REPLAY"
        if rows[0][0] != "READY" or not sql(
            conn, "SELECT task_id FROM shipment_task WHERE task_id=%s AND not_before <= UTC_TIMESTAMP(6)", (task_id,)
        ):
            conn.rollback()
            return "NOT_READY"
        sql(conn, "INSERT INTO shipment_effect VALUES (%s, 1)", (task_id,))
        sql(conn, "UPDATE shipment_task SET status='DONE' WHERE task_id=%s", (task_id,))
        conn.commit()
        return "DONE"
    except BaseException:
        conn.rollback()
        raise


def publish_ready(conn, call):
    candidates = sql(conn, """SELECT task_id FROM shipment_task
                              WHERE status='READY' AND not_before <= UTC_TIMESTAMP(6)
                              ORDER BY not_before, task_id LIMIT 10""")
    # Keep every business ID. A subsequent scan may enqueue the same READY row again.
    return [(task_id, call("XADD", STREAM, "*", "task_id", task_id)) for task_id, in candidates]


def exercise(cfg, redis, cli, root):
    with closing(pymysql.connect(**cfg)) as conn, isolated_redis(redis, cli, root) as call:
        assert sql(conn, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(conn, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(conn, "CREATE DATABASE shipment_trim_fixture")
        sql(conn, "USE shipment_trim_fixture")
        for statement in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
            sql(conn, statement)
        sql(conn, """INSERT INTO shipment_task VALUES
                     (101,'READY','2000-01-01'),(102,'READY','2000-01-01'),
                     (103,'READY','2000-01-01'),(104,'RUNNING','2000-01-01'),
                     (105,'READY',UTC_TIMESTAMP() + INTERVAL 1 DAY)""")

        assert call("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"
        assert call("XADD", STREAM, "1-0", "task_id", 101) == "1-0"
        assert call("XADD", STREAM, "2-0", "task_id", 102) == "2-0"
        first = call("XREADGROUP", "GROUP", GROUP, "old", "STREAMS", STREAM, ">")
        assert first == [[STREAM, [["1-0", ["task_id", "101"]], ["2-0", ["task_id", "102"]]]]], first
        assert apply_local(conn, 102) == "DONE"  # Intentionally do not ACK.
        assert sql(conn, "SELECT task_id,parcel_count FROM shipment_effect") == ((102,1),)
        assert call("XPENDING", STREAM, GROUP)[0] == 2
        assert call("XTRIM", STREAM, "MAXLEN", "=", 0) == 2  # Fixture only; destructive in production.
        assert call("XPENDING", STREAM, GROUP)[0] == 2
        no_body = call("XREADGROUP", "GROUP", GROUP, "old", "STREAMS", STREAM, "0")
        assert no_body == [[STREAM, [["1-0", None], ["2-0", None]]]], no_body
        result = call("XAUTOCLAIM", STREAM, GROUP, "new", 0, "0-0", "COUNT", 10)
        assert result == ["0-0", [], ["1-0","2-0"]], result
        assert call("XPENDING", STREAM, GROUP)[0] == 0
        assert call("XREADGROUP", "GROUP", GROUP, "new", "STREAMS", STREAM, ">") is None
        assert sql(conn, "SELECT status FROM shipment_task WHERE task_id=101") == (("READY",),)
        print("trimmed PEL: 2 -> 0, XAUTOCLAIM returned 2 deleted IDs and 0 bodies; task 101 still READY")

        p1, p2 = publish_ready(conn, call), publish_ready(conn, call)
        assert [i for i, _ in p1] == [101,103] == [i for i, _ in p2]
        assert len({new_id for _, new_id in p1 + p2}) == 4
        fresh = call("XREADGROUP", "GROUP", GROUP, "new", "STREAMS", STREAM, ">")
        assert fresh == [[STREAM, [[i, ["task_id", str(t)]] for t, i in p1 + p2]]], fresh
        results = []
        for delivery_id, fields in fresh[0][1]:
            outcome = apply_local(conn, int(fields[1]))
            assert outcome in ("DONE", "REPLAY")
            pending, = call("XPENDING", STREAM, GROUP, delivery_id, delivery_id, 1)
            assert pending[1] == "new"
            assert call("--eval", ACK, STREAM, ",", GROUP, delivery_id, pending[1], pending[3]) == 1
            results.append(outcome)
        assert results == ["DONE", "DONE", "REPLAY", "REPLAY"], results
        assert call("XPENDING", STREAM, GROUP)[0] == 0
        assert publish_ready(conn, call) == []
        assert apply_local(conn, 104) == apply_local(conn, 105) == "NOT_READY"
        assert sql(conn, "SELECT task_id,status FROM shipment_task ORDER BY task_id") == (
            (101,"DONE"),(102,"DONE"),(103,"DONE"),(104,"RUNNING"),(105,"READY"))
        assert sql(conn, "SELECT task_id,parcel_count FROM shipment_effect ORDER BY task_id") == (
            (101,1),(102,1),(103,1))
        print("DB rescan queued 101 and never-published 103, not committed 102 / RUNNING 104 / future 105")
        print("two scans: 4 new notifications, 2 new local effects + 2 replays, 3 total effects, no pending entries")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    mysqld, mysql_root, library, redis, cli, root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysqld, mysql_root, library, exercise=lambda cfg, _: exercise(cfg, redis, cli, root))
