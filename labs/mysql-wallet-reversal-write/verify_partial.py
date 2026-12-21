"""Approved slices of a points debit; never exceed the actual original units."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql
from reverse import transaction
from verify import execute as sql, interrupt, main


def credit(db, wallet, debit, part, units, before_commit=lambda: None):
    key = (wallet, debit)
    ref = (*key, part)
    if type(units) is not int or units <= 0:
        raise ValueError("invalid units")
    with transaction(db):
        if not sql(db, "SELECT units FROM partial_debit WHERE wallet_id=%s AND debit_id=%s FOR UPDATE", key):
            return "NO_DEBIT"
        posted = sql(db, """SELECT units FROM posted_slice
                            WHERE wallet_id=%s AND debit_id=%s AND slice_id=%s FOR UPDATE""", ref)
        if posted:
            return "REPLAY" if posted[0][0] == units else "CONFLICT"
        approved = sql(db, """SELECT units FROM approved_slice
                              WHERE wallet_id=%s AND debit_id=%s AND slice_id=%s FOR UPDATE""", ref)
        if approved != ((units,),):
            return "NOT_APPROVED"
        with db.cursor() as cur:
            cur.execute("""UPDATE partial_debit SET returned=returned+%s
                        WHERE wallet_id=%s AND debit_id=%s AND units-returned >= %s""",
                        (units, *key, units))
            if cur.rowcount != 1:
                return "EXCEEDS_DEBIT"
            cur.execute("INSERT INTO posted_slice VALUES (%s,%s,%s,%s)", (*ref, units))
            cur.execute("UPDATE wallet SET balance_units=balance_units+%s WHERE wallet_id=%s",
                        (units, wallet))
            if cur.rowcount != 1:
                raise RuntimeError("wallet missing")
        before_commit()
        return "POSTED"


WAIT = """SELECT 1 FROM performance_schema.data_lock_waits w
JOIN performance_schema.data_locks l
  ON l.ENGINE=w.ENGINE AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
  AND l.OBJECT_SCHEMA='partial_wallet_lab' AND l.OBJECT_NAME='partial_debit'"""


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE partial_wallet_lab")
        admin.select_db("partial_wallet_lab")
        for stmt in Path(__file__).with_name("partial.sql").read_text().split(";"):
            if stmt.strip():
                sql(admin, stmt)
        sql(admin, "INSERT INTO wallet VALUES (7,1000),(8,2000)")
        sql(admin, "INSERT INTO partial_debit VALUES (7,101,8000,0),(8,101,9000,0)")
        sql(admin, """INSERT INTO approved_slice VALUES
                     (7,101,'A',5000),(7,101,'B',4000),(7,101,'C',3000),(8,101,'A',6000)""")
        local = cfg | {"database": "partial_wallet_lab"}
        waiting = Queue()

        def rival():
            with closing(pymysql.connect(**local)) as db:
                waiting.put(sql(db, "SELECT CONNECTION_ID()")[0][0])
                return credit(db, 7, 101, b"B", 4000)

        def state():
            return (sql(admin, "SELECT balance_units FROM wallet ORDER BY wallet_id"),
                    sql(admin, "SELECT returned FROM partial_debit ORDER BY wallet_id"),
                    sql(admin, "SELECT wallet_id,slice_id,units FROM posted_slice ORDER BY wallet_id,slice_id"))

        with ThreadPoolExecutor(max_workers=1) as pool, closing(pymysql.connect(**local)) as observer:
            # The future is collected by the executor after this transaction commits below.
            results = []

            def submit_rival():
                f = pool.submit(rival)
                results.append(f)
                contender = waiting.get(timeout=4)
                owner = sql(admin, "SELECT CONNECTION_ID()")[0][0]
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline and not f.done():
                    if sql(observer, WAIT, (contender, owner)):
                        return
                    time.sleep(.025)
                raise AssertionError("second approval did not wait on the debit row")

            assert state() == (((1000,), (2000,)), ((0,), (0,)), ())
            assert credit(admin, 7, 101, b"A", 5000, submit_rival) == "POSTED"
            assert results[0].result(8) == "EXCEEDS_DEBIT"
        after_a = (((6000,), (2000,)), ((5000,), (0,)), ((7, b"A", 5000),))
        assert state() == after_a
        assert credit(admin, 7, 101, b"A", 5001) == "CONFLICT"
        assert credit(admin, 7, 101, b"U", 3000) == "NOT_APPROVED"
        assert credit(admin, 8, 101, b"A", 5000) == "NOT_APPROVED"
        print("A=5000 posted; concurrent B=4000 waited then exceeded 8000; balance 1000 -> 6000")

        class FailedBeforeCommit(Exception):
            pass

        def fail():
            raise FailedBeforeCommit

        try:
            credit(admin, 7, 101, b"C", 3000, fail)
        except FailedBeforeCommit:
            pass
        else:
            raise AssertionError("expected failure")
        assert state() == after_a
        assert credit(admin, 7, 101, b"C", 3000) == "POSTED"
        assert credit(admin, 7, 101, b"A", 5000) == "REPLAY"
        assert credit(admin, 7, 101, b"C", 3000) == "REPLAY"
        assert state() == (((9000,), (2000,)), ((8000,), (0,)), ((7, b"A", 5000), (7, b"C", 3000)))
        assert sql(admin, """SELECT d.wallet_id,d.returned,COALESCE(SUM(s.units),0)
                             FROM partial_debit d LEFT JOIN posted_slice s USING (wallet_id,debit_id)
                             GROUP BY d.wallet_id,d.debit_id,d.returned ORDER BY d.wallet_id""") == (
                                 (7, 8000, 8000), (8, 0, 0))
        print("C=3000 write fault rolled all three back; retry fills 8000 exactly; replays and other wallet unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization; assertions required")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
