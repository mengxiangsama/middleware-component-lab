"""Two different redemptions can race on the same wallet, despite debit dedupe."""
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
from verify_write import LAB, read

WAIT_SQL = """
SELECT 1 FROM performance_schema.data_lock_waits w
JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
    AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
  AND l.OBJECT_SCHEMA='shared_wallet_fixture' AND l.OBJECT_NAME='wallet'
"""


def balance(conn, wallet):
    return read(conn, "SELECT balance_units FROM wallet WHERE wallet_id=%s", (wallet,))[0][0]


def credits(conn, wallet):
    return read(conn, """SELECT debit_id,units FROM reversal_credit
                         WHERE wallet_id=%s ORDER BY debit_id""", (wallet,))


def stale_set(conn, wallet, debit, request, prior):
    """Intentional faulty comparison: per-debit safeguards, but stale absolute balance."""
    with conn.cursor() as cur:
        key = (wallet, debit)
        cur.execute("SELECT units,cancel_approved FROM redeem_debit WHERE wallet_id=%s AND debit_id=%s FOR UPDATE", key)
        units, approved = cur.fetchone()
        assert approved
        cur.execute("SELECT units FROM reversal_credit WHERE wallet_id=%s AND debit_id=%s FOR UPDATE", key)
        assert cur.fetchone() is None
        cur.execute("INSERT INTO reversal_credit VALUES (%s,%s,%s,%s)", (*key, units, request))
        cur.execute("UPDATE wallet SET balance_units=%s WHERE wallet_id=%s", (prior + units, wallet))
        assert cur.rowcount == 1
    return ("POSTED", units, request)


def race(cfg, obs, wallet, good):
    expected_credits = ((101, 8000), (102, 6000))
    ready = Queue()

    def post(conn, debit, token, prior):
        return apply_credit(conn, wallet, debit, token) if good else stale_set(conn, wallet, debit, token, prior)

    def contender():
        with closing(pymysql.connect(**cfg)) as conn:
            read(conn, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
            read(conn, "SET SESSION innodb_lock_wait_timeout=8")
            with transaction(conn):
                prior = balance(conn, wallet)
                assert prior == 1000
                ready.put(read(conn, "SELECT CONNECTION_ID()")[0][0])
                result = post(conn, 102, "B", prior)
            return result

    with ThreadPoolExecutor(max_workers=1) as pool, closing(pymysql.connect(**cfg)) as first:
        read(first, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        with transaction(first):
            before = balance(first, wallet)
            assert before == 1000
            assert post(first, 101, "A", before) == ("POSTED", 8000, "A")
            owner = read(first, "SELECT CONNECTION_ID()")[0][0]
            second = pool.submit(contender)
            waiter = ready.get(timeout=4)
            deadline = time.monotonic() + 5
            while not read(obs, WAIT_SQL, (waiter, owner)):
                if second.done():
                    raise AssertionError(f"worker completed without wallet row wait: {second.result()}")
                if time.monotonic() >= deadline:
                    raise AssertionError("wallet row wait not observed")
                time.sleep(.025)
            assert balance(obs, wallet) == 1000 and credits(obs, wallet) == ()
        assert second.result(timeout=5) == ("POSTED", 6000, "B")
    actual = balance(obs, wallet)
    assert credits(obs, wallet) == expected_credits
    assert actual == (15000 if good else 7000)
    if good:
        with closing(pymysql.connect(**cfg)) as fresh:
            assert reverse(fresh, wallet, 102, "retry-B") == ("REPLAY", 6000, "B")
            assert reverse(fresh, wallet, 101, "retry-A") == ("REPLAY", 8000, "A")
        assert balance(obs, wallet) == 15000 and credits(obs, wallet) == expected_credits
    assert balance(obs, 3) == 77 and credits(obs, 3) == ()
    print(f"{'atomic delta + replay' if good else 'stale absolute assignment'}: observed wallet row wait; "
          f"1000 + ledger(8000, 6000) -> balance {actual}")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as obs:
        assert read(obs, "SELECT VERSION()") == (("8.0.46",),)
        assert read(obs, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(obs, "CREATE DATABASE shared_wallet_fixture")
        read(obs, "USE shared_wallet_fixture")
        for statement in (LAB / "schema.sql").read_text().split(";"):
            if statement.strip():
                read(obs, statement)
        read(obs, "INSERT INTO wallet VALUES (1,1000),(2,1000),(3,77)")
        read(obs, """INSERT INTO redeem_debit VALUES
             (1,101,8000,TRUE),(1,102,6000,TRUE),(2,101,8000,TRUE),(2,102,6000,TRUE)""")
        worker_cfg = dict(cfg, database="shared_wallet_fixture")
        race(worker_cfg, obs, 1, False)
        race(worker_cfg, obs, 2, True)


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
