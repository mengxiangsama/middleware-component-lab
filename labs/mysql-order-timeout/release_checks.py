"""Independent checks of expiry writes and a read-only audit of historical damage."""
from contextlib import closing

import pymysql
from pymysql.constants import CLIENT

from retry_scan import attempt, repair_fixture
from run_lab import CUTOFF, HERE, ReleaseMismatch, attempt_close, check, commit_attempt, read, state

AUDIT = (HERE / "closed-holds.sql").read_text()


def run(config):
    with closing(pymysql.connect(**config)) as admin:
        read(admin, "CREATE DATABASE close_checks")
    cfg = dict(config, database="close_checks")
    with (closing(pymysql.connect(**cfg)) as writer,
          closing(pymysql.connect(**cfg)) as observer, writer.cursor() as cur):
        for file in ("schema.sql", "retry-schema.sql"):
            for ddl in (HERE / file).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.execute("""INSERT INTO shop_order VALUES
            (1,'PENDING',1800),(2,'PENDING',1800),(3,'CLOSED',1800),(4,'CLOSED',1800)""")
        cur.execute("INSERT INTO sku_stock VALUES (11,7),(12,11),(21,7),(31,7),(32,11)")
        cur.execute("""INSERT INTO reservation VALUES
            (1,11,3,0),(1,12,4,0),(2,21,3,0),(3,31,3,0),(3,32,4,0)""")
        pending = ("PENDING", ((0, 7), (0, 11)))
        check(state(observer, 1) == pending)

        with closing(pymysql.connect(**cfg, client_flag=CLIENT.FOUND_ROWS)) as matched:
            with matched.cursor() as other:
                check(other.execute("UPDATE sku_stock SET available=available WHERE sku_id=12") == 1)
            try:
                commit_attempt(matched, attempt_close, 1, CUTOFF)
            except ValueError as exc:
                check("CLIENT_FOUND_ROWS" in str(exc), exc)
            else:
                raise AssertionError("accepted matched-row counting")
        check(state(observer, 1) == pending)
        print("checks FOUND_ROWS: unchanged update returned 1; close refused")

        # Suppress the second SKU's change in MySQL itself. The first SKU and
        # the order must roll back even when the UPDATE raised no driver error.
        for table, field in (("sku_stock", "available"), ("reservation", "released")):
            cur.execute(f"""CREATE TRIGGER suppress_write BEFORE UPDATE ON {table}
                FOR EACH ROW SET NEW.{field} = IF(OLD.sku_id=12, OLD.{field}, NEW.{field})""")
            try:
                commit_attempt(writer, attempt_close, 1, CUTOFF)
            except ReleaseMismatch as exc:
                check("did not change one row" in str(exc), exc)
            else:
                raise AssertionError(f"{table}: accepted an unchanged row")
            check(state(observer, 1) == pending)
            cur.execute("DROP TRIGGER suppress_write")

        check(commit_attempt(writer, attempt_close, 1, CUTOFF))
        check(not commit_attempt(writer, attempt_close, 1, CUTOFF))
        check(state(observer, 1) == ("CLOSED", ((1, 10), (1, 15))))
        print("rowcount: two suppressed writes rolled back; retry CLOSED 10/15 once")

        cur.execute("INSERT INTO close_retry VALUES (2,1,1800,0,'reservation_inconsistent')")
        ledger = "SELECT * FROM close_retry WHERE order_id=2"
        before = read(observer, ledger)

        def reject_after_write(conn, oid, cutoff):
            check(attempt_close(conn, oid, cutoff))
            return False

        try:
            attempt(writer, 2, CUTOFF, CUTOFF, closer=reject_after_write)
        except RuntimeError as exc:
            check("not closed" in str(exc), exc)
        else:
            raise AssertionError("a rejected closure cleared retry state")
        check(read(observer, ledger) == before)
        check(state(observer, 2) == ("PENDING", ((0, 7),)))
        try:
            repair_fixture(writer, 2, 32, 4, CUTOFF)
        except RuntimeError as exc:
            check("not awaiting review" in str(exc), exc)
        else:
            raise AssertionError("repair accepted without review")
        check(read(observer, ledger) == before)
        check(attempt(writer, 2, CUTOFF, CUTOFF) == "closed")
        check(state(observer, 2) == ("CLOSED", ((1, 10),)))
        check(read(observer, ledger) == ())
        try:
            repair_fixture(writer, 2, 32, 4, CUTOFF)
        except RuntimeError as exc:
            check("only pending" in str(exc), exc)
        else:
            raise AssertionError("repair accepted for a closed order")
        check(state(observer, 2) == ("CLOSED", ((1, 10),)))
        print("checks retry: rejected close preserved ledger; verified close released once")

        # A retry cannot re-enter CLOSED, even if a legacy writer skipped release.
        check(not commit_attempt(writer, attempt_close, 3, CUTOFF))
        check(state(observer, 3) == ("CLOSED", ((0, 7), (0, 11))))
        check(read(observer, AUDIT, (0, 1)) == ((3, 2, 2),))
        check(read(observer, AUDIT, (3, 1)) == ((4, 0, 0),))
        check(read(observer, AUDIT, (4, 1)) == ())
        print("checks audit: (3,2,2), (4,0,0); no automatic repair")
