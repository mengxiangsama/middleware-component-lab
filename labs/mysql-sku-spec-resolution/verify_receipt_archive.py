"""Replays must read an original inactive receipt while/after it moves."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
from threading import Event

import pymysql

from cart import Result, add, reset, snapshot
from cart_receipt_archive import archive
from check import FULL
from check_cart import sql, wait_for
from verify import interrupt, main
from verify_rollover import verify_rollover


def exercise(cfg, data):
    verify_rollover(cfg, data)
    scoped = dict(cfg, database="sku_selection")
    with (closing(pymysql.connect(**scoped)) as worker,
          closing(pymysql.connect(**scoped)) as api,
          closing(pymysql.connect(**scoped)) as obs,
          ThreadPoolExecutor(max_workers=2) as pool):
        sql(obs, "INSERT INTO cart_owner (tenant,buyer) VALUES (7,99)")
        assert add(api, 7, 99, "prior", 205, 1, FULL, delta=2) == Result("added", 501, 2)
        assert archive(worker, 7, 99, "prior") == "active_generation"
        assert reset(api, 7, 99, 1) == "reset"
        assert add(api, 7, 99, "new", 205, 1, FULL, generation=2) == Result("added", 501, 1)
        current = snapshot(obs, 7, 99)

        def stored(table):
            return sql(obs, f"SELECT request_id,quantity_after FROM {table} "
                       "WHERE tenant=7 AND buyer=99 ORDER BY request_id")

        hot = "cart_add_receipt"
        old = "cart_add_receipt_archive"
        def fail():
            assert stored(old) == ()
            assert stored(hot) == ((b"new",1),(b"prior",2))
            raise RuntimeError("before hot receipt delete")

        try:
            archive(worker, 7, 99, "prior", before_delete=fail)
        except RuntimeError as exc:
            assert str(exc) == "before hot receipt delete"
        else:
            raise AssertionError("expected rollback")
        assert stored(old) == () and stored(hot) == ((b"new",1),(b"prior",2))

        inserted, finish = Event(), Event()
        def hold():
            inserted.set()
            if not finish.wait(9):
                raise TimeoutError("archive transaction not released")

        moving = pool.submit(archive, worker, 7, 99, "prior", before_delete=hold)
        try:
            assert inserted.wait(4)
            pending = pool.submit(add, api, 7, 99, "prior", 205, 1, FULL, delta=2)
            wait_for(obs, api, worker, "cart_owner", pending)
        finally:
            finish.set()
        assert moving.result(timeout=8) == "archived"
        assert pending.result(timeout=8) == Result("replay", 501, 2)
        assert stored(hot) == ((b"new",1),) and stored(old) == ((b"prior",2),)
        assert archive(worker, 7, 99, "prior") == "already_archived"
        assert add(api, 7, 99, "prior", 205, 1, FULL, delta=1) == Result("conflict")
        assert add(api, 7, 99, "prior", 205, 1, FULL, delta=2, generation=2) == Result("conflict")
        assert snapshot(obs, 7, 99) == current
        # Synthetic double record: do not silently trust a side or create a new receipt.
        sql(obs, "INSERT INTO cart_add_receipt SELECT * FROM cart_add_receipt_archive "
                 "WHERE tenant=7 AND buyer=99 AND request_id='prior'")
        assert add(api, 7, 99, "prior", 205, 1, FULL, delta=2) == Result("receipt_conflict")
        assert archive(worker, 7, 99, "prior") == "receipt_conflict"
        assert snapshot(obs, 7, 99) == current
        assert sql(obs, "SELECT stock FROM sku WHERE tenant=7 AND product_id=205") == ((4,),)
        print("archive rollback retains hot receipt; real wait after move replays original 2, current cart stays 1")
        print("archive replay, changed request conflict and duplicate hot/archive copies refused; stock stays 4")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("requires assertions")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
