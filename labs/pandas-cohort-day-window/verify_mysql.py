"""Cross-check the existing MySQL gross LTV report in a private loopback fixture."""
from contextlib import closing
from datetime import date, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
import sys

import pandas as pd
import pymysql

from audit import Row, audit, compare

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "labs/mysql-cohort-payment-ltv"),
                str(ROOT / "labs/mysql-commission-settlement")]
import lab_mysql_docker
import verify_ltv

FIRST, END, TODAY = (date(2026, 12, day) for day in (1, 4, 5))


def extract(cur):
    # Only these fixture DATETIME(3) columns are defined to be UTC without an offset.
    cur.execute("SELECT member_id,registered_utc FROM registrations")
    signups = pd.DataFrame([(member, at.replace(tzinfo=timezone.utc)) for member, at in cur.fetchall()],
                           columns=["member_id", "signup_utc"])
    cur.execute("SELECT stream,event_id,member_id,paid_utc,cent FROM captured_purchase")
    payments = pd.DataFrame([(src, event, member, at.replace(tzinfo=timezone.utc), cents)
                             for src, event, member, at, cents in cur.fetchall()],
                            columns=["stream", "event_id", "member_id", "paid_utc", "cents"])
    payments["cents"] = payments.cents.astype("int64")
    cur.execute("SELECT business_day,stream FROM coverage")
    return signups, payments, cur.fetchall()


def report(cur, fixed=True, today=TODAY, horizon=1):
    cur.execute(verify_ltv.SQL, dict(first_registration=FIRST, last_registration_excl=END,
                                     current_business_day=today, max_day_no=horizon, same_cohorts=fixed))
    rows = {}
    for scope, day, index, *values in cur.fetchall():
        key = scope, day, index
        if key in rows:
            raise ValueError("repeated SQL report key")
        rows[key] = Row(*values)
    return rows


def check(cur, inputs, fixed=True, today=TODAY, horizon=1):
    sql = report(cur, fixed, today, horizon)
    compare(sql, audit(*inputs, first=FIRST, end=END, today=today, horizon=horizon, fixed=fixed))
    return sql


def begin(cur):
    cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")


def exercise(cfg):
    with closing(pymysql.connect(**cfg)) as reader, reader.cursor() as cur:
        cur.execute("SELECT VERSION()")
        version = cur.fetchone()[0]
        if not version.startswith("8.4."):
            raise RuntimeError("Expected the isolated MySQL 8.4 fixture")
        print("MySQL", version, "pandas", pd.__version__)
        # Reuse the complete original SQL regression. Its final state has one immature cohort.
        verify_ltv.exercise(cfg, None, docker_84=True)
        cur.execute("USE cohort_ltv_fixture")
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        begin(cur)
        before = report(cur)
        key = ("TOTAL", None, 0)
        assert before[key] == Row(9, 8, 29, 29, Decimal("3.63"))
        assert before["TOTAL", None, 1] == Row(9, 8, None, 227, Decimal("28.38"))
        control = (Decimal(29) / 8).quantize(Decimal(".01"), rounding=ROUND_HALF_EVEN)
        assert control == Decimal("3.62")
        print("CONTROL 29/8=3.625 half-even=3.62 MySQL=3.63 cents/person")

        with closing(pymysql.connect(**cfg, database="cohort_ltv_fixture")) as writer, writer.cursor() as other:
            # Commit the missing close between reading SQL and fetching the independent inputs.
            other.execute("INSERT INTO coverage VALUES ('2026-12-04','draw')")
            mixed = audit(*extract(other), first=FIRST, end=END, today=TODAY, horizon=1, fixed=True)
            assert mixed[key] == Row(9, 9, 1029, 1029, Decimal("114.33"))
            try:
                compare(before, mixed)
            except ValueError as mismatch:
                assert "observed" in str(mismatch)
            else:
                raise AssertionError("mixed snapshots accepted")
            frozen = extract(cur)
            compare(before, audit(*frozen, first=FIRST, end=END, today=TODAY, horizon=1, fixed=True))
            assert check(cur, frozen) == before
            changing = check(cur, frozen, fixed=False)
            assert changing[key].observed == 9 and changing["TOTAL", None, 1].observed == 8
            pending = check(cur, frozen, today=date(2026, 12, 3), horizon=2)
            assert all(pending["TOTAL", None, i] == Row(9, 0, None, None, None) for i in range(3))
            print("PASS same snapshot D0=29/8 -> 3.63 D1=227/8 -> 28.38; changing counts=9/8; mixed rejected; pending=NULL")
            reader.commit()
            begin(cur)
            revised = check(cur, extract(cur))
            assert revised[key] == mixed[key]
            assert revised["TOTAL", None, 1] == Row(9, 9, None, 1227, Decimal("136.33"))
            reader.commit()
            print("PASS new snapshot D0=1029/9 -> 114.33 D1=1227/9 -> 136.33")

            # A different sealed sample: one empty cohort and a gap followed by a complete day.
            writer.begin()
            other.execute("DELETE FROM captured_purchase WHERE stream='mall' AND event_id=5")
            other.execute("DELETE FROM coverage WHERE business_day='2026-12-02' AND stream='draw'")
            writer.commit()
            begin(cur)
            last = check(cur, extract(cur))
            assert last["COHORT", FIRST, 1].cumulative is None
            assert last[key] == Row(9, 1, 0, 0, Decimal("0.00"))
            reader.commit()
            print("PASS coverage hole blocks D1; completed empty cohort contributes 0/1 -> 0.00")


if __name__ == "__main__":
    lab_mysql_docker.run("ltv-crosscheck", exercise)
