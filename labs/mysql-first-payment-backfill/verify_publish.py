"""Small single-MySQL first-payer report: capture, compare, atomically publish."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from verify import execute as sql, interrupt, main, tx
from verify_impact import AbortTestWrite, accept_payment, day, pay

HERE = Path(__file__).resolve().parent
RECOUNT = """
    SELECT k.scope_key,k.day_local,COUNT(f.member_id)
    FROM (SELECT DISTINCT scope_key,day_local FROM first_day_impact) k
    LEFT JOIN member_first_day f ON f.scope_key=k.scope_key AND f.day_local=k.day_local
    GROUP BY k.scope_key,k.day_local ORDER BY CAST(k.scope_key AS CHAR),k.day_local
"""
HEAD = "SELECT source_generation,published_generation FROM first_report_head WHERE id=1"


@dataclass(frozen=True)
class Candidate:
    generation: int
    rows: tuple


def capture(conn, after_marker=None):
    # Call with an idle connection; both statements must use one consistent view.
    sql(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    sql(conn, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    try:
        generation, _ = sql(conn, HEAD)[0]
        if after_marker:
            after_marker()
        return Candidate(generation, sql(conn, RECOUNT))
    finally:
        conn.rollback()


def publish(conn, candidate, staged=None, before_lock=None):
    with tx(conn):
        if before_lock:
            before_lock(sql(conn, "SELECT CONNECTION_ID()")[0][0])
        current, published = sql(conn, HEAD + " FOR UPDATE")[0]
        if current != candidate.generation:
            return "STALE"
        if published == current:
            return "ALREADY_PUBLISHED"
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO first_report_day VALUES (%s,%s,%s,%s)",
                [(current, *row) for row in candidate.rows],
            )
        sql(conn, "UPDATE first_report_head SET published_generation=%s WHERE id=1", (current,))
        if staged:
            staged()
    return "PUBLISHED"


def published_rows(conn, generation=None):
    if generation is None:
        # One SELECT resolves the pointer and its rows together; do not read the
        # current source facts to fill gaps in a previously published report.
        return sql(conn, """
            SELECT r.generation,r.scope_key,r.day_local,r.first_payers
            FROM first_report_head h JOIN first_report_day r ON r.generation=h.published_generation
            WHERE h.id=1 ORDER BY CAST(r.scope_key AS CHAR),r.day_local
        """)
    return sql(conn, """
        SELECT generation,scope_key,day_local,first_payers FROM first_report_day
        WHERE generation=%s ORDER BY CAST(scope_key AS CHAR),day_local
    """, (generation,))


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE firstpay_publish")
    cfg = dict(cfg, database="firstpay_publish")
    with (closing(pymysql.connect(**cfg)) as ingest, closing(pymysql.connect(**cfg)) as old_worker,
          closing(pymysql.connect(**cfg)) as new_worker, closing(pymysql.connect(**cfg)) as report):
        for file in ("impact-schema.sql", "publish-schema.sql"):
            for statement in filter(str.strip, (HERE / file).read_text().split(";")):
                sql(ingest, statement)
        original = pay("original", 10, "mall", "2026-12-02 16:00:00")
        other = pay("other", 20, "draw", "2026-12-02 16:00:00")
        backfill = pay("backfill", 10, "mall", "2026-12-01 15:59:59.999999")
        assert accept_payment(ingest, original) == "INSERTED"
        assert accept_payment(ingest, other) == "INSERTED"
        initial = capture(old_worker)
        assert initial.generation == 4 and publish(old_worker, initial) == "PUBLISHED"
        old_report = published_rows(report)
        assert old_report == (
            (4, "draw", day("2026-12-03"), 1),
            (4, "mall", day("2026-12-03"), 1),
            (4, "site", day("2026-12-03"), 2),
        )

        # New ingest commits between the old publisher's marker and totals reads.
        def add_history():
            try:
                accept_payment(ingest, backfill, fail=True)
            except AbortTestWrite:
                assert sql(report, HEAD) == ((4, 4),)
            else:
                raise AssertionError("expected source transaction rollback")
            assert accept_payment(ingest, backfill) == "INSERTED"
            assert accept_payment(ingest, backfill) == "REPLAY"
            assert sql(report, HEAD) == ((8, 4),)

        stale = capture(old_worker, after_marker=add_history)
        assert stale == initial
        assert publish(old_worker, stale) == "STALE"  # dirty, even before new publisher wins
        assert published_rows(report) == old_report
        print("real interleaving: RR candidate stays at generation 4; current 8 rejects the slow worker")

        fresh = capture(new_worker)
        assert fresh == Candidate(8, (
            ("draw", day("2026-12-03"), 1),
            ("mall", day("2026-12-01"), 1),
            ("mall", day("2026-12-03"), 0),
            ("site", day("2026-12-01"), 1),
            ("site", day("2026-12-03"), 1),
        ))

        def fail_before_commit():
            assert sql(report, HEAD) == ((8, 4),)
            assert published_rows(report) == old_report
            assert published_rows(report, 8) == ()
            raise AbortTestWrite("staged rows and pointer, simulate transaction abort")

        try:
            publish(new_worker, fresh, staged=fail_before_commit)
        except AbortTestWrite:
            assert sql(report, HEAD) == ((8, 4),)
            assert published_rows(report, 8) == ()
        else:
            raise AssertionError("expected report transaction rollback")

        # Competing publisher reaches the same lock before the winner commits.
        started = Queue()
        new_id = sql(new_worker, "SELECT CONNECTION_ID()")[0][0]
        with ThreadPoolExecutor(max_workers=1) as pool:
            rivals = []

            def see_real_head_wait():
                rivals.append(pool.submit(publish, old_worker, fresh, before_lock=started.put))
                old_id = started.get(timeout=3)
                end = time.monotonic() + 4
                while not sql(report, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE l.OBJECT_SCHEMA='firstpay_publish' AND l.OBJECT_NAME='first_report_head'
                      AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                """, (old_id, new_id)):
                    if rivals[0].done() or time.monotonic() >= end:
                        raise AssertionError("expected actual report head lock wait")
                    time.sleep(.025)
                assert published_rows(report) == old_report

            assert publish(new_worker, fresh, staged=see_real_head_wait) == "PUBLISHED"
            assert rivals[0].result(timeout=5) == "ALREADY_PUBLISHED"
        assert published_rows(report) == tuple((8, *r) for r in fresh.rows)
        assert publish(old_worker, stale) == "STALE"
        assert publish(old_worker, fresh) == "ALREADY_PUBLISHED"
        assert published_rows(report, 4) == old_report
        assert sql(report, "SELECT DISTINCT generation FROM first_report_day ORDER BY generation") == ((4,), (8,))
        print("aborted publish keeps old pointer; retry publishes once and competing publisher really waits")
        print("Dec 03 mall 1 -> 0, site 2 -> 1; Dec 01 mall/site now 1; old generation stays readable")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
