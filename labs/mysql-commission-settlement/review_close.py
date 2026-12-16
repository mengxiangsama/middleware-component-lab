"""Close an already-settled refund review without posting a monetary movement."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys

import pymysql

from refund_adjustment import wait_on_primary
from refund_release import DAY, apply_refund, release_locked
from verify import DDL, execute as sql, interrupt, main, post, tx

HERE = Path(__file__).resolve().parent


def close_locked(db, refund, reviewer, evidence):
    """Caller owns the transaction; reviewer is a verified server-side identity."""
    for raw, max_len in ((refund, 64), (reviewer, 64), (evidence, 128)):
        if type(raw) is not bytes or not 1 <= len(raw) <= max_len:
            raise ValueError("missing or invalid evidence/identity")
    if sql(db, "SELECT disposition FROM commission_refund_ledger WHERE refund_id=%s FOR UPDATE",
           (refund,)) != (("SETTLED_REVIEW",),):
        raise ValueError("not an already-settled refund review")
    old = sql(db, "SELECT reviewer,evidence_ref,decision FROM commission_refund_resolution WHERE refund_id=%s",
              (refund,))
    payload = reviewer, evidence, "NO_RECOVERY"
    if old:
        return ("REPLAY", *old[0]) if old[0] == payload else ("CONFLICT", *old[0])
    sql(db, """INSERT INTO commission_refund_resolution (refund_id,reviewer,evidence_ref,decision)
               VALUES (%s,%s,%s,'NO_RECOVERY')""", (refund, reviewer, evidence))
    return ("CLOSED", *payload)


def exercise(config, _):
    with closing(pymysql.connect(**config)) as db:
        sql(db, "CREATE DATABASE review_lab")
    cfg = dict(config, database="review_lab")
    with closing(pymysql.connect(**cfg)) as first, closing(pymysql.connect(**cfg)) as obs:
        for stmt in DDL:
            sql(first, stmt)
        for file in ("refund-adjustment.sql", "refund-release.sql", "review-close.sql"):
            for stmt in filter(str.strip, (HERE / file).read_text().split(";")):
                sql(first, stmt)
        sql(first, "INSERT INTO account VALUES ('seller',0,0)")
        with tx(first):
            sql(first, "INSERT INTO pending_commission VALUES ('P','seller',19999,100,0,199,'PENDING')")
            assert post(first, "seller", "EARN", b"P", 19999, 100, DAY) == "posted"
        assert apply_refund(cfg, b"P", b"already-applied", 1)[0] == "APPLIED"
        with tx(first):
            assert release_locked(first, b"P") == ("RELEASED", 199)
        assert apply_refund(cfg, b"P", b"R", 100)[0] == "SETTLED_RECONCILE"
        assert apply_refund(cfg, b"P", b"R2", 200)[0] == "SETTLED_RECONCILE"

        pending = """SELECT r.refund_id FROM commission_refund_ledger r
                     LEFT JOIN commission_refund_resolution c USING(refund_id)
                     WHERE r.disposition='SETTLED_REVIEW' AND c.refund_id IS NULL ORDER BY r.refund_id"""
        initial = sql(obs, pending)
        assert initial == ((b"R",), (b"R2",))
        money_queries = (
            "SELECT * FROM account",
            "SELECT * FROM ledger ORDER BY promoter,kind,ref,leg",
            "SELECT * FROM pending_commission ORDER BY payment_id",
            "SELECT * FROM commission_refund_ledger ORDER BY refund_id",
        )
        original = tuple(sql(obs, q) for q in money_queries)
        assert original[0] == (("seller", 0, 199),)

        for invalid in (b"unknown", b"already-applied"):
            try:
                with tx(first):
                    close_locked(first, invalid, b"reviewer-a", b"case-1")
            except ValueError as error:
                assert str(error) == "not an already-settled refund review"
            else:
                raise AssertionError("invalid refund closed")
        try:
            with tx(first):
                assert close_locked(first, b"R", b"reviewer-a", b"case-abort")[0] == "CLOSED"
                assert sql(obs, pending) == initial
                raise RuntimeError("before commit")
        except RuntimeError as error:
            assert str(error) == "before commit"
        assert sql(obs, pending) == initial
        assert sql(obs, "SELECT * FROM commission_refund_resolution") == ()

        ids = Queue()

        def contender():
            with closing(pymysql.connect(**cfg)) as db:
                ids.put(sql(db, "SELECT CONNECTION_ID()")[0][0])
                with tx(db):
                    return close_locked(db, b"R", b"reviewer-b", b"case-other")

        with ThreadPoolExecutor(max_workers=1) as pool:
            with tx(first):
                owner = sql(first, "SELECT CONNECTION_ID()")[0][0]
                assert close_locked(first, b"R", b"reviewer-a", b"case-1")[0] == "CLOSED"
                rival = pool.submit(contender)
                wait_on_primary(obs, ids.get(timeout=3), owner, "commission_refund_ledger", rival)
                assert sql(obs, pending) == initial
            assert rival.result(timeout=5) == ("CONFLICT", b"reviewer-a", b"case-1", "NO_RECOVERY")

        assert sql(obs, pending) == ((b"R2",),)
        assert apply_refund(cfg, b"P", b"R", 100) == ("SETTLED_RECONCILE",)
        assert sql(obs, pending) == ((b"R2",),)
        before = sql(obs, "SELECT * FROM commission_refund_resolution")
        with tx(first):
            assert close_locked(first, b"R", b"reviewer-a", b"case-1")[0] == "REPLAY"
            assert close_locked(first, b"R", b"reviewer-a", b"case-new")[0] == "CONFLICT"
        assert sql(obs, "SELECT * FROM commission_refund_resolution") == before
        assert tuple(sql(obs, q) for q in money_queries) == original
        print("rollback keeps both reviews open; competing review observed waiting on refund primary key")
        print("R closed once / replay stable / changed evidence refused; R2 still pending")
        print("withdrawable=199 cents; payment and refund ledgers unchanged; MySQL", sql(obs, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
