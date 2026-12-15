from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from hold import change, lock_stock, now_ms, release_due
from multi_handoff import submit
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as root:
        version, = execute(root, "SELECT VERSION()")[0]
        assert version.startswith("8.0.46")
        execute(root, "CREATE DATABASE multi_handoff")
        execute(root, "USE multi_handoff")
        for name in ("schema.sql", "multi_handoff.sql"):
            for sql in (HERE / name).read_text().split(";"):
                if sql.strip():
                    execute(root, sql)
        execute(root, "INSERT INTO stock VALUES(1,5,5),(2,5,5)")
        execute(root, "INSERT INTO checkout_member VALUES(11),(12),(13)")
        cfg = cfg | {"database": "multi_handoff"}

        def snapshot():
            return execute(root, """
                SELECT sku,free_qty,
                    (SELECT COALESCE(SUM(qty),0) FROM cart_hold WHERE active=1 AND sku=s.sku),
                    (SELECT COALESCE(SUM(qty),0) FROM multi_order_line WHERE sku=s.sku)
                FROM stock s ORDER BY sku
            """)

        def counts():
            return execute(root, "SELECT (SELECT COUNT(*) FROM multi_order),"
                                 " (SELECT COUNT(*) FROM multi_order_line)")[0]

        with closing(pymysql.connect(**cfg)) as owner, ThreadPoolExecutor(max_workers=1) as pool:
            assert change(owner, 1, 11, b"cart1", 101, 0, 2)[0] == "ACCEPTED"
            assert change(owner, 2, 11, b"cart2", 102, 0, 2)[0] == "ACCEPTED"
            correct = [(2,102,1,2),(1,101,1,2)]
            assert submit(owner, 11, b"buy", [(2,102,2,2),correct[1]]) == ("QUOTE_CHANGED", 2)
            before = ((1,3,2,0),(2,3,2,0))
            assert snapshot() == before and counts() == (0,0)
            execute(root, """
                CREATE TRIGGER second_line_failure BEFORE INSERT ON multi_order_line FOR EACH ROW
                BEGIN IF NEW.sku=2 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='fixture second row failure'; END IF; END
            """)
            try:
                submit(owner, 11, b"buy", correct)
            except pymysql.MySQLError as err:
                assert err.args == (1644, "fixture second row failure"), err
            else:
                raise AssertionError("expected real second-line failure")
            assert snapshot() == before and counts() == (0,0)
            execute(root, "DROP TRIGGER second_line_failure")
            status, oid = submit(owner, 11, b"buy", correct)
            assert status == "TRANSFERRED" and counts() == (1,2)
            assert snapshot() == ((1,3,0,2),(2,3,0,2))
            assert submit(owner, 11, b"buy", list(reversed(correct))) == ("REPLAY", oid)
            assert submit(owner, 11, b"buy", [(2,102,1,1),correct[1]]) == ("KEY_CONFLICT", None)

            assert change(owner, 1, 12, b"cart1", 201, 0, 1, ttl_ms=1700)[0] == "ACCEPTED"
            _, h = change(owner, 2, 12, b"cart2", 202, 0, 1, ttl_ms=1350)
            owner.begin()
            lock_stock(owner, 2)
            holder = execute(owner, "SELECT CONNECTION_ID()")[0][0]
            ids = Queue()

            def blocked_submit():
                with closing(pymysql.connect(**cfg)) as conn:
                    execute(conn, "SET SESSION innodb_lock_wait_timeout=7")
                    ids.put(execute(conn, "SELECT CONNECTION_ID()")[0][0])
                    return submit(conn, 12, b"wait", [(2,202,1,1),(1,201,1,1)])

            f = pool.submit(blocked_submit)
            try:
                waiter = ids.get(timeout=3)
                stop = time.monotonic() + 4
                while time.monotonic() < stop:
                    if execute(root, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        JOIN performance_schema.data_locks l
                          ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID AND l.ENGINE=w.ENGINE
                        WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND l.OBJECT_NAME='stock'
                    """, (waiter, holder)):
                        break
                    time.sleep(.02)
                else:
                    raise AssertionError("no observed wait on stock")
                while now_ms(root) < h.expires_ms:
                    assert time.monotonic() < stop
                    time.sleep(.02)
            finally:
                owner.commit()
            result = f.result(timeout=7)
            assert result[0] == "EXPIRED"
            assert counts() == (1,2) and snapshot() == ((1,2,1,2),(2,2,1,2))
            assert release_due(owner, 2, 12, 202) == 1
            assert release_due(owner, 2, 12, 202) == 0
            assert snapshot()[1] == (2,3,0,2)

        print(f"MySQL {version}: stale second line and SQL failure at second insert left zero order/lines")
        print("one commit transfers both: per SKU free/cart/order=3/0/2; reversed payload replays original ID")
        print("actual stock lock wait crossed deadline: zero additional orders/lines; due line released once")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
