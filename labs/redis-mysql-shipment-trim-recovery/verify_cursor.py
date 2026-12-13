"""A bounded Redis PEL scan reaches later idle shipment work despite an empty page."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import interrupt, main
from verify_trim import ACK, GROUP, LAB, STREAM, apply_local, isolated_redis, sql

IDLE = 60_000
HEAD = "0-0"
WORKER = "rescuer-run-1"


def claim_page(call, cursor):
    next_cursor, messages, deleted = call(
        "XAUTOCLAIM", STREAM, GROUP, WORKER, IDLE, cursor, "COUNT", 1)
    return next_cursor, messages, deleted


def recover_slice(conn, call, cursor, max_pages):
    """A small work budget per tick; resume the returned cursor on the next tick."""
    outcomes, dropped = [], []
    for _ in range(max_pages):
        cursor, messages, deleted = claim_page(call, cursor)
        # Deleted IDs are a missing-notification signal; not proof of business completion.
        dropped.extend(deleted)
        for stream_id, fields in messages:
            assert fields[0] == "task_id" and len(fields) == 2
            pending = call("XPENDING", STREAM, GROUP, stream_id, stream_id, 1)
            if len(pending) != 1 or pending[0][1] != WORKER:
                continue
            delivery_count = pending[0][3]
            assert delivery_count >= 2
            result = apply_local(conn, int(fields[1]))
            if result not in ("DONE", "REPLAY"):
                continue
            acked = call("--eval", ACK, STREAM, ",", GROUP, stream_id, WORKER, delivery_count)
            outcomes.append((int(fields[1]), result, acked))
        # Not "if not messages": empty pages with a next cursor are possible.
        if cursor == HEAD:
            break
    return cursor, outcomes, dropped


def exercise(cfg, redis, cli, root):
    with closing(pymysql.connect(**cfg)) as conn, isolated_redis(redis, cli, root) as call:
        assert sql(conn, "SELECT VERSION(),@@default_storage_engine") == (("8.0.46", "InnoDB"),)
        assert sql(conn, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(conn, "CREATE DATABASE shipment_claim_cursor")
        sql(conn, "USE shipment_claim_cursor")
        for statement in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
            sql(conn, statement)
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO shipment_task VALUES (%s,%s,'2000-01-01')",
                            [(100+n, "READY" if n in (9, 11, 12) else "RUNNING")
                             for n in range(1, 13)])
        assert call("XGROUP", "CREATE", STREAM, GROUP, HEAD, "MKSTREAM") == "OK"
        for n in range(1, 13):
            assert call("XADD", STREAM, f"{n}-0", "task_id", 100+n) == f"{n}-0"
        expected = [[f"{n}-0", ["task_id", str(100+n)]] for n in range(1, 13)]
        assert call("XREADGROUP", "GROUP", GROUP, "original", "STREAMS", STREAM, ">") == [[STREAM, expected]]
        assert apply_local(conn, 112) == "DONE"  # Simulates DB commit followed by lost ACK.
        assert call("XREADGROUP", "GROUP", GROUP, WORKER, "STREAMS", STREAM, ">") is None
        # Set fixture idle times deterministically. JUSTID does not bump the delivery count.
        for n in (11, 12):
            assert call("XCLAIM", STREAM, GROUP, "original", 0, f"{n}-0",
                        "IDLE", 2*IDLE, "JUSTID") == [f"{n}-0"]

        # Repeatedly stopping on an empty page and restarting at the head
        # neither claims the old reminders nor creates an effect for task 111.
        for _ in range(2):
            result = claim_page(call, HEAD)
            assert result == ("11-0", [], []), result
        assert call("XPENDING", STREAM, GROUP)[0] == 12
        assert sql(conn, "SELECT task_id,status FROM shipment_task WHERE task_id IN (109,111,112) ORDER BY task_id") == (
            (109, "READY"), (111, "READY"), (112, "DONE"))
        assert sql(conn, "SELECT task_id,parcel_count FROM shipment_effect") == ((112, 1),)
        print("two scans from 0-0: empty bodies but next=11-0; 12 pending, task 111 still READY")

        # Only one scan page per tick for this example; the next tick resumes.
        after_first, outcomes, dropped = recover_slice(conn, call, HEAD, 1)
        assert (after_first, outcomes, dropped) == ("11-0", [], [])
        after_second, outcomes, dropped = recover_slice(conn, call, after_first, 1)
        assert (after_second, outcomes, dropped) == ("12-0", [(111, "DONE", 1)], [])
        end, outcomes, dropped = recover_slice(conn, call, after_second, 1)
        assert (end, outcomes, dropped) == (HEAD, [(112, "REPLAY", 1)], [])
        assert call("XPENDING", STREAM, GROUP)[0] == 10
        assert sql(conn, "SELECT task_id,parcel_count FROM shipment_effect ORDER BY task_id") == (
            (111, 1), (112, 1))
        print("resume 11-0 then 12-0: task 111 completed once; task 112 replayed, two guarded ACKs")

        # 0-0 is end of this pass, not the lasting absence of recoverable entries.
        assert call("XCLAIM", STREAM, GROUP, "original", 0, "9-0",
                    "IDLE", 2*IDLE, "JUSTID") == ["9-0"]
        assert recover_slice(conn, call, HEAD, 2) == (HEAD, [(109, "DONE", 1)], [])
        rows = call("XPENDING", STREAM, GROUP, "-", "+", 12)
        assert [(r[0], r[1], r[3]) for r in rows] == [(f"{n}-0", "original", 1) for n in (*range(1,9), 10)]
        assert sql(conn, "SELECT task_id,parcel_count FROM shipment_effect ORDER BY task_id") == (
            (109, 1), (111, 1), (112, 1))
        assert sql(conn, "SELECT COUNT(*) FROM shipment_task WHERE status='RUNNING'") == ((9,),)
        print("next pass visited formerly fresh 109; nine active deliveries were untouched; three local effects total")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    mysqld, mysql_root, library, redis, cli, root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysqld, mysql_root, library, exercise=lambda cfg, _: exercise(cfg, redis, cli, root))
