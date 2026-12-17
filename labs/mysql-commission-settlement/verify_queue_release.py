from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import signal
import sys

import pymysql

from queue_release import release_batch, release_one
from refund_adjustment import rounded
from refund_release import DAY, refund_locked, release_locked
from verify import DDL, execute as sql, interrupt, main, post, tx

HERE = Path(__file__).resolve().parent


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        sql(admin, "CREATE DATABASE due_release_lab")
    cfg = dict(cfg, database="due_release_lab")
    with (closing(pymysql.connect(**cfg)) as holder, closing(pymysql.connect(**cfg)) as worker,
          closing(pymysql.connect(**cfg)) as observe):
        for db in (holder, worker):
            sql(db, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
            sql(db, "SET SESSION innodb_lock_wait_timeout=2")
        for stmt in DDL:
            sql(holder, stmt)
        for file in ("refund-adjustment.sql", "refund-release.sql", "queue-release.sql"):
            for stmt in filter(str.strip, (HERE / file).read_text().split(";")):
                sql(holder, stmt)
        cutoff = datetime(2026, 12, 18, 0)
        before = cutoff - timedelta(microseconds=1)
        after = cutoff + timedelta(microseconds=1)
        sql(holder, "INSERT INTO account VALUES ('alice',0,0),('bob',0,0)")
        for ref, name, paid, ready in ((b"A", "alice", 19999, before), (b"B", "bob", 1000, cutoff),
                                      (b"C", "alice", 99, cutoff), (b"D", "bob", 100, after),
                                      (b"E", "bob", 100, None)):
            with tx(holder):
                sql(holder, """INSERT INTO pending_commission(payment_id,promoter,paid_minor,rate_bps,
                    refunded_minor,net_minor,lifecycle,release_ready_at) VALUES(%s,%s,%s,100,0,%s,'PENDING',%s)""",
                    (ref, name.encode(), paid, rounded(paid, 100), ready))
                assert post(holder, name, "EARN", ref, paid, 100, DAY) == "posted"

        def balance(who):
            return sql(observe, "SELECT pending,withdrawable FROM account WHERE promoter=%s", (who,))[0]

        def receipts():
            return sql(observe, """SELECT payment_id,released_minor FROM commission_payment_release
                                    ORDER BY payment_id""")

        # Simulate an independent payment transaction that retains A's PK lock.
        # Do not touch its account until after B and C have made progress.
        with tx(holder):
            assert sql(holder, "SELECT payment_id FROM pending_commission WHERE payment_id='A' FOR UPDATE") == ((b"A",),)
            assert list(release_batch(worker, cutoff, 1)) == [(b"B", ("RELEASED", 10))]
            assert receipts() == ((b"B", 10),)
            assert list(release_batch(worker, cutoff, 5)) == [(b"C", ("RELEASED", 0))]
            assert release_one(worker, cutoff) is None  # no *unlocked* eligible row
            assert sql(observe, """SELECT payment_id FROM pending_commission
                         WHERE lifecycle='PENDING' AND release_ready_at<=%s""", (cutoff,)) == ((b"A",),)
            assert refund_locked(holder, b"A", b"refund-A", 100) == ("APPLIED", 199, 198)

        def abort():
            assert receipts() == ((b"B", 10), (b"C", 0))
            assert balance("alice") == (198, 0)
            raise RuntimeError("abort before release commit")

        try:
            release_one(worker, cutoff, staged=abort)
        except RuntimeError as exc:
            assert str(exc) == "abort before release commit"
        else:
            raise AssertionError("release did not roll back")
        assert receipts() == ((b"B", 10), (b"C", 0))
        assert balance("alice") == (198, 0)
        assert list(release_batch(worker, cutoff, 2)) == [(b"A", ("RELEASED", 198))]
        assert balance("alice") == (0, 198)
        assert balance("bob") == (2, 10)
        with tx(worker):
            assert release_locked(worker, b"A") == ("REPLAY", 198)
        assert receipts() == ((b"A", 198), (b"B", 10), (b"C", 0))
        assert list(release_batch(worker, after, 5)) == [(b"D", ("RELEASED", 1))]
        assert sql(observe, "SELECT payment_id FROM pending_commission WHERE lifecycle='PENDING'") == ((b"E",),)
        assert balance("bob") == (1, 11)
        print("While A locked, B released 10 and C closed with 0; empty pick was not completion.")
        print("A refund committed, injected release rolled back, next scan released 198 once.")
        print("Cutoff+1us included D only, NULL eligibility E remained pending; MySQL", sql(observe, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
