"""Exercise a real InnoDB DDL/reader queue using separate sessions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql
from verify import execute, interrupt, main

DB = "instant_mdl_lab"
DDL = "ALTER TABLE orders ADD COLUMN shipping_state VARCHAR(16) NOT NULL DEFAULT 'PENDING', ALGORITHM=INSTANT"
OLD_SELECT = "SELECT order_id, cents FROM orders ORDER BY order_id"
BASE = ((101, 1990),)


def pending(db, ident):
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        status = execute(db, "SELECT STATE FROM information_schema.PROCESSLIST WHERE ID=%s", (ident,))
        if status == (("Waiting for table metadata lock",),):
            return
        time.sleep(.025)
    raise AssertionError(f"session {ident} never showed table metadata wait: {status}")


def exercise(config, data):
    with closing(pymysql.connect(**config)) as holder, closing(pymysql.connect(**config)) as observer:
        version, datadir = execute(holder, "SELECT VERSION(), @@datadir")[0]
        assert version == "8.0.46" and Path(datadir) == data, (version, datadir)
        execute(holder, f"CREATE DATABASE {DB}")
        execute(holder, f"USE {DB}")
        execute(holder, """CREATE TABLE orders (order_id BIGINT PRIMARY KEY,
            cents INT UNSIGNED NOT NULL) ENGINE=InnoDB""")
        execute(holder, "INSERT INTO orders (order_id,cents) VALUES (101,1990)")
        holder.commit()
        holder.begin()
        assert execute(holder, OLD_SELECT) == BASE

        def launch(sql, identity, budget):
            with closing(pymysql.connect(**config)) as db:
                execute(db, f"USE {DB}")
                execute(db, "SET SESSION lock_wait_timeout=%s", (budget,))
                identity.put(execute(db, "SELECT CONNECTION_ID()")[0][0])
                try:
                    return execute(db, sql)
                except pymysql.MySQLError as exc:
                    return exc.args[0]

        with ThreadPoolExecutor(max_workers=2) as workers:
            ddl_id, reader_id = Queue(), Queue()
            try:
                ddl = workers.submit(launch, DDL, ddl_id, 5)
                pending(observer, ddl_id.get(timeout=2))
                reader = workers.submit(launch, OLD_SELECT, reader_id, 8)
                pending(observer, reader_id.get(timeout=2))
                assert ddl.result(timeout=7) == 1205
                # Still inside the holding transaction: no DDL or holder commit
                # was needed for the queued compatible reader to recover.
                assert reader.result(timeout=2) == BASE
                assert execute(observer, """SELECT COUNT(*) FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA=%s AND TABLE_NAME='orders' AND COLUMN_NAME='shipping_state'""",
                    (DB,)) == ((0,),)
                print("pending INSTANT DDL queued a later reader; DDL 1205, reader returned 101/1990 before holder commit")
            finally:
                holder.rollback()

        execute(holder, "SET SESSION lock_wait_timeout=5")
        execute(holder, DDL)
        assert execute(holder, "SELECT shipping_state FROM orders WHERE order_id=101") == (("PENDING",),)
        execute(holder, "INSERT INTO orders (order_id,cents) VALUES (102,590)")
        assert execute(holder, OLD_SELECT) == ((101, 1990), (102, 590))
        assert execute(holder, "SELECT order_id,shipping_state FROM orders ORDER BY order_id") == (
            (101, "PENDING"), (102, "PENDING"))
        holder.commit()
        assert execute(observer, "SELECT SUM(cents) FROM instant_mdl_lab.orders") == ((2580,),)
        print("after holder released: same DDL succeeded; old explicit write/read and new default both verified")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:4]), exercise=exercise)
