from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime as DT
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from attribution import decide, decide_in_transaction, transaction
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


def read(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def exercise(cfg, _data):
    cut = DT.fromisoformat("2026-12-01 16:00:00.000")
    before = DT.fromisoformat("2026-12-01 15:59:59.999")
    early, exact = (10, before, 19999), (10, cut, 19999)
    gateway = "fixture-gateway"
    a = (gateway, "shop-one", "payment-A")
    b = (gateway, "shop-one", "payment-B")
    other = (gateway, "shop-two", "payment-A")
    extra = {
        "unpaid-time": (10, None, 19999),
        "overlap": (20, cut, 19999),
        "incomplete": (30, cut, 19999),
        "no-referral": (40, cut, 19999),
    }
    earning_a = ("EARNED", None, 101, 1, 100, 199)
    earning_b = ("EARNED", None, 102, 2, 200, 399)

    with closing(pymysql.connect(**cfg)) as obs:
        assert read(obs, "SELECT VERSION()") == (("8.0.46",),)
        assert read(obs, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(obs, "CREATE DATABASE referral_fixture")
        read(obs, "USE referral_fixture")
        for stmt in (LAB / "schema.sql").read_text().split(";"):
            if stmt.strip():
                read(obs, stmt)
        read(obs, """INSERT INTO referral_version VALUES
             (1,10,101,100,'2026-12-01',%s),(2,10,102,200,%s,'2026-12-05'),
             (3,20,103,100,'2026-12-01','2026-12-05'),
             (4,20,104,200,'2026-12-01','2026-12-05')""", (cut,cut))
        read(obs, """INSERT INTO referral_coverage VALUES
              (10,'2026-12-01','2026-12-05'),(20,'2026-12-01','2026-12-05'),
              (30,'2026-12-01',%s),(40,'2026-12-01','2026-12-05')""", (cut,))
        for key, fact in [(a, early), (b, exact), (other, exact)] + [
            ((gateway,"shop-one",name), fact) for name,fact in extra.items()
        ]:
            read(obs, "INSERT INTO payment_fact VALUES (%s,%s,%s,%s,%s,%s)", (*key,*fact))

        # At callback processing the active inviter is B, even for A's earlier payment.
        handled_at = "2026-12-02 08:00:00"
        assert read(obs, """SELECT inviter FROM referral_version
                            WHERE invitee=10 AND valid_from<=%s AND %s<valid_until""",
                    (handled_at,handled_at)) == ((102,),)

        worker_cfg = dict(cfg, database="referral_fixture")
        contender_id = Queue()

        def competitor():
            with closing(pymysql.connect(**worker_cfg)) as conn:
                read(conn, "SET SESSION innodb_lock_wait_timeout=8")
                contender_id.put(read(conn,"SELECT CONNECTION_ID()")[0][0])
                return decide(conn,a,early)

        with ThreadPoolExecutor(max_workers=1) as threads:
            with closing(pymysql.connect(**worker_cfg)) as first:
                with transaction(first):
                    assert decide_in_transaction(first,a,early) == earning_a
                    blocker_id = read(first,"SELECT CONNECTION_ID()")[0][0]
                    other_job = threads.submit(competitor)
                    waiter_id = contender_id.get(timeout=4)
                    deadline = time.monotonic() + 5
                    while not read(obs, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                          AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                        WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND l.OBJECT_NAME='payment_fact'
                    """, (waiter_id,blocker_id)):
                        if other_job.done() or time.monotonic() >= deadline:
                            raise AssertionError("no observed payment row wait")
                        time.sleep(0.025)
                    assert read(obs,"SELECT COUNT(*) FROM attribution") == ((0,),)
                assert other_job.result(timeout=5) == earning_a
                assert decide(first,b,exact) == earning_b
                assert decide(first,a,early) == earning_a
                assert decide(first,other,exact) == earning_b  # Provider ref limits are per merchant.
                try:
                    decide(first,a,exact)
                except ValueError as exc:
                    assert "conflicting" in str(exc)
                else:
                    raise AssertionError("same identity with changed paid time accepted")

                for name, fact in extra.items():
                    k = (gateway,"shop-one",name)
                    result = decide(first,k,fact)
                    expected = {"unpaid-time":("REVIEW","MISSING_PAID_AT"),
                                "overlap":("REVIEW","OVERLAPPING_HISTORY"),
                                "incomplete":("REVIEW","HISTORY_UNVERIFIED"),
                                "no-referral":("NO_REFERRAL",None)}[name]
                    assert result == (*expected,None,None,None,None), result
                    assert decide(first,k,fact) == result

        assert read(obs, """SELECT trade_ref,inviter,version_id,rate_bps,earned_cent
                            FROM attribution WHERE merchant='shop-one' AND result='EARNED'
                            ORDER BY trade_ref""") == (("payment-A",101,1,100,199),("payment-B",102,2,200,399))
        assert read(obs,"SELECT COUNT(*) FROM attribution") == ((7,),)
        print("callback sees B; before cut assigns A 199 cents, exact cut assigns B 399 cents")
        print("real payment-row lock wait; replay one decision; changed timestamp rejected; merchant ref scoped")
        print("missing time/overlap/incomplete -> REVIEW; complete history without referral -> NO_REFERRAL")


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
