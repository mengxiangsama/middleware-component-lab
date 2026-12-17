from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from publish_pair import publish_next, receive, snapshot
from verify import execute, interrupt, main


class AbortPublication(Exception):
    pass


def wait_on_head(conn, waiter, holder, future):
    until = time.monotonic() + 5
    while not execute(conn, """
        SELECT 1 FROM performance_schema.data_lock_waits w
        JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
        JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
             AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
        WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
          AND l.OBJECT_SCHEMA='paired_report_lab' AND l.OBJECT_NAME='released_segment'
          AND l.INDEX_NAME='PRIMARY' AND l.LOCK_TYPE='RECORD'
    """, (waiter, holder)):
        assert not future.done() and time.monotonic() < until, "missing head lock wait"
        time.sleep(0.02)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as observer:
        assert execute(observer, "SELECT VERSION(),@@transaction_isolation,@@bind_address") == (
                ("8.0.46", "REPEATABLE-READ", "127.0.0.1"),)
        assert execute(observer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        execute(observer, "CREATE DATABASE paired_report_lab")
        execute(observer, "USE paired_report_lab")
        source = Path(__file__).with_name("publication.sql").read_text()
        ddl = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("--"))
        for sql in filter(str.strip, ddl.split(";")):
            execute(observer, sql)
        execute(observer, """
            INSERT INTO released_segment VALUES (1,0,4000,1000),(2,0,4100,1000),(3,0,4001,999),(5,0,4001,999),(6,0,4100,1000)
        """)
        execute(observer, """
            INSERT INTO conversion_plan VALUES (1,1,'a',600),(1,2,'b',400),(2,1,'a',1000),(3,1,'a',800),(5,1,'a',800),(6,1,'a',600),(6,2,'b',400)
        """)
        config = dict(cfg, database="paired_report_lab")

        def raw_total():
            # How the source sum would look if consumed immediately. Uses actual
            # separately committed fixture ledger rows and a fixed initial baseline.
            return execute(observer, """
                SELECT 5000 + COALESCE(SUM(CASE side
                        WHEN 'WALLET' THEN units ELSE -units END),0)
                FROM conversion_leg WHERE member_id=1
            """)[0][0]

        waiting = Queue()

        def competing():
            with closing(pymysql.connect(**config)) as db:
                execute(db, "SET SESSION innodb_lock_wait_timeout=8")
                waiting.put(execute(db, "SELECT CONNECTION_ID()")[0][0])
                return publish_next(db, 1)

        with (closing(pymysql.connect(**config)) as wallet, closing(pymysql.connect(**config)) as bag,
              closing(pymysql.connect(**config)) as publisher, ThreadPoolExecutor(max_workers=1) as pool):
            assert receive(bag, 1, b"b", "BAG", 400) == "RECORDED"
            assert receive(wallet, 1, b"b", "WALLET", 400) == "RECORDED"
            assert publish_next(publisher, 1) == ("WAIT_LEGS", 1)
            assert receive(wallet, 1, b"a", "WALLET", 600) == "RECORDED"
            assert receive(wallet, 1, b"a", "WALLET", 600) == "REPLAY"
            assert publish_next(publisher, 1) == ("WAIT_LEGS", 1)
            assert raw_total() == 5600
            assert snapshot(observer, 1) == ((0, 4000, 1000, 0),)
            # A fresh report reads committed data throughout, but ONLY the projection.
            print("raw total=5600 after wallet only; report stays 4000+1000, not included; completed seq 2 waits")

            assert receive(bag, 1, b"a", "BAG", 600) == "RECORDED"
            holder = execute(publisher, "SELECT CONNECTION_ID()")[0][0]
            pending = []

            def check_while_locked():
                assert snapshot(publisher, 1) == ((1, 4600, 400, 0),)
                job = pool.submit(competing)
                pending.append(job)
                wait_on_head(observer, waiting.get(timeout=4), holder, job)
                assert snapshot(observer, 1) == ((0, 4000, 1000, 0),)

            assert publish_next(publisher, 1, before_commit=check_while_locked) == ("PUBLISHED", 1)
            assert pending[0].result(timeout=5) == ("PUBLISHED", 2)
            assert raw_total() == 5000
            assert snapshot(observer, 1) == ((2, 5000, 0, 0),)
            assert receive(bag, 1, b"a", "BAG", 600) == "REPLAY"
            assert publish_next(publisher, 1) == ("WAIT_PLAN", 3)
            assert receive(bag, 1, b"a", "BAG", 599) == "CONFLICT"
            assert execute(observer, """
                SELECT conflicting_units FROM conversion_dispute WHERE member_id=1 AND seq=1
            """) == ((599,),)
            assert snapshot(observer, 1) == ((2, 5000, 0, None),)
            print("publisher waited on member primary row; published seq 1 then seq 2 once; end 5000+0, not included")

            assert receive(wallet, 2, b"a", "WALLET", 1000) == "RECORDED"
            assert receive(bag, 2, b"a", "BAG", 1000) == "RECORDED"

            def fail():
                assert snapshot(publisher, 2) == ((1, 5100, 0, 1),)
                assert snapshot(observer, 2) == ((0, 4100, 1000, 1),)
                raise AbortPublication

            try:
                publish_next(publisher, 2, before_commit=fail)
            except AbortPublication:
                pass
            else:
                raise AssertionError("expected injected rollback")
            assert snapshot(observer, 2) == ((0, 4100, 1000, 1),)
            assert publish_next(publisher, 2) == ("PUBLISHED", 1)
            assert snapshot(observer, 2) == ((1, 5100, 0, 1),)

            assert receive(wallet, 3, b"missing", "WALLET", 800) == "UNKNOWN_REFERENCE"
            assert receive(wallet, 3, b"a", "WALLET", 800) == "RECORDED"
            assert receive(wallet, 3, b"a", "WALLET", 799) == "CONFLICT"
            assert receive(wallet, 3, b"a", "WALLET", 797) == "CONFLICT"
            assert receive(bag, 3, b"a", "BAG", 800) == "RECORDED"
            assert execute(observer, """
                SELECT conflicting_units FROM conversion_dispute WHERE member_id=3 ORDER BY conflicting_units
            """) == ((797,), (799,))
            assert publish_next(publisher, 3) == ("REVIEW", 1)
            assert snapshot(observer, 3) == ((0, 4001, 999, 0),)
            assert receive(wallet, 5, b"a", "WALLET", 799) == "RECORDED"
            assert receive(bag, 5, b"a", "BAG", 800) == "RECORDED"
            assert publish_next(publisher, 5) == ("REVIEW", 1)
            assert snapshot(observer, 5) == ((0, 4001, 999, 0),)
            assert publish_next(publisher, 4) == ("BASELINE_REQUIRED", None)
            assert receive(wallet, 6, b"a", "WALLET", 600) == "RECORDED"
            assert receive(bag, 6, b"a", "BAG", 600) == "RECORDED"
            assert receive(wallet, 6, b"b", "WALLET", 400) == "RECORDED"
            assert receive(bag, 6, b"b", "BAG", 400) == "RECORDED"
            assert receive(bag, 6, b"a", "BAG", 600) == "REPLAY"
            assert snapshot(observer, 6) == ((0, 4100, 1000, 1),)
            conflict = []

            def late_conflict():
                with closing(pymysql.connect(**config)) as db:
                    execute(db, "SET SESSION innodb_lock_wait_timeout=8")
                    waiting.put(execute(db, "SELECT CONNECTION_ID()")[0][0])
                    return receive(db, 6, b"a", "BAG", 599)

            def race():
                job = pool.submit(late_conflict)
                conflict.append(job)
                wait_on_head(observer, waiting.get(timeout=4), holder, job)
                assert snapshot(observer, 6) == ((0, 4100, 1000, 1),)

            assert publish_next(publisher, 6, before_commit=race) == ("PUBLISHED", 1)
            assert conflict[0].result(timeout=5) == "CONFLICT"
            assert snapshot(observer, 6) == ((1, 4700, 400, None),)
            assert publish_next(publisher, 6) == ("HISTORICAL_REVIEW", 1)
            assert receive(bag, 6, b"a", "BAG", 600) == "REPLAY"
            assert snapshot(observer, 6) == ((1, 4700, 400, None),)
            assert snapshot(observer, 2) == ((1, 5100, 0, 1),)
            print("historical conflict waited at publication; 5100 is UNKNOWN, not eligible; ready seq 2 blocked; other member eligible")
            print("rollback keeps both balances and seq; retry includes 5100; disagreeing leg and missing baseline held")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
