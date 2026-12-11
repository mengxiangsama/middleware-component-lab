"""MySQL tests for a fixed payout list distinct from the live commission feed."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from export import first, page, publish, publish_locked, sql, total, transaction
from verify import interrupt, main

LAB = Path(__file__).resolve().parent
START, END = date(2026, 12, 1), date(2027, 1, 1)
FACTS = [(date(2026, 12, day), ref, amount) for day, ref, amount in (
    (5,b"z",100),(4,b"m",200),(3,b"p",300),(2,b"q",400))]


def insert_auto(conn, day, sort_ref):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO bad_fence (grant_day,sort_ref) VALUES (%s,%s)", (day, sort_ref))
        return cur.lastrowid


def test_bad(cfg, observer):
    sql(observer, """CREATE TABLE bad_fence (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY, grant_day DATE NOT NULL,
        sort_ref VARBINARY(40) NOT NULL
    ) ENGINE=InnoDB AUTO_INCREMENT=98""")
    for i, (day, ref) in enumerate(zip((5, 4, 3), (b"z", b"m", b"m")), 98):
        assert insert_auto(observer, date(2026, 12, day), ref) == i

    with closing(pymysql.connect(**cfg)) as earlier:
        with transaction(earlier):
            assert insert_auto(earlier, date(2026, 12, 4), b"a") == 101
            assert insert_auto(observer, date(2026, 12, 2), b"m") == 102  # Autocommit B.
            assert sql(observer, "SELECT MAX(id),COUNT(*) FROM bad_fence") == ((102, 4),)
            head = sql(observer, """SELECT id,grant_day,sort_ref FROM bad_fence WHERE id<=102
                                    ORDER BY grant_day DESC,sort_ref DESC LIMIT 2""")
            assert [x[0] for x in head] == [98,99]
            _, last_day, last_ref = head[-1]
            q = """SELECT id FROM bad_fence WHERE id<=102
                   AND (grant_day<%s OR (grant_day=%s AND sort_ref<%s))
                   ORDER BY grant_day DESC,sort_ref DESC LIMIT 2"""
            args = (last_day,last_day,last_ref)
            assert sql(observer, q, args) == ((100,), (102,))
        assert sql(observer, q, args) == ((101,), (100,))
        assert sql(observer, "SELECT COUNT(*) FROM bad_fence WHERE id<=102") == ((5,),)
    print("auto ID fence 102: 101 allocated first, committed later; page2 [100,102] -> [101,100], total 4 -> 5")


class RollBackPayout(Exception):
    pass


def test_fixed(cfg, observer):
    for statement in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
        sql(observer, statement)
    sql(observer, "INSERT INTO export_account VALUES (1,0),(2,0)")
    # Lexical references: same date has b'm' above the later backfill b'a'.
    for seq, fact in enumerate(FACTS, 1):
        assert publish(observer, 1, *fact) == seq
    late = (date(2026,12,4), b"a", 500)
    other_late = (date(2026,12,1), b"r", 600)
    waiter = Queue()

    def second_writer():
        with closing(pymysql.connect(**cfg)) as conn:
            sql(conn, "SET SESSION innodb_lock_wait_timeout=8")
            try:
                with transaction(conn):
                    waiter.put(sql(conn, "SELECT CONNECTION_ID()")[0][0])
                    assert publish_locked(conn, 1, *other_late) == 6
                    raise RollBackPayout()
            except RollBackPayout:
                return "ROLLED_BACK"

    with closing(pymysql.connect(**cfg)) as writer, ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(writer):
            assert publish_locked(writer, 1, *late) == 5
            owner = sql(writer, "SELECT CONNECTION_ID()")[0][0]
            contended = pool.submit(second_writer)
            waiting = waiter.get(timeout=4)
            deadline = time.monotonic() + 5
            while not sql(observer, """
                SELECT 1 FROM performance_schema.data_lock_waits w
                JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                   AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                    AND l.OBJECT_SCHEMA='payout_fence_fixture' AND l.OBJECT_NAME='export_account'
                """, (waiting, owner)):
                assert not contended.done() and time.monotonic() < deadline, "no observed account lock wait"
                time.sleep(.025)
            assert publish(observer, 2, FACTS[0][0], FACTS[0][1], 9000) == 1
            scope, head, totals = first(observer, 1, START, END)
            assert (scope.cutoff, head, totals) == (4, tuple(FACTS[:2]), (4,1000))
        assert contended.result(timeout=8) == "ROLLED_BACK"

        cursor = head[-1][:2]
        with closing(pymysql.connect(**cfg)) as page_conn:
            assert page(page_conn, scope, 1, cursor) == tuple(FACTS[2:])
            assert total(page_conn, scope, 1) == (4,1000)
            assert first(page_conn, 1, START, END)[2] == (5,1500)
            assert sql(page_conn, "SELECT published_seq FROM export_account WHERE account_id=1") == ((5,),)
            assert not sql(page_conn, "SELECT 1 FROM export_grant WHERE account_id=1 AND grant_ref='r'")

            assert publish(writer, 1, *other_late) == 6
            assert publish(writer, 1, *late) == 5
            try:
                publish(writer, 1, late[0], late[1], 501)
            except ValueError as exc:
                assert str(exc) == "existing reference has different facts"
            else:
                raise AssertionError("edited payout replay was accepted")

            assert page(page_conn, scope, 1, cursor) == tuple(FACTS[2:])
            assert page(page_conn, scope, 1, FACTS[-1][:2]) == ()
            assert total(page_conn, scope, 1) == (4,1000)
            new_scope, new_head, new_totals = first(page_conn, 1, START, END)
            assert (new_scope.cutoff,new_head,new_totals) == (6,head,(6,2100))
            assert page(page_conn, new_scope, 1, cursor) == (late,FACTS[2])
            assert page(page_conn, new_scope, 1, FACTS[2][:2]) == (FACTS[3],other_late)
            filtered, filtered_head, filtered_totals = first(page_conn, 1, date(2026,12,3), date(2026,12,5))
            assert filtered_head == (FACTS[1],late) and filtered_totals == (3,1000)
            assert page(page_conn, filtered, 1, filtered_head[-1][:2]) == (FACTS[2],)
            assert first(page_conn, 2, START, END)[2] == (1,9000)
            for query in (page,total):
                try:
                    query(page_conn, scope, 2)
                except ValueError:
                    pass
                else:
                    raise AssertionError("scope used with wrong account")
    print("account lock wait; rollback kept seq=5; retry seq=6; second account progressed independently")
    print("fixed export: old page2 stays [p,q], count 4/sum 1000; new export count 6/sum 2100")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as observer:
        assert sql(observer, "SELECT VERSION(),@@innodb_autoinc_lock_mode") == (("8.0.46",2),)
        assert sql(observer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(observer, "CREATE DATABASE payout_fence_fixture")
        sql(observer, "USE payout_fence_fixture")
        same_db = dict(cfg, database="payout_fence_fixture")
        test_bad(same_db, observer)
        test_fixed(same_db, observer)


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
