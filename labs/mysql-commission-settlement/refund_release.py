"""A same-database bridge from payment-level adjustment to account release."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from queue import Queue
import signal
import sys

import pymysql

from refund_adjustment import ReplayRace, reverse_locked, rounded, wait_on_primary
from verify import DDL, execute as sql, interrupt, main, post, tx

LAB = Path(__file__).resolve().parent
DAY = date(2026, 12, 13)


def lock_source(db, payment):
    rows = sql(db, """SELECT promoter,net_minor,lifecycle FROM pending_commission
                     WHERE payment_id=%s FOR UPDATE""", (payment,))
    if not rows:
        raise ValueError("unknown original payment")
    promoter, amount, lifecycle = rows[0]
    return promoter.decode("ascii"), amount, lifecycle


def refund_locked(db, payment, refund_id, cents, *, staged=lambda: None):
    # All writers for this path acquire original payment before account.
    promoter, _, lifecycle = lock_source(db, payment)
    pending, = sql(db, "SELECT pending FROM account WHERE promoter=%s FOR UPDATE", (promoter,))[0]
    result = reverse_locked(db, payment, refund_id, cents,
                            persist_review=True, after_append=staged if lifecycle == "SETTLED" else lambda: None)
    if result[0] == "APPLIED":
        delta = result[1] - result[2]
        if not 0 <= delta <= pending:
            raise ValueError("payment projection and pending account are inconsistent")
        sql(db, "INSERT INTO commission_account_refund VALUES (%s,%s,%s)",
            (refund_id, pending, pending-delta))
        sql(db, "UPDATE account SET pending=%s WHERE promoter=%s", (pending-delta, promoter))
        staged()
    return result


def apply_refund(cfg, payment, refund_id, cents, status="CONFIRMED"):
    if status != "CONFIRMED":
        return ("NOT_CONFIRMED",)
    if type(cents) is not int or not 0 < cents <= 2**63-1:
        raise ValueError("expected positive cents")
    with closing(pymysql.connect(**cfg)) as db:
        for attempt in range(2):
            try:
                with tx(db):
                    return refund_locked(db, payment, refund_id, cents)
            except ReplayRace:
                # The global refund identity may have won on another account.
                # Inspect it again only in a fresh transaction.
                if attempt:
                    raise


def release_locked(db, payment, *, staged=lambda: None):
    promoter, amount, lifecycle = lock_source(db, payment)
    if lifecycle == "SETTLED":
        receipt, = sql(db, "SELECT released_minor FROM commission_payment_release WHERE payment_id=%s",
                       (payment,))
        return "REPLAY", receipt[0]
    if amount and post(db, promoter, "RELEASE", payment, amount, 0, DAY) != "posted":
        raise ValueError("payment is pending but an account posting already exists")
    sql(db, "INSERT INTO commission_payment_release VALUES (%s,%s)", (payment, amount))
    sql(db, "UPDATE pending_commission SET lifecycle='SETTLED' WHERE payment_id=%s", (payment,))
    staged()
    return "RELEASED", amount


def exercise(config, _data):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE commission_bridge_lab")
    cfg = dict(config, database="commission_bridge_lab")
    with closing(pymysql.connect(**cfg)) as first, closing(pymysql.connect(**cfg)) as obs:
        for statement in DDL:
            sql(first, statement)
        for file in ("refund-adjustment.sql", "refund-release.sql"):
            for stmt in filter(str.strip, (LAB/file).read_text().split(";")):
                sql(first, stmt)
        sql(first, "INSERT INTO account VALUES ('refund-first',0,0),('release-first',0,0),('zero',0,0)")
        for name, ref, paid in (("refund-first", b"target", 19999), ("refund-first", b"other", 199),
                                ("release-first", b"settle-first", 19999), ("zero", b"zero-commission", 199)):
            with tx(first):
                sql(first, "INSERT INTO pending_commission VALUES (%s,%s,%s,100,0,%s,'PENDING')",
                    (ref, name.encode(), paid, rounded(paid,100)))
                assert post(first, name, "EARN", ref, paid, 100, DAY) == "posted"

        def balance(who):
            return sql(obs, "SELECT pending,withdrawable FROM account WHERE promoter=%s", (who,))[0]

        def payment(ref):
            return sql(obs, """SELECT refunded_minor,net_minor,lifecycle FROM pending_commission
                              WHERE payment_id=%s""", (ref,))[0]

        def fail_after_writes():
            raise RuntimeError("abort all three writes before commit")

        assert apply_refund(cfg,b"target",b"bad",100,"UNKNOWN") == ("NOT_CONFIRMED",)
        try:
            with tx(first):
                refund_locked(first,b"target",b"R1",100,staged=fail_after_writes)
        except RuntimeError as error:
            assert str(error) == "abort all three writes before commit"
        else:
            raise AssertionError("missing transaction failure")
        assert balance("refund-first") == (200,0) and payment(b"target") == (0,199,"PENDING")
        assert sql(obs,"SELECT refund_id FROM commission_account_refund") == ()
        assert sql(obs,"SELECT refund_id FROM commission_refund_ledger") == ()

        ids = Queue()
        owner = sql(first, "SELECT CONNECTION_ID()")[0][0]

        def contend(operation, *args):
            with closing(pymysql.connect(**cfg)) as db:
                sql(db, "SET SESSION innodb_lock_wait_timeout=8")
                ids.put(sql(db, "SELECT CONNECTION_ID()")[0][0])
                with tx(db):
                    return operation(db, *args)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with tx(first):
                assert refund_locked(first,b"target",b"R1",100) == ("APPLIED",199,198)
                rival = pool.submit(contend, release_locked, b"target")
                wait_on_primary(obs,ids.get(timeout=3),owner,"pending_commission",rival)
                assert balance("refund-first") == (200,0)
            assert rival.result(timeout=6) == ("RELEASED",198)
            assert balance("refund-first") == (1,198)
            assert payment(b"target") == (100,198,"SETTLED")
            assert payment(b"other") == (0,1,"PENDING")
            assert apply_refund(cfg,b"target",b"R1",100) == ("REPLAY",199,198)
            assert apply_refund(cfg,b"target",b"R1",101) == ("CONFLICT",)
            with tx(first):
                assert release_locked(first,b"target") == ("REPLAY",198)

            with tx(first):
                assert release_locked(first,b"settle-first") == ("RELEASED",199)
                rival = pool.submit(contend, refund_locked, b"settle-first", b"late", 100)
                wait_on_primary(obs,ids.get(timeout=3),owner,"pending_commission",rival)
                assert balance("release-first") == (199,0)
            assert rival.result(timeout=6) == ("SETTLED_RECONCILE",)
            assert balance("release-first") == (0,199)
            assert payment(b"settle-first") == (0,199,"SETTLED")

        def review_rows():
            return sql(obs, """SELECT refund_id,payment_id,refund_minor,prior_net_minor,new_net_minor
                               FROM commission_refund_ledger WHERE disposition='SETTLED_REVIEW'""")

        expected = ((b"late", b"settle-first", 100, 199, 199),)
        assert review_rows() == expected
        # Read / replay through new connections: no in-process queue required.
        assert apply_refund(cfg,b"settle-first",b"late",100) == ("SETTLED_RECONCILE",)
        assert apply_refund(cfg,b"settle-first",b"late",101) == ("CONFLICT",)
        assert apply_refund(cfg,b"other",b"late",100) == ("CONFLICT",)
        assert apply_refund(cfg,b"settle-first",b"R1",100) == ("CONFLICT",)
        try:
            with tx(first):
                refund_locked(first,b"settle-first",b"fault-case",80,staged=fail_after_writes)
        except RuntimeError as error:
            assert str(error) == "abort all three writes before commit"
        else:
            raise AssertionError("expected review enqueue rollback")
        assert review_rows() == expected
        assert apply_refund(cfg,b"settle-first",b"fault-case",80) == ("SETTLED_RECONCILE",)
        assert sorted(review_rows()) == [(b"fault-case", b"settle-first", 80, 199, 199), *expected]
        assert balance("release-first") == (0,199)
        assert payment(b"settle-first") == (0,199,"SETTLED")
        assert payment(b"other") == (0,1,"PENDING")
        print("durable review: 2 refund IDs, same replay unchanged, conflicting reuse rejected globally; rollback then retry; no extra money movement")
        assert apply_refund(cfg,b"zero-commission",b"full",199) == ("APPLIED",1,0)
        with tx(first):
            assert release_locked(first,b"zero-commission") == ("RELEASED",0)
        with tx(first):
            assert release_locked(first,b"zero-commission") == ("REPLAY",0)
        assert balance("zero") == (0,0)
        assert sql(obs,"SELECT refund_id,before_minor,after_minor FROM commission_account_refund ORDER BY refund_id") == (
            (b"R1",200,199),(b"full",1,0))
        assert sql(obs, """SELECT ref,leg,before_minor,after_minor FROM ledger WHERE kind='RELEASE'
                           ORDER BY ref,leg""") == (
            (b"settle-first","pending",199,0),(b"settle-first","withdrawable",0,199),
            (b"target","pending",199,1),(b"target","withdrawable",0,198))
        assert sql(obs, "SELECT payment_id,released_minor FROM commission_payment_release ORDER BY payment_id") == (
            (b"settle-first",199),(b"target",198),(b"zero-commission",0))
        print("refund first: actual InnoDB wait, transfer 198 not 199; other payment stays pending 1")
        print("release first: actual wait, transfer 199; late refund returns SETTLED_RECONCILE, account unchanged")
        print("fault rolls back ledgers/balance, replay unchanged, zero amount gets receipt but no synthetic transfer")


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
