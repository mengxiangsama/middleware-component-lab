from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from reverse import apply_credit, reverse, transaction
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


class InjectedFailure(Exception):
    pass


def read(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as observer:
        def snapshot(conn, wallet_id, debit_id):
            balance, = read(conn, "SELECT balance_units FROM wallet WHERE wallet_id=%s", (wallet_id,))
            credits = read(conn, """SELECT units,initial_request FROM reversal_credit
                                    WHERE wallet_id=%s AND debit_id=%s""", (wallet_id, debit_id))
            return (balance[0], credits)

        assert read(observer, "SELECT VERSION()") == (("8.0.46",),)
        assert read(observer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(observer, "CREATE DATABASE reversal_write_fixture")
        read(observer, "USE reversal_write_fixture")
        for statement in (LAB / "schema.sql").read_text().split(";"):
            if statement.strip():
                read(observer, statement)
        read(observer, "INSERT INTO wallet VALUES (1,1000),(2,3000),(3,9223372036854775800),(4,77)")
        read(observer, """INSERT INTO redeem_debit VALUES
             (1,101,8000,TRUE),(2,202,6000,TRUE),(3,303,20,TRUE),(4,404,70,FALSE)""")
        read(observer, "CREATE TABLE offer (offer_id BIGINT PRIMARY KEY, list_units BIGINT)")
        read(observer, "INSERT INTO offer VALUES (1,10000)")
        read(observer, "UPDATE offer SET list_units=12000 WHERE offer_id=1")
        worker_cfg = dict(cfg, database="reversal_write_fixture")

        contender_id = Queue()

        def competitor():
            with closing(pymysql.connect(**worker_cfg)) as conn:
                read(conn, "SET SESSION innodb_lock_wait_timeout=8")
                read(conn, "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                with transaction(conn):
                    assert snapshot(conn, 1, 101) == (1000, ())  # Old committed view before the wait.
                    contender_id.put(read(conn, "SELECT CONNECTION_ID()")[0][0])
                    result = apply_credit(conn, 1, 101, "retry-B")
                return result

        with ThreadPoolExecutor(max_workers=1) as threads:
            with closing(pymysql.connect(**worker_cfg)) as writer:
                with transaction(writer):
                    assert apply_credit(writer, 1, 101, "request-A") == ("POSTED",8000,"request-A")
                    writer_id = read(writer, "SELECT CONNECTION_ID()")[0][0]
                    second = threads.submit(competitor)
                    other_id = contender_id.get(timeout=4)
                    deadline = time.monotonic() + 5
                    while not read(observer, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                            AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                        WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND l.OBJECT_NAME='redeem_debit'
                    """, (other_id,writer_id)):
                        if second.done() or time.monotonic() >= deadline:
                            raise AssertionError("no observed wait on original debit")
                        time.sleep(0.025)
                    assert snapshot(observer,1,101) == (1000,())
                assert second.result(timeout=5) == ("REPLAY",8000,"request-A")
        assert snapshot(observer,1,101) == (9000,((8000,"request-A"),))
        with closing(pymysql.connect(**worker_cfg)) as writer:
            assert reverse(writer, 1, 101, "late-C") == ("REPLAY",8000,"request-A")
            print("competing request had an old snapshot and waited on debit; original 8000 credited once, balance 1000 -> 9000, not list 12000")

            def stop_after_credit():
                assert snapshot(writer,2,202) == (3000,((6000,"first-D"),))
                assert snapshot(observer,2,202) == (3000,())
                raise InjectedFailure()

            try:
                with transaction(writer):
                    apply_credit(writer, 2, 202, "first-D", after_credit=stop_after_credit)
            except InjectedFailure:
                pass
            else:
                raise AssertionError("missing injected interruption")
            assert snapshot(observer,2,202) == (3000,())
            assert reverse(writer, 2, 202, "retry-D") == ("POSTED",6000,"retry-D")
            assert snapshot(observer,2,202) == (9000,((6000,"retry-D"),))

            try:
                reverse(writer, 3, 303, "overflow")
            except pymysql.MySQLError as exc:
                assert exc.args[0] == 1690, exc
            else:
                raise AssertionError("expected MySQL balance overflow")
            assert snapshot(observer,3,303) == (9223372036854775800,())
            print("failure after inserting credit and actual MySQL balance overflow both leave no new credit or balance change")

            for wallet_id, debit_id, error in ((2,101,"original debit not found in selected wallet"),
                                               (4,404,"cancellation not approved")):
                try:
                    reverse(writer,wallet_id,debit_id,"not-authorized")
                except ValueError as exc:
                    assert str(exc) == error, exc
                else:
                    raise AssertionError("invalid reversal accepted")
            assert snapshot(observer,4,404) == (77,())
            assert snapshot(observer,2,101) == (9000,())


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
