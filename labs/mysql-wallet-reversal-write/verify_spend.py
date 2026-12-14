"""Cancellation credit competes with a new spending request in one wallet."""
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
from verify_shared_balance import balance, credits


def apply_spend(conn, wallet, key, units):
    if not isinstance(key, bytes) or not 0 < len(key) <= 40 or type(units) is not int or units <= 0:
        raise ValueError("invalid spend request")
    with conn.cursor() as cur:
        cur.execute("SELECT balance_units FROM wallet WHERE wallet_id=%s FOR UPDATE", (wallet,))
        if cur.fetchone() is None:
            raise ValueError("unknown wallet")
        cur.execute("""SELECT units FROM wallet_spend WHERE wallet_id=%s AND request_id=%s
                       FOR UPDATE""", (wallet, key))
        previous = cur.fetchone()
        if previous is not None:
            return "REPLAY" if previous[0] == units else "CONFLICT"
        cur.execute("""UPDATE wallet SET balance_units=balance_units-%s
                       WHERE wallet_id=%s AND balance_units >= %s""", (units, wallet, units))
        if cur.rowcount != 1:
            return "INSUFFICIENT"
        cur.execute("INSERT INTO wallet_spend VALUES (%s,%s,%s)", (wallet, key, units))
    return "SPENT"


def spend(conn, wallet, key, units):
    with transaction(conn):
        return apply_spend(conn, wallet, key, units)


WAIT = """
SELECT 1 FROM performance_schema.data_lock_waits w
JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
   AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND l.OBJECT_NAME='wallet'
"""


def history(conn, wallet):
    return read(conn, "SELECT request_id,units FROM wallet_spend WHERE wallet_id=%s", (wallet,))


def competing(cfg, obs, wallet, *, commit):
    ready = Queue()
    def contender():
        with closing(pymysql.connect(**cfg)) as db:
            ready.put(db.thread_id())
            return spend(db, wallet, b"new", 7000)

    with closing(pymysql.connect(**cfg)) as owner, ThreadPoolExecutor(max_workers=1) as pool:
        owner.begin()
        assert apply_credit(owner, wallet, 101, "cancel") == ("POSTED", 8000, "cancel")
        worker = pool.submit(contender)
        try:
            waiter = ready.get(timeout=3)
            deadline = time.monotonic() + 4
            while not read(obs, WAIT, (waiter, owner.thread_id())):
                assert not worker.done() and time.monotonic() < deadline, "no observed wallet lock wait"
                time.sleep(.025)
            assert balance(obs, wallet) == 1000
            assert credits(obs, wallet) == history(obs, wallet) == ()
        except BaseException:
            owner.rollback()
            raise
        owner.commit() if commit else owner.rollback()
        assert worker.result(timeout=5) == ("SPENT" if commit else "INSUFFICIENT")

    with closing(pymysql.connect(**cfg)) as fresh:
        if not commit:
            assert balance(obs, wallet) == 1000 and credits(obs, wallet) == history(obs, wallet) == ()
            assert reverse(fresh, wallet, 101, "cancel") == ("POSTED", 8000, "cancel")
            assert balance(obs, wallet) == 9000
            assert spend(fresh, wallet, b"new", 7000) == "SPENT"
        assert balance(obs, wallet) == 2000 and credits(obs, wallet) == ((101, 8000),)
        assert history(obs, wallet) == ((b"new", 7000),)
        assert reverse(fresh, wallet, 101, "cancel-again") == ("REPLAY", 8000, "cancel")
        assert spend(fresh, wallet, b"new", 7000) == "REPLAY"  # Current balance is now < 7000.
        assert spend(fresh, wallet, b"new", 8000) == "CONFLICT"
        assert spend(fresh, wallet, b"another", 2001) == "INSUFFICIENT"
        assert balance(obs, wallet) == 2000 and history(obs, wallet) == ((b"new", 7000),)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as obs:
        assert read(obs, "SELECT VERSION()") == (("8.0.46",),)
        assert read(obs, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(obs, "CREATE DATABASE spend_fixture")
        read(obs, "USE spend_fixture")
        for ddl in ("schema.sql", "spend.sql"):
            for sql in (LAB / ddl).read_text().split(";"):
                if sql.strip():
                    read(obs, sql)
        read(obs, "INSERT INTO wallet VALUES (1,1000),(2,1000),(3,77)")
        read(obs, "INSERT INTO redeem_debit VALUES (1,101,8000,1),(2,101,8000,1)")
        db = dict(cfg, database="spend_fixture")
        competing(db, obs, 1, commit=True)
        competing(db, obs, 2, commit=False)
        assert balance(obs, 3) == 77 and credits(obs, 3) == history(obs, 3) == ()
        print("Observed wallet row waits: cancellation commit 1000+8000-7000=2000; "
              "rollback -> insufficient, no spending or reversal row; retry after real credit -> 2000; "
              "both replay once, changed amount rejected, other wallet unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
