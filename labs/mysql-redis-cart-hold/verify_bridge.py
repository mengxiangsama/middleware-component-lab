from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
import time

import pymysql

from bridge import Fence, decide_prepared, now, prepare, recovery, sweep
from verify import execute, interrupt, main, tx


def abort_while_booking(a, b, holder, fence):
    """Place ABORT just before its commit. Wait for a checked COMMIT to block on that key."""
    with closing(pymysql.connect(**b)) as contender, ThreadPoolExecutor(max_workers=1) as pool:
        execute(contender, "SET SESSION innodb_lock_wait_timeout=8")
        peers = (contender.thread_id(), holder.thread_id())
        with tx(holder):
            execute(holder, "INSERT INTO verdict(op,hold_id,member,qty,decision) VALUES(%s,%s,%s,%s,'ABORT')",
                    (fence.operation, fence.hold_id, fence.member, fence.qty))
            booking = pool.submit(decide_prepared, contender, a, fence, "COMMIT")
            until = time.monotonic() + 4
            # For an implicit insert lock, use transaction ownership, not the lock event thread.
            while not execute(holder, """
                SELECT 1 FROM performance_schema.data_lock_waits w
                JOIN information_schema.innodb_trx r ON w.REQUESTING_ENGINE_TRANSACTION_ID=r.trx_id
                JOIN information_schema.innodb_trx h ON w.BLOCKING_ENGINE_TRANSACTION_ID=h.trx_id
                WHERE r.trx_mysql_thread_id=%s AND h.trx_mysql_thread_id=%s
            """, peers):
                if booking.done() or time.monotonic() >= until:
                    raise AssertionError("expected a real wait on the uncommitted verdict")
                time.sleep(.2)
        assert booking.result(timeout=8) == "ABORT"
    assert execute(holder, "SELECT decision FROM verdict WHERE op=%s", (fence.operation,)) == (("ABORT",),)
    assert not execute(holder, "SELECT qty FROM booked_order WHERE op=%s", (fence.operation,))
    print("checked COMMIT waited for ABORT on the same operation: ABORT won, no order for 2 units")


def exercise(a, b, *, transport=None):
    assert a["port"] != b["port"]
    with closing(pymysql.connect(**a)) as inventory, closing(pymysql.connect(**b)) as orders:
        av = execute(inventory, "SELECT VERSION(), @@server_uuid")[0]
        bv = execute(orders, "SELECT VERSION(), @@server_uuid")[0]
        assert av[0].startswith("8.0.46") and bv[0] == av[0] and av[1] != bv[1]
        execute(inventory, "CREATE DATABASE boundary_lab")
        execute(orders, "CREATE DATABASE boundary_lab")
        for c in (inventory, orders):
            execute(c, "USE boundary_lab")
        execute(inventory, """
            CREATE TABLE reserved(hold_id INT PRIMARY KEY,member INT NOT NULL,qty INT NOT NULL CHECK(qty>0),
                expires_ms BIGINT NOT NULL,state ENUM('CART','FENCED','ORDER','FREE') NOT NULL,
                op VARBINARY(64) UNIQUE) ENGINE=InnoDB
        """)
        execute(orders, """
            CREATE TABLE verdict(op VARBINARY(64) PRIMARY KEY,hold_id INT NOT NULL,member INT NOT NULL,
                qty INT NOT NULL,decision ENUM('PENDING','COMMIT','ABORT') NOT NULL) ENGINE=InnoDB
        """)
        execute(orders, """
            CREATE TABLE booked_order(op VARBINARY(64) PRIMARY KEY,qty INT NOT NULL,
                FOREIGN KEY(op) REFERENCES verdict(op)) ENGINE=InnoDB
        """)
        if transport:
            transport(a, b, inventory, orders)
            return
        expiry = now(inventory) + 1400
        execute(inventory, "INSERT INTO reserved VALUES(1,7,3,%s,'CART',NULL),(2,7,2,%s,'CART',NULL),"
                           "(3,8,1,%s,'CART',NULL)", (expiry, expiry, expiry))
        assert execute(inventory, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='boundary_lab'") == ((1,),)
        assert execute(orders, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='boundary_lab'") == ((2,),)
        f1, f2 = Fence(1,b"one",7,3), Fence(2,b"two",7,2)
        assert prepare(inventory, f1) == prepare(inventory, f2) == "PREPARED"
        assert prepare(inventory, f1) == "PREPARED"
        assert prepare(inventory, Fence(1,b"one",7,2)) == "CONFLICT"
        until = time.monotonic() + 4
        while now(inventory) < expiry:
            assert time.monotonic() < until
            time.sleep(.02)
        assert sweep(inventory, 3)
        assert not sweep(inventory, 1) and not sweep(inventory, 2)
        assert recovery(inventory, orders, f1) == recovery(inventory, orders, f2) == "WAIT"
        assert execute(orders, "SELECT COUNT(*) FROM booked_order") == ((0,),)
        assert execute(inventory, "SELECT SUM(qty) FROM reserved WHERE state='FENCED'") == ((5,),)
        # Commit in one instance and deliberately skip its immediate application in the other.
        primary = a | {"database": "boundary_lab"}
        assert decide_prepared(orders, primary, f1, "COMMIT") == "COMMIT"
        assert decide_prepared(orders, primary, f1, "ABORT") == "COMMIT"
        assert execute(inventory, "SELECT state FROM reserved WHERE hold_id=1") == (("FENCED",),)
        assert recovery(inventory, orders, Fence(1,b"one",7,2)) == "CONFLICT"
        assert decide_prepared(orders, primary, Fence(1,b"one",7,2), "COMMIT") == "CONFLICT"
        abort_while_booking(primary, b | {"database": "boundary_lab"}, orders, f2)
        assert decide_prepared(orders, primary, f2, "COMMIT") == "ABORT"
        # Reopen both connections as a later recovery invocation, not process/network failure.
    with closing(pymysql.connect(**(a | {"database":"boundary_lab"}))) as inventory, \
         closing(pymysql.connect(**(b | {"database":"boundary_lab"}))) as orders:
        assert recovery(inventory, orders, f1) == recovery(inventory, orders, f1) == "ORDER"
        assert recovery(inventory, orders, f2) == recovery(inventory, orders, f2) == "FREE"
        assert not sweep(inventory, 1)
        assert execute(orders, "SELECT op,qty FROM booked_order") == ((b"one",3),)
        result = execute(inventory, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state")
        assert result == (("ORDER",3),("FREE",3)), result
    print("Two independent MySQL 8.0.46 instances (different UUIDs)")
    print("cart expiry: unprepared 1 free, unresolved 5 still fenced; missing decision=WAIT")
    print("late abort cannot undo COMMIT; late commit cannot override ABORT; repeat recovery = order 3 / free 3")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    args = tuple(Path(x).resolve() for x in sys.argv[1:4])
    transport = None
    if sys.argv[4:] == ["--http"]:
        from verify_bridge_http import exercise_http as transport
    elif sys.argv[4:] == ["--mtls"]:
        from verify_bridge_mtls import exercise_mtls as transport
    elif sys.argv[4:] == ["--recovery"]:
        from verify_bridge_recovery import exercise_recovery as transport
    elif sys.argv[4:]:
        raise SystemExit("unexpected arguments")

    def first(a, _):
        main(*args, exercise=lambda b, _data: exercise(a, b, transport=transport))

    main(*args, exercise=first)
