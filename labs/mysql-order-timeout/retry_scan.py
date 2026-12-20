"""Durable retry policy for business-inconsistent order expirations."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from run_lab import HERE, ReservationInconsistent, attempt_close, check, read, state
from verify import interrupt, main


def candidates(conn, cutoff, now, limit):
    return [row[0] for row in read(conn, """SELECT o.id FROM shop_order o
        LEFT JOIN close_retry r ON r.order_id=o.id
        WHERE o.status='PENDING' AND o.expires_at<=%s
          AND (r.order_id IS NULL OR (r.review_required=FALSE AND r.next_retry_at<=%s))
        ORDER BY o.expires_at,o.id LIMIT %s""", (cutoff, now, limit))]


def attempt(conn, oid, cutoff, now, closer=attempt_close, *, skip_locked=False):
    conn.begin()
    try:
        with conn.cursor() as cur:
            lock = "FOR UPDATE SKIP LOCKED" if skip_locked else "FOR UPDATE"
            cur.execute("SELECT status,expires_at FROM shop_order WHERE id=%s " + lock, (oid,))
            row = cur.fetchone()
            if row is None and skip_locked:
                conn.rollback()
                return "skipped_or_missing"
            if row is None or row[0] != "PENDING" or row[1] > cutoff:
                conn.rollback()
                return "not_due"
            cur.execute("""SELECT failures,next_retry_at,review_required FROM close_retry
                           WHERE order_id=%s FOR UPDATE""", (oid,))
            retry = cur.fetchone()
            if retry and (retry[2] or retry[1] > now):
                conn.rollback()
                return "not_admitted"
            cur.execute("SAVEPOINT before_close")
            try:
                if not closer(conn, oid, cutoff):
                    raise RuntimeError("locked order was not closed")
            except ReservationInconsistent:
                # The closer raised this explicit business error.
                # Do not translate connector or unknown exceptions to "bad business order".
                cur.execute("ROLLBACK TO SAVEPOINT before_close")
                failures = (retry[0] if retry else 0)+1
                values = (failures, now+30*2**min(failures-1,3),
                          failures>=3, "reservation_inconsistent")
                if retry is None:
                    cur.execute("INSERT INTO close_retry VALUES (%s,%s,%s,%s,%s)", (oid,*values))
                else:
                    cur.execute("""UPDATE close_retry SET failures=%s,next_retry_at=%s,
                                    review_required=%s,last_reason=%s WHERE order_id=%s""",
                                (*values,oid))
                conn.commit()
                return "review" if values[2] else "backoff"
            cur.execute("DELETE FROM close_retry WHERE order_id=%s", (oid,))
            conn.commit()
            return "closed"
    except BaseException:
        conn.rollback()
        raise


def repair_fixture(conn, oid, sku, quantity, now):
    # In production this is an explicit authorized repair, not a guessed quantity.
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM shop_order WHERE id=%s FOR UPDATE", (oid,))
            if cur.fetchone() != ("PENDING",):
                raise RuntimeError("only pending orders can be repaired")
            cur.execute("SELECT review_required FROM close_retry WHERE order_id=%s FOR UPDATE", (oid,))
            if cur.fetchone() != (1,):
                raise RuntimeError("order is not awaiting review")
            cur.execute("INSERT INTO reservation(order_id,sku_id,quantity) VALUES(%s,%s,%s)",
                        (oid,sku,quantity))
            cur.execute("""UPDATE close_retry SET failures=0,next_retry_at=%s,
                        review_required=FALSE,last_reason='repaired' WHERE order_id=%s""", (now,oid))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def run(config, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        check(read(admin,"SELECT VERSION()") == ((expected_version,),))
        check(read(admin,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1])
        cur.execute("CREATE DATABASE close_backoff")
    cfg = dict(config,database="close_backoff")
    with (closing(pymysql.connect(**cfg)) as a, closing(pymysql.connect(**cfg)) as b,
          closing(pymysql.connect(**cfg)) as obs, obs.cursor() as cur):
        for file in ("schema.sql","retry-schema.sql"):
            for ddl in (HERE/file).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.execute("INSERT INTO shop_order VALUES (1,'PENDING',999),(2,'PENDING',1000),(3,'PENDING',1000)")
        cur.execute("INSERT INTO sku_stock VALUES (101,7),(102,7),(103,7)")
        cur.execute("INSERT INTO reservation VALUES(2,102,3,FALSE),(3,103,3,FALSE)")
        check(candidates(a,1000,1000,1) == [1])
        check(attempt(a,1,1000,1000) == "backoff")
        check(state(obs,1) == ("PENDING", ()))
        check(read(obs,"SELECT available FROM sku_stock WHERE sku_id=101") == ((7,),))
        # Simulated old candidate/another worker must recheck persisted retry state.
        check(attempt(b,1,1000,1001) == "not_admitted")
        check(candidates(b,1000,1001,1) == [2])
        check(attempt(b,2,1000,1001) == "closed")
        check(candidates(a,1000,1002,1) == [3])

        def interrupted(conn, oid, cutoff):
            return attempt_close(conn,oid,cutoff,fail_after_first=True)

        try:
            attempt(a,3,1000,1002,closer=interrupted)
        except RuntimeError as exc:
            check("injected failure" in str(exc))
        else:
            raise AssertionError("unexpected error must leave the transaction")
        check(state(obs,3) == ("PENDING", ((0,7),)))
        check(read(obs,"SELECT COUNT(*) FROM close_retry WHERE order_id=3") == ((0,),))
        check(attempt(a,3,1000,1002) == "closed")
        check(candidates(b,1000,1029,1) == [])
        check(candidates(b,1000,1030,1) == [1])
        check(attempt(b,1,1000,1030) == "backoff")
        check(candidates(a,1000,1089,1) == [])
        check(candidates(a,1000,1090,1) == [1])
        check(attempt(a,1,1000,1090) == "review")
        check(read(obs,"SELECT failures,review_required,last_reason FROM close_retry WHERE order_id=1") == (
            (3,1,"reservation_inconsistent"),))
        check(candidates(b,1000,5000,1) == [])
        check(attempt(b,1,1000,5000) == "not_admitted")
        check(state(obs,1) == ("PENDING", ()))
        repair_fixture(a,1,101,3,5000)
        check(candidates(b,1000,5000,1) == [1])
        check(attempt(b,1,1000,5000) == "closed")
        check(attempt(a,1,1000,5001) == "not_due")
        check(all(state(obs,oid) == ("CLOSED", ((1,10),)) for oid in (1,2,3)))
        check(read(obs,"SELECT COUNT(*) FROM close_retry") == ((0,),))
        print("page size 1: first bad order backed off; good orders 2/3 closed")
        print("order 1 failure at 1000/1030/1090 -> review; stock unchanged until explicit repair")
        print("unexpected exception fully rolled back; no business backoff; repair requeued and restocked once")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]),exercise=run)
