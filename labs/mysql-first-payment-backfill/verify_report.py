"""Run the MySQL report against synthetic append-only payment facts."""
from contextlib import closing
from datetime import date
from pathlib import Path
import signal
import sys

import pymysql

from verify import interrupt, main


SQL = Path(__file__).with_name("report.sql").read_text()
BEFORE = "2026-12-04 00:00:00"
AFTER = "2026-12-05 00:00:00"
START = "2026-11-30"
END = "2026-12-04"


def report(cfg, cutoff, start=START, end=END, *, wrong=False):
    sql = SQL
    if wrong:
        # Anti-example: falsely treats start of the visible calendar as start of history.
        anchor = "AND p.paid_at_utc IS NOT NULL AND p.recorded_at_utc<a.cutoff_utc"
        assert sql.count(anchor) == 1
        sql = sql.replace(anchor, anchor + "\n"
                          "      AND DATE(CONVERT_TZ(p.paid_at_utc,'+00:00','+08:00'))>=a.from_day")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute(sql, (start, end, cutoff))
        return {day.isoformat(): (p, site, draw, mall, signup)
                for day, p, site, draw, mall, signup in c.fetchall()}


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("SELECT VERSION()")
        print("MySQL", c.fetchone()[0], flush=True)
        c.execute("CREATE DATABASE lab_firstpay")
        c.execute("CREATE TABLE lab_firstpay.calendar (day_local DATE PRIMARY KEY) ENGINE=InnoDB")
        c.execute("CREATE TABLE lab_firstpay.members (member_id CHAR(1) PRIMARY KEY, "
                  "signup_day DATE NOT NULL) ENGINE=InnoDB")
        for table in ("draw_payment", "mall_payment"):
            c.execute(f"CREATE TABLE lab_firstpay.{table} (trade_id VARCHAR(32) PRIMARY KEY, "
                      "member_id CHAR(1), paid_at_utc DATETIME(6), recorded_at_utc DATETIME(6) NOT NULL, "
                      "status VARCHAR(12) NOT NULL, amount_cent INT NOT NULL) ENGINE=InnoDB")
        days = ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
        c.executemany("INSERT INTO lab_firstpay.calendar VALUES (%s)", [(d,) for d in days])
        # G intentionally has no registration-dimension row.
        c.executemany("INSERT INTO lab_firstpay.members VALUES (%s,%s)",
                      [("A", "2026-11-01"), ("B", "2026-11-01"), ("C", "2026-12-01"),
                       ("D", "2026-11-01"), ("E", "2026-12-01"), ("F", "2026-12-01")])

        def insert(table, rows):
            c.executemany(f"INSERT INTO lab_firstpay.{table} VALUES (%s,%s,%s,%s,%s,%s)", rows)

        def paid(key, member, at, seen="2026-12-03 00:00:00", amount=100):
            return key, member, at, seen, "PAID", amount

        insert("draw_payment", [
            paid("trade-1", "A", "2026-12-01 02:00:00"),
            paid("b1", "B", "2026-11-30 16:00:00"),
            paid("b2", "B", "2026-12-01 03:00:00"),
            paid("d1", "D", "2026-11-30 14:00:00"),
            paid("g1", "G", "2026-12-01 16:00:00"),
            paid("f1", "F", "2026-12-01 02:00:00", amount=0),
        ])
        insert("mall_payment", [
            paid("trade-1", "C", "2026-11-30 16:30:00"),  # Product-local IDs may collide.
            paid("d1", "D", "2026-12-01 14:00:00"),
            paid("a1", "A", "2026-12-02 01:00:00"),
            ("p1", "E", "2026-12-01 03:00:00", "2026-12-03 00:00:00", "PENDING", 100),
            paid("unknown", None, "2026-12-01 02:00:00"),
            paid("outside", "H", "2026-12-03 16:00:00", seen="2026-12-04 03:00:00"),
        ])

        old = report(cfg, BEFORE)
        assert old == {
            "2026-11-30": (1, 1, 1, 0, 0),
            "2026-12-01": (4, 3, 2, 2, 1),
            "2026-12-02": (2, 1, 1, 1, 0),
            "2026-12-03": (0, 0, 0, 0, 0),
        }
        assert report(cfg, BEFORE, start="2026-12-01")["2026-12-01"][1] == 3
        assert report(cfg, BEFORE, start="2026-12-01", wrong=True)["2026-12-01"][1] == 4
        print("month-only source falsely increases Dec 1 site-first from 3 to 4")

        insert("mall_payment", [
            paid("a0-late", "A", "2026-11-30 15:59:59.999999", seen=BEFORE),
        ])
        assert report(cfg, BEFORE) == old  # Equal ingestion timestamp is excluded.
        corrected = report(cfg, AFTER)
        assert corrected == {
            "2026-11-30": (2, 2, 1, 1, 0),
            "2026-12-01": (4, 2, 2, 2, 1),
            "2026-12-02": (2, 1, 1, 0, 0),
            "2026-12-03": (0, 0, 0, 0, 0),
        }

        # Materialize a toy published daily table; the usual forward-only refresh
        # only updates Dec 2 onward and would leave two historical counts wrong.
        c.execute("CREATE TABLE lab_firstpay.published (day_local DATE PRIMARY KEY, "
                  "paying INT, site INT, draw INT, mall INT, signup INT) ENGINE=InnoDB")
        c.executemany("INSERT INTO lab_firstpay.published VALUES (%s,%s,%s,%s,%s,%s)",
                      [(d, *values) for d, values in old.items()])

        def replace_days(from_date, until_date, rows):
            db.begin()
            try:
                c.execute("DELETE FROM lab_firstpay.published WHERE day_local>=%s AND day_local<%s",
                          (from_date, until_date))
                c.executemany("INSERT INTO lab_firstpay.published VALUES (%s,%s,%s,%s,%s,%s)",
                              [(d, *values) for d, values in rows.items()])
                db.commit()
            except BaseException:
                db.rollback()
                raise

        def published():
            with closing(pymysql.connect(**cfg)) as reader, reader.cursor() as cur:
                cur.execute("SELECT * FROM lab_firstpay.published ORDER BY day_local")
                return {d.isoformat(): tuple(v) for d, *v in cur.fetchall()}

        replace_days("2026-12-02", END, report(cfg, AFTER, start="2026-12-02"))
        assert published()["2026-11-30"] != corrected["2026-11-30"]
        assert published()["2026-12-01"] != corrected["2026-12-01"]
        for _ in range(2):
            replace_days(START, END, corrected)
            assert published() == corrected
        assert len(corrected) == (date.fromisoformat(END) - date.fromisoformat(START)).days
        print("late backfill: Nov 30 site-first 1->2; Dec 1 site-first 3->2; Dec 2 mall-first 1->0")
        print("old cutoff reproduces old result; trailing-only refresh is stale; rebuilding range twice matches")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
