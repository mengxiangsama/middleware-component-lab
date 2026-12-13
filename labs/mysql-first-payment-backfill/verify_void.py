"""Reverse a confirmed invalid first-payment fact without rewriting payment history."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from verify_impact import accept_payment, day, impacts, pay
from verify import execute as sql, interrupt, main, tx


HERE = Path(__file__).resolve().parent
EXTRA = (
    """CREATE TABLE payment_void (
       correction_id VARBINARY(64) PRIMARY KEY,
       payment_id VARBINARY(64) NOT NULL UNIQUE,
       FOREIGN KEY (payment_id) REFERENCES accepted_payment (payment_id)
    ) ENGINE=InnoDB""",
    """CREATE TABLE void_day_impact (
       correction_id VARBINARY(64) NOT NULL,
       scope_key ENUM('site','mall','draw') NOT NULL,
       day_local DATE NOT NULL,
       PRIMARY KEY (correction_id, scope_key, day_local),
       FOREIGN KEY (correction_id) REFERENCES payment_void (correction_id)
    ) ENGINE=InnoDB""",
    "ALTER TABLE accepted_payment ADD KEY member_paid (member_id, paid_at_utc, product)",
)
RECOMPUTE = """
  SELECT DATE(CONVERT_TZ(MIN(p.paid_at_utc),'+00:00','+08:00'))
  FROM accepted_payment p LEFT JOIN payment_void v ON v.payment_id=p.payment_id
  WHERE p.member_id=%s AND (%s='site' OR p.product=%s) AND v.payment_id IS NULL
