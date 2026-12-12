"""Concurrent append-only first-payment corrections on real InnoDB."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from verify import execute as sql, interrupt, main, tx


HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Payment:
    key: bytes
    member: int
    product: str
    paid_utc: datetime
    amount_cent: int


class PaymentConflict(ValueError):
    pass


class AbortTestWrite(Exception):
    pass


def accept_payment(conn, payment, *, before_lock=None, staged=None, fail=False):
    """Accept an already qualified, canonical immutable payment and save impacted dates."""
    p = payment
    if not (isinstance(p.key, bytes) and 0 < len(p.key) <= 64 and p.member > 0
            and p.product in {"mall", "draw"} and p.amount_cent > 0
            and isinstance(p.paid_utc, datetime) and p.paid_utc.tzinfo is None):
        raise ValueError("expected a stable ID, shared member, qualified amount and UTC datetime")
    with tx(conn):
        if before_lock:
            before_lock(sql(conn, "SELECT CONNECTION_ID()")[0][0])
        # Member-root gate serializes this member's site and category decisions simultaneously.
        sql(conn, """INSERT INTO member_gate VALUES (%s)
                     ON DUPLICATE KEY UPDATE member_id=member_gate.member_id""", (p.member,))
        sql(conn, "SELECT member_id FROM member_gate WHERE member_id=%s FOR UPDATE", (p.member,))
        payload = (p.member, p.product, p.paid_utc, p.amount_cent)
        try:
            sql(conn, "INSERT INTO accepted_payment VALUES (%s,%s,%s,%s,%s)", (p.key,) + payload)
        except pymysql.err.IntegrityError as error:
            if error.args[0] != 1062:
                raise
            if sql(conn, """SELECT member_id,product,paid_at_utc,amount_cent FROM accepted_payment
                            WHERE payment_id=%s FOR UPDATE""", (p.key,)) != (payload,):
                raise PaymentConflict("canonical payment ID reused with another payload") from error
            return "REPLAY"
        day, = sql(conn, "SELECT DATE(CONVERT_TZ(%s,'+00:00','+08:00'))", (p.paid_utc,))[0]
        for scope in ("site", p.product):
            old = sql(conn, """SELECT day_local FROM member_first_day
                              WHERE member_id=%s AND scope_key=%s FOR UPDATE""", (p.member, scope))
            if old and old[0][0] <= day:
                continue
            sql(conn, """INSERT INTO member_first_day VALUES (%s,%s,%s)
                         ON DUPLICATE KEY UPDATE day_local=%s""", (p.member, scope, day, day))
            sql(conn, "INSERT INTO first_day_impact VALUES (%s,%s,%s)", (p.key, scope, day))
            if old:
                sql(conn, "INSERT INTO first_day_impact VALUES (%s,%s,%s)",
                    (p.key, scope, old[0][0]))
            if fail:
                raise AbortTestWrite("staged one scope; must not leave a partial correction")
        if staged:
            staged()
    return "INSERTED"


def pay(key, member, kind, when, cents=100):
    return Payment(key.encode(), member, kind, datetime.fromisoformat(when), cents)


def impacts(conn, key):
    return set(sql(conn, "SELECT scope_key,day_local FROM first_day_impact WHERE payment_id=%s", (key,)))


def day(value):
    return date.fromisoformat(value)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE firstpay_impact")
    cfg = dict(cfg, database="firstpay_impact")
    with closing(pymysql.connect(**cfg)) as a, closing(pymysql.connect(**cfg)) as observer:
        for statement in filter(str.strip, (HERE / "impact-schema.sql").read_text().split(";")):
            sql(a, statement)
        assert accept_payment(a, pay("original", 10, "mall", "2026-12-02 16:00:00")) == "INSERTED"
        assert accept_payment(a, pay("draw", 10, "draw", "2026-12-04 10:00:00")) == "INSERTED"
        assert accept_payment(a, pay("other-user", 20, "draw", "2026-12-02 16:00:00")) == "INSERTED"
        d1, d2, d3 = map(day, ("2026-12-01", "2026-12-02", "2026-12-03"))
        early = pay("early", 10, "mall", "2026-12-01 15:59:59.999999")
        later = pay("later", 10, "mall", "2026-12-01 16:00:00")
        started = Queue()
        aid = sql(a, "SELECT CONNECTION_ID()")[0][0]

        def run_later():
            with closing(pymysql.connect(**cfg)) as contender:
                return accept_payment(contender, later, before_lock=started.put)

        with ThreadPoolExecutor(max_workers=1) as pool:
            futures = []

            def while_staged():
                futures.append(pool.submit(run_later))
                bid = started.get(timeout=3)
                until = time.monotonic() + 4
                while not sql(observer, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE l.OBJECT_SCHEMA='firstpay_impact' AND l.OBJECT_NAME='member_gate'
                      AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                """, (bid, aid)):
                    if futures[0].done() or time.monotonic() >= until:
                        raise AssertionError("expected actual member gate wait")
                    time.sleep(.025)
                assert sql(observer, """SELECT day_local FROM member_first_day
                                        WHERE member_id=10 AND scope_key='site'""") == ((d3,),)
                assert impacts(observer, early.key) == set()

            assert accept_payment(a, early, staged=while_staged) == "INSERTED"
            assert futures[0].result(timeout=5) == "INSERTED"
        assert impacts(observer, early.key) == {("site", d1), ("site", d3), ("mall", d1), ("mall", d3)}
        assert impacts(observer, later.key) == set()
        print("real member row wait: Dec 03 -> Dec 01, Dec 02 worker cannot move it back")
        print("site and mall old/new dates staged atomically; draw unchanged; no impact before commit")

        # Full retries/reused IDs cannot fan out more work; conflicting data is not a new correction.
        assert accept_payment(a, early) == "REPLAY"
        try:
            accept_payment(a, pay("early", 99, "draw", "2026-12-01 15:59:59.999999"))
        except PaymentConflict:
            assert sql(observer, "SELECT member_id FROM member_gate WHERE member_id=99") == ()
        else:
            raise AssertionError("conflicting canonical ID accepted")
        assert len(impacts(observer, early.key)) == 4

        draw = pay("draw-backdated", 10, "draw", "2026-12-01 16:00:00")
        try:
            accept_payment(a, draw, fail=True)
        except AbortTestWrite:
            pass
        else:
            raise AssertionError("failure injection not exercised")
        assert sql(observer, "SELECT payment_id FROM accepted_payment WHERE payment_id=%s", (draw.key,)) == ()
        assert impacts(observer, draw.key) == set()
        assert sql(observer, """SELECT day_local FROM member_first_day
                                WHERE member_id=10 AND scope_key='draw'""") == ((day("2026-12-04"),),)
        assert accept_payment(a, draw) == "INSERTED"
        assert impacts(observer, draw.key) == {("draw", d2), ("draw", day("2026-12-04"))}
        assert accept_payment(a, draw) == "REPLAY"
        print("abort leaves old draw day, no payment/impact; same-key retry moves draw only")

        # Recount each affected day, including zero; do not sum the number of impact rows.
        assert sql(observer, (HERE / "impact-recount.sql").read_text(), (early.key,)) == (
            ("mall", d1, 1), ("mall", d3, 0), ("site", d1, 1), ("site", d3, 1)
        )
        for grouping, key in (("member_id", "'site'"), ("member_id,product", "product")):
            expected = set(sql(observer, f"""
                SELECT member_id,{key},MIN(DATE(CONVERT_TZ(paid_at_utc,'+00:00','+08:00')))
                FROM accepted_payment GROUP BY {grouping}
            """))
            subset = "scope_key='site'" if key == "'site'" else "scope_key<>'site'"
            assert set(sql(observer, f"SELECT member_id,scope_key,day_local FROM member_first_day WHERE {subset}")) == expected
        print("full-history oracle agrees; prior mall Dec 03 now 0, site Dec 03 still 1")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
