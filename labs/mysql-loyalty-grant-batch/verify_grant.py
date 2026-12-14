from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
from threading import Event
import time

import pymysql
from verify import interrupt, main


KEY = "campaign_id=%s AND rule_id=%s AND member_id=%s AND source_ref=%s"
COLUMNS = "campaign_id,rule_id,member_id,source_ref,points"
PREVIEW = """
SELECT e.rule_id,e.member_id,e.points,
       CASE WHEN l.ledger_id IS NOT NULL AND l.points<>e.points THEN 'CONFLICT'
            WHEN l.ledger_id IS NOT NULL THEN 'POSTED'
            WHEN w.member_id IS NULL THEN 'NO_WALLET'
            ELSE 'READY' END
FROM eligible_grant e
LEFT JOIN points_ledger l USING (campaign_id,rule_id,member_id,source_ref)
LEFT JOIN wallet w ON w.member_id=e.member_id
WHERE e.campaign_id=%s AND e.source_ref=%s ORDER BY e.rule_id,e.member_id
"""


class InjectedFailure(Exception):
    pass


def one(sql, statement, args=()):
    sql.execute(statement, args)
    row = sql.fetchone()
    return row[0] if row is not None else None


def apply(cfg, identity, requested_points, *, after_insert=None):
    """One transaction per identity; callers must re-use the same identity on retries."""
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as sql:
        sql.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            approved = one(sql, "SELECT points FROM eligible_grant WHERE " + KEY + " FOR UPDATE", identity)
            if approved is None:
                db.rollback()
                return "INELIGIBLE"
            if approved != requested_points:
                db.rollback()
                return "CONFLICT"
            existing = one(sql, "SELECT points FROM points_ledger WHERE " + KEY, identity)
            if existing is not None:
                db.rollback()
                return "POSTED" if existing == approved else "CONFLICT"

            if sql.execute(f"INSERT INTO points_ledger ({COLUMNS}) VALUES (%s,%s,%s,%s,%s)",
                           (*identity, approved)) != 1:
                raise RuntimeError("expected one ledger row")
            if after_insert is not None:
                after_insert()
            # The locked eligibility row supplied both this amount and the ledger amount.
            if sql.execute("UPDATE wallet SET points=points+%s WHERE member_id=%s",
                           (approved, identity[2])) != 1:
                db.rollback()
                return "NO_WALLET"
            db.commit()
            return "APPLIED"
        except BaseException:
            db.rollback()
            raise


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as sql:
        assert one(sql, "SELECT VERSION()") == "8.0.46"
        sql.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert sql.fetchone()[1]
        sql.execute("CREATE DATABASE grant_lab")
        sql.execute("USE grant_lab")
        for ddl in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if ddl.strip():
                sql.execute(ddl)
        sql.execute("INSERT INTO wallet VALUES (1,1000),(2,1000),(8,1000)")
        sql.execute("INSERT INTO eligible_grant VALUES (9,14,1,42,500),(9,15,1,42,200),"
                    "(9,14,3,42,500),(9,14,2,42,300)")
        cfg = dict(cfg, database="grant_lab")

        # Negative control: both statements are syntactically valid and commit together.
        admin.begin()
        assert sql.execute("INSERT INTO legacy_ledger SELECT member_id+14,member_id,points "
                           "FROM eligible_grant WHERE campaign_id=9 AND rule_id=14 "
                           "AND member_id=8 AND source_ref=42") == 0
        assert sql.execute("UPDATE wallet SET points=points+500 WHERE member_id=8") == 1
        admin.commit()
        assert one(sql, "SELECT points FROM wallet WHERE member_id=8") == 1500
        assert one(sql, "SELECT COUNT(*) FROM legacy_ledger") == 0
        print("legacy same transaction: eligible insert=0, wallet 1000->1500, no ledger")

        sql.execute("INSERT INTO legacy_ledger VALUES (100+14,100,10)")
        try:
            sql.execute("INSERT INTO legacy_ledger VALUES (99+15,99,20)")
        except pymysql.err.IntegrityError as exc:
            assert exc.args[0] == 1062
        else:
            raise AssertionError("legacy offset IDs did not collide")
        print("legacy offset collision: 100+14 = 99+15 = 114 (1062)")

        # Reset only the synthetic negative-control wallet for checking the corrected path.
        sql.execute("UPDATE wallet SET points=1000 WHERE member_id=8")
        assert apply(cfg, (9, 14, 8, 42), 500) == "INELIGIBLE"
        assert one(sql, "SELECT points FROM wallet WHERE member_id=8") == 1000
        assert apply(cfg, (9, 14, 3, 42), 500) == "NO_WALLET"
        assert one(sql, "SELECT COUNT(*) FROM points_ledger") == 0
        sql.execute(PREVIEW, (9, 42))
        assert sql.fetchall() == ((14, 1, 500, "READY"), (14, 2, 300, "READY"),
                                  (14, 3, 500, "NO_WALLET"), (15, 1, 200, "READY"))

        eligible, release = Event(), Event()

        def hold():
            eligible.set()
            if not release.wait(6):
                raise TimeoutError("test did not release held grant")

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(apply, cfg, (9, 14, 1, 42), 500, after_insert=hold)
            try:
                assert eligible.wait(5)
                second = pool.submit(apply, cfg, (9, 14, 1, 42), 500)
                deadline = time.monotonic() + 4
                while not one(sql, "SELECT COUNT(*) FROM performance_schema.data_lock_waits"):
                    assert time.monotonic() < deadline, "same-grant retry did not wait on real row lock"
                    time.sleep(.03)
                assert one(sql, "SELECT COUNT(*) FROM points_ledger") == 0
                assert one(sql, "SELECT points FROM wallet WHERE member_id=1") == 1000
            finally:
                release.set()
            assert first.result(timeout=5) == "APPLIED"
            assert second.result(timeout=5) == "POSTED"
        assert apply(cfg, (9, 14, 1, 42), 501) == "CONFLICT"
        assert apply(cfg, (9, 15, 1, 42), 200) == "APPLIED"
        assert one(sql, "SELECT points FROM wallet WHERE member_id=1") == 1700
        assert one(sql, "SELECT SUM(points) FROM points_ledger WHERE member_id=1") == 700
        assert one(sql, "SELECT COUNT(*) FROM points_ledger WHERE member_id=1") == 2
        print("same grant waited and replayed once; distinct rule adds 200; 2 ledger rows, 1000->1700")

        def fail():
            raise InjectedFailure()

        try:
            apply(cfg, (9, 14, 2, 42), 300, after_insert=fail)
        except InjectedFailure:
            pass
        else:
            raise AssertionError("expected injection between ledger and wallet")
        assert one(sql, "SELECT points FROM wallet WHERE member_id=2") == 1000
        assert one(sql, "SELECT COUNT(*) FROM points_ledger WHERE member_id=2") == 0
        assert apply(cfg, (9, 14, 2, 42), 300) == "APPLIED"
        assert one(sql, "SELECT points FROM wallet WHERE member_id=2") == 1300
        sql.execute(PREVIEW, (9, 42))
        assert sql.fetchall() == ((14, 1, 500, "POSTED"), (14, 2, 300, "POSTED"),
                                  (14, 3, 500, "NO_WALLET"), (15, 1, 200, "POSTED"))
        print("ineligible/missing wallet/change rejected; injected failure rolls back; original retry 1000->1300")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
