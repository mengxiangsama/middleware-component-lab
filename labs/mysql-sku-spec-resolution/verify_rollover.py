"""Verify active cart generation independently of the SKU revision."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
from threading import Event

import pymysql

from cart import Result, add, reset, snapshot, view
from check import FULL, exercise
from check_cart import exercise_cart, sql, wait_for
from verify import interrupt, main


def verify_rollover(cfg, data):
    exercise(cfg, data)
    exercise_cart(cfg)
    scoped = dict(cfg, database="sku_selection")
    with (closing(pymysql.connect(**scoped)) as editor,
          closing(pymysql.connect(**scoped)) as reader,
          closing(pymysql.connect(**scoped)) as observer,
          ThreadPoolExecutor(max_workers=2) as pool):
        # Use the same SKU as other buyers but an independent cart identity.
        sql(observer, "INSERT INTO cart_owner (tenant,buyer) VALUES (7,88)")
        def add_for(key, gen, delta=1):
            return add(reader, 7, 88, key, 205, 1, FULL, generation=gen, delta=delta)

        assert add_for("accepted", 1, 2) == Result("added", 501, 2)
        first_view = view(observer, 7, 88)
        assert len(first_view) == 1 and first_view[0][4] == 2

        def amounts_and_pause():
            assert view(observer, 7, 88) == first_view
            raise RuntimeError("after delete before generation increment")

        try:
            reset(editor, 7, 88, 1, after_clear=amounts_and_pause)
        except RuntimeError as exc:
            assert str(exc) == "after delete before generation increment"
        else:
            raise AssertionError("must rollback")
        assert view(observer, 7, 88) == first_view
        assert sql(observer, "SELECT generation FROM cart_owner WHERE tenant=7 AND buyer=88") == ((1,),)

        cleared, release = Event(), Event()
        def held():
            cleared.set()
            if not release.wait(10):
                raise TimeoutError("waiting to release test reset")

        resetting = pool.submit(reset, editor, 7, 88, 1, after_clear=held)
        try:
            assert cleared.wait(4)
            pending = pool.submit(add_for, "late", 1)
            wait_for(observer, reader, editor, "cart_owner", pending)
        finally:
            release.set()
        assert resetting.result(timeout=8) == "reset"
        assert pending.result(timeout=8) == Result("stale_cart")
        assert snapshot(observer, 7, 88) == (2, [])
        assert add_for("accepted", 1, 2) == Result("replay", 501, 2)
        assert add_for("accepted", 2, 2) == Result("conflict")
        assert add_for("new", 2) == Result("added", 501, 1)
        assert reset(editor, 7, 88, 1) == "stale_cart"
        assert add_for("accepted", 1, 2) == Result("replay", 501, 2)
        gen, final = snapshot(observer, 7, 88)
        assert gen == 2 and len(final) == 1 and final[0][4] == 1
        assert sql(observer, """SELECT request_id,quantity_after FROM cart_add_receipt
                    WHERE tenant=7 AND buyer=88 ORDER BY request_id""") == ((b"accepted",2),(b"new",1))
        assert sql(observer, "SELECT stock FROM sku WHERE tenant=7 AND product_id=205") == ((4,),)
        print("cart reset: rollback keeps old 2; lock wait then stale new request; replay returns old 2")
        print("same request in generation 2 conflicts; active cart 1; stock 4; stale reset does not clear")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("requires assertions")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=verify_rollover)
