"""Synthetic verified refund and return facts, real MySQL state and contention."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys

import pymysql

from coupon_return import reconcile
from refund_adjustment import wait_on_primary
from verify import execute, interrupt, main


def exercise(config, _data):
    with closing(pymysql.connect(**config)) as setup:
        execute(setup, "CREATE DATABASE paid_coupon_lab")
    cfg = dict(config, database="paid_coupon_lab")

    def refund(db, number, event, amount, **kwargs):
        return reconcile(db, number, refund=(str(number).encode(), event, amount), **kwargs)

    def state(db, number):
        return execute(db, """SELECT o.refunded_minor, o.all_items_proof, o.return_result,
                c.state,c.held_order,c.generation,c.expires_at
            FROM paid_coupon_order o JOIN paid_coupon_wallet c ON o.coupon_id=c.id WHERE o.id=%s""", (number,))[0]

    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as observer:
        for stmt in filter(str.strip, Path(__file__).with_name("coupon-return.sql").read_text().split(";")):
            execute(writer, stmt)
        for n, policy, expiry in [(10, "FULL_RETURN", "2099-01-01"), (20, "FULL_RETURN", "2000-01-01"),
                                   (30, "NEVER", "2099-01-01"), (40, "FULL_RETURN", "2099-01-01")]:
            execute(writer, """INSERT INTO paid_coupon_order
                (id,payment_id,paid_minor,coupon_id,coupon_generation,return_policy)
                VALUES(%s,%s,100,%s,1,%s)""", (n, str(n).encode(), n, policy))
            execute(writer, "INSERT INTO paid_coupon_wallet VALUES(%s,1,%s,'USED',%s)", (n, n, expiry))

        baseline = state(observer, 10)
        assert refund(writer, 10, b"first", 60) == "WAIT_BOTH"
        assert reconcile(writer, 10, refund=(b"40", b"other-order", 40)) == "WRONG_PAYMENT"
        assert refund(writer, 10, b"first", 59) == "REFUND_CONFLICT"
        assert refund(writer, 10, b"overflow", 41) == "OVER_REFUND"
        assert refund(writer, 10, b"last", 40) == "WAIT_BOTH"
        assert state(observer, 10)[:5] == (100, None, None, "USED", 10)
        print("Confirmed 60 + 40 cents, but items not returned: coupon still USED.")

        def abort():
            assert state(observer, 10)[:5] == (100, None, None, "USED", 10)
            raise RuntimeError("injected after both writes")

        try:
            reconcile(writer, 10, return_proof=b"full-return-10", before_commit=abort)
        except RuntimeError as error:
            assert str(error) == "injected after both writes"
        else:
            raise AssertionError("no rollback")
        assert state(observer, 10)[:5] == (100, None, None, "USED", 10)
        assert reconcile(writer, 10, return_proof=b"full-return-10") == "READY"
        assert state(observer, 10) == (100, b"full-return-10", "READY", "READY", None, 1, baseline[-1])
        # A later checkout legitimately holds the same issued coupon, with a new generation.
        execute(writer, "UPDATE paid_coupon_wallet SET state='USED',held_order=99,generation=2 WHERE id=10")
        assert refund(writer, 10, b"last", 40) == ("REPLAY", "READY")
        assert reconcile(writer, 10, return_proof=b"full-return-10") == ("REPLAY", "READY")
        assert reconcile(writer, 10, return_proof=b"different") == "PROOF_CONFLICT"
        assert state(observer, 10)[3:] == ("USED", 99, 2, baseline[-1])

        # Opposite event order: the warehouse certifies all goods before final cash settlement.
        assert reconcile(writer, 20, return_proof=b"full-20") == "WAIT_BOTH"
        expired_at = state(observer, 20)[-1]
        assert refund(writer, 20, b"all", 100) == "EXPIRED"
        assert state(observer, 20)[3:] == ("EXPIRED", None, 1, expired_at)
        assert reconcile(writer, 30, return_proof=b"full-30") == "POLICY_NO_RETURN"
        assert refund(writer, 30, b"all", 100) == "POLICY_NO_RETURN"
        assert state(observer, 30)[2:5] == (None, "USED", 30)

        with ThreadPoolExecutor(max_workers=1) as threads:
            ids = Queue()
            pending = []
            owner = execute(writer, "SELECT CONNECTION_ID()")[0][0]

            def claimant():
                with closing(pymysql.connect(**cfg)) as db:
                    ids.put(execute(db, "SELECT CONNECTION_ID()")[0][0])
                    return refund(db, 40, b"last", 40)

            assert reconcile(writer, 40, return_proof=b"full-40") == "WAIT_BOTH"
            assert refund(writer, 40, b"first", 60) == "WAIT_BOTH"

            def await_contender():
                future = threads.submit(claimant)
                pending.append(future)
                wait_on_primary(observer, ids.get(timeout=4), owner, "paid_coupon_order", future)
                assert state(observer, 40)[:5] == (60, b"full-40", None, "USED", 40)

            assert refund(writer, 40, b"last", 40, before_commit=await_contender) == "READY"
            assert pending[0].result(timeout=5) == ("REPLAY", "READY")
        assert state(observer, 40)[:5] == (100, b"full-40", "READY", "READY", None)
        assert execute(observer, "SELECT COUNT(*) FROM confirmed_coupon_refund WHERE payment_id=%s", (b"40",)) == ((2,),)
        print("Full-return proof and confirmed cash required; actual PK wait, rollback and replay pass.")
        print("Usable coupon released once; expired stays expired; no-return policy and later use unchanged.")
        print("MySQL", execute(observer, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