"""


class CorrectionConflict(ValueError):
    pass


class TestRollback(Exception):
    pass


def apply_void(conn, correction, payment_id, member, *, staged=None, before_lock=None):
    # Caller must authorize a correction of an invalid fact. A refund is not
    # automatically invalid under the business definition of first payment.
    if type(member) is not int or member < 1 or not all(
        isinstance(x, bytes) and 1 <= len(x) <= 64 for x in (correction,payment_id)
    ):
        raise ValueError("expected stable correction/payment references and member")
    with tx(conn):
        if before_lock is not None:
            before_lock(sql(conn, "SELECT CONNECTION_ID()")[0][0])
        if sql(conn, "SELECT member_id FROM member_gate WHERE member_id=%s FOR UPDATE", (member,)) != ((member,),):
            raise CorrectionConflict("unknown member")
        target = sql(conn, """SELECT member_id,product FROM accepted_payment
                              WHERE payment_id=%s FOR UPDATE""", (payment_id,))
        if not target or target[0][0] != member:
            raise CorrectionConflict("payment owner mismatch")
        product = target[0][1]
        try:
            sql(conn, "INSERT INTO payment_void VALUES (%s,%s)", (correction,payment_id))
        except pymysql.err.IntegrityError as err:
            if err.args[0] != 1062:
                raise
            if sql(conn, """SELECT payment_id FROM payment_void WHERE correction_id=%s FOR UPDATE""",
                   (correction,)) == ((payment_id,),):
                return "REPLAY"
            raise CorrectionConflict("correction ID reused, or payment already void under another correction") from err
        # First consistent read is after the member lock. All same-member
        # writers share the gate, so they cannot move this minimum concurrently.
        for scope in ("site", product):
            identity = (member,scope)
            before = sql(conn, """SELECT day_local FROM member_first_day
                                  WHERE member_id=%s AND scope_key=%s FOR UPDATE""", identity)
            old = before[0][0] if before else None
            new = sql(conn, RECOMPUTE, (member,scope,scope))[0][0]
            if old == new:
                continue
            if new is None:
                sql(conn, "DELETE FROM member_first_day WHERE member_id=%s AND scope_key=%s", identity)
            else:
                sql(conn, """INSERT INTO member_first_day VALUES (%s,%s,%s)
                             ON DUPLICATE KEY UPDATE day_local=%s""", (*identity,new,new))
            for affected in (value for value in (old,new) if value is not None):
                sql(conn, "INSERT INTO void_day_impact VALUES (%s,%s,%s)", (correction,scope,affected))
        if staged is not None:
            staged()
    return "VOIDED"


def effects(conn, correction):
    return {(scope, when): count for scope, when, count in sql(conn, """
        SELECT i.scope_key, i.day_local, COUNT(f.member_id)
        FROM void_day_impact i LEFT JOIN member_first_day f
          ON i.scope_key=f.scope_key AND i.day_local=f.day_local
        WHERE i.correction_id=%s
        GROUP BY i.scope_key,i.day_local""", (correction,))}


def days(conn, member):
    return dict(sql(conn, "SELECT scope_key,day_local FROM member_first_day WHERE member_id=%s", (member,)))


def race(cfg, writer, observer, member, *, correction_wins):
    tag = f"race-{member}-"
    first = pay(tag+"original", member, "mall", "2026-12-01 01:00:00")
    later = pay(tag+"draw", member, "draw", "2026-12-03 16:00:00")
    backfill = pay(tag+"backfill", member, "mall", "2026-12-01 16:00:00")
    correction = (tag+"void").encode()
    d1,d2,d4 = map(day, ("2026-12-01","2026-12-02","2026-12-04"))
    assert accept_payment(writer,first) == accept_payment(writer,later) == "INSERTED"
    arrived = Queue()
    holder = sql(writer,"SELECT CONNECTION_ID()")[0][0]

    def contender():
        with closing(pymysql.connect(**cfg)) as c:
            if correction_wins:
                return accept_payment(c,backfill,before_lock=arrived.put)
            return apply_void(c,correction,first.key,member,before_lock=arrived.put)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = []
        def interleave():
            pending.append(pool.submit(contender))
            waiter = arrived.get(timeout=3)
            deadline = time.monotonic()+4
            while not sql(observer, """
                SELECT 1 FROM performance_schema.data_lock_waits w
                JOIN performance_schema.data_locks l
                  ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID AND l.ENGINE=w.ENGINE
                JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                WHERE l.OBJECT_SCHEMA=DATABASE() AND l.OBJECT_NAME='member_gate'
                  AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
            """, (waiter,holder)):
                if pending[0].done() or time.monotonic() >= deadline:
                    raise AssertionError("expected actual append/void wait on this member gate")
                time.sleep(.025)
            assert days(observer,member)=={"site":d1,"mall":d1,"draw":d4}
            assert effects(observer,correction)=={}
            assert impacts(observer,backfill.key)==set()

        if correction_wins:
            assert apply_void(writer,correction,first.key,member,staged=interleave)=="VOIDED"
            assert pending[0].result(timeout=6)=="INSERTED"
            assert set(effects(observer,correction))=={("site",d1),("site",d4),("mall",d1)}
            assert impacts(observer,backfill.key)=={("site",d4),("site",d2),("mall",d2)}
        else:
            assert accept_payment(writer,backfill,staged=interleave)=="INSERTED"
            assert pending[0].result(timeout=6)=="VOIDED"
            assert set(effects(observer,correction))=={("site",d1),("site",d2),("mall",d1),("mall",d2)}
            assert impacts(observer,backfill.key)==set()
    assert days(observer,member)=={"site":d2,"mall":d2,"draw":d4}
    assert all(sql(observer,RECOMPUTE,(member,scope,scope))==((date_,),)
               for scope,date_ in days(observer,member).items())
    assert apply_void(writer,correction,first.key,member)=="REPLAY"
    assert accept_payment(writer,backfill)=="REPLAY"
    order = "void first, then late history" if correction_wins else "late history first, then void"
    print(f"actual member_gate wait ({order}): site/mall finish Dec 02, draw remains Dec 04")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as init:
        assert sql(init,"SELECT VERSION()") == (("8.0.46",),)
        assert sql(init,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(init,"CREATE DATABASE firstpay_void")
    cfg = dict(cfg,database="firstpay_void")
    d1,d2,d3 = map(day, ("2026-12-01","2026-12-02","2026-12-03"))
    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as observer:
        for ddl in filter(str.strip,(HERE/"impact-schema.sql").read_text().split(";")):
            sql(writer,ddl)
        for ddl in EXTRA:
            sql(writer,ddl)
        for item in (
            pay("bad-a",1,"mall","2026-12-01 01:00:00"),
            pay("bad-b",1,"mall","2026-12-01 01:00:00"),
            pay("draw",1,"draw","2026-12-01 16:00:00"),
            pay("later-mall",1,"mall","2026-12-02 16:00:00"),
            pay("isolated",2,"draw","2026-12-01 01:00:00")
        ):
            assert accept_payment(writer,item)=="INSERTED"

        # Tie in the same day: no change merely because one row was voided.
        assert apply_void(writer,b"fix-a",b"bad-a",1)=="VOIDED"
        assert effects(observer,b"fix-a")=={}
        assert days(observer,1)=={"site":d1,"mall":d1,"draw":d2}

        def interrupted():
            assert days(observer,1)=={"site":d1,"mall":d1,"draw":d2}
            assert sql(observer,"SELECT COUNT(*) FROM payment_void")==((1,),)
            assert effects(observer,b"fix-b")=={}
            raise TestRollback()

        try:
            apply_void(writer,b"fix-b",b"bad-b",1,staged=interrupted)
        except TestRollback:
            pass
        else:
            raise AssertionError("failed correction returned success")
        assert days(observer,1)=={"site":d1,"mall":d1,"draw":d2}
        assert apply_void(writer,b"fix-b",b"bad-b",1)=="VOIDED"
        assert apply_void(writer,b"fix-b",b"bad-b",1)=="REPLAY"
        assert days(observer,1)=={"site":d2,"mall":d3,"draw":d2}
        assert effects(observer,b"fix-b")=={("site",d1):1,("site",d2):1,("mall",d1):0,("mall",d3):1}

        for args in ((b"wrong-member",b"bad-b",2),(b"fix-b",b"draw",1),(b"second-void",b"bad-b",1)):
            try:
                apply_void(writer,*args)
            except CorrectionConflict:
                pass
            else:
                raise AssertionError("conflicting or wrong-member correction accepted")

        assert apply_void(writer,b"last-mall",b"later-mall",1)=="VOIDED"
        assert effects(observer,b"last-mall")=={("mall",d3):0}
        assert days(observer,1)=={"site":d2,"draw":d2}
        assert apply_void(writer,b"last-draw",b"draw",1)=="VOIDED"
        assert effects(observer,b"last-draw")=={("site",d2):0,("draw",d2):0}
        assert days(observer,1)=={} and days(observer,2)=={"site":d1,"draw":d1}
        assert sql(observer,"SELECT COUNT(*) FROM accepted_payment")==((5,),)
        assert sql(observer,"SELECT COUNT(*) FROM payment_void")==((4,),)
        assert accept_payment(writer,pay("bad-b",1,"mall","2026-12-01 01:00:00"))=="REPLAY"
        assert days(observer,1)=={}
        race(cfg, writer, observer, 31, correction_wins=True)
        race(cfg, writer, observer, 32, correction_wins=False)
    print("MySQL 8.0.46 InnoDB TLS: same-day tie no move; site day 1 -> 2, mall day 1 -> 3")
    print("old mall day becomes 0; last valid fact removal yields no first-pay date; original facts retained")
    print("PASS rollback, affected dates with zeros, duplicate correction, wrong member, original payment replay")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
