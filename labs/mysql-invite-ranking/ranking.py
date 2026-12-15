from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path
import signal
import sys
from zoneinfo import ZoneInfo

import pymysql
from consumption import check_consumption
from consumption_snapshot import check_snapshots
from publication import check_publication
from verify_receipt import check_receipts
from retention import check_retention
from verify import interrupt, main

MONTH = date(2026, 12, 1)
CN = ZoneInfo("Asia/Shanghai")
TOTALS = """
    SELECT i.invitee, COUNT(e.payment_id)>0 AS paid,
           COALESCE(SUM(e.spent_cent),0) AS spent_cent,
           COALESCE(SUM(e.credit_cent),0) AS credit_cent
    FROM invitation i LEFT JOIN paid_event e
      ON e.inviter=i.inviter AND e.invitee=i.invitee
      AND e.paid_at_utc >= %s AND e.paid_at_utc < %s
    WHERE i.inviter=%s
    GROUP BY i.invitee
"""


def month_at(utc_now):
    return utc_now.astimezone(CN).date().replace(day=1)


def bounds(month):
    if month.day != 1:
        raise ValueError("not a month start")
    nxt = date(month.year + (month.month == 12), (month.month % 12) + 1, 1)
    return tuple(datetime.combine(d, time(), CN).astimezone(timezone.utc).replace(tzinfo=None)
                 for d in (month, nxt))


def stage(cur, inviter, month):
    cur.execute("INSERT INTO ranking_version (inviter,month_start) VALUES (%s,%s)", (inviter, month))
    version = cur.lastrowid
    # READ COMMITTED: one source statement computes membership, paid flag and every total.
    cur.execute("""INSERT INTO ranking_row (version_id,invitee,paid,spent_cent,credit_cent)
                   SELECT %s, invitee, paid, spent_cent, credit_cent FROM ("""
                + TOTALS + ") AS ranked", (version, *bounds(month), inviter))
    return version


def publish(cfg, inviter, month):
    # In this small lab callers serialize publishes for each inviter/month.
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            version = stage(cur, inviter, month)
            db.commit()
            return version
        except BaseException:
            db.rollback()
            raise


def latest(cfg, inviter, month):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("""SELECT version_id FROM ranking_version WHERE inviter=%s AND month_start=%s
                       ORDER BY version_id DESC LIMIT 1""", (inviter, month))
        row = cur.fetchone()
        return row[0] if row else None


@dataclass(frozen=True)
class Next:
    inviter: int
    month: date
    paid: int | None
    version: int
    spent: int
    invitee: int


def page(cfg, inviter, month, paid, version, cursor=None, size=2):
    if paid not in (None, 0, 1) or not 1 <= size <= 50:
        raise ValueError("invalid page request")
    if cursor is not None and (cursor.inviter, cursor.month, cursor.paid, cursor.version) != (
            inviter, month, paid, version):
        raise ValueError("cursor scope changed; start at page one")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("""SELECT 1 FROM ranking_version
                       WHERE version_id=%s AND inviter=%s AND month_start=%s""", (version, inviter, month))
        if cur.fetchone() is None:
            raise ValueError("unknown ranking version")
        where = "version_id=%s"
        args = [version]
        if paid is not None:
            where += " AND paid=%s"
            args.append(paid)
        if cursor is not None:
            where += " AND (spent_cent<%s OR (spent_cent=%s AND invitee<%s))"
            args.extend((cursor.spent, cursor.spent, cursor.invitee))
        cur.execute("""SELECT invitee,spent_cent,credit_cent FROM ranking_row WHERE """ + where
                    + " ORDER BY spent_cent DESC,invitee DESC LIMIT %s", (*args, size + 1))
        rows = [tuple(map(int, row)) for row in cur.fetchall()]
        more = len(rows) > size
        rows = rows[:size]
        nxt = Next(inviter, month, paid, version, rows[-1][1], rows[-1][0]) if more else None
        return rows, nxt


def live_after(cfg, inviter, month, paid, last_spent, last_invitee):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("""SELECT invitee FROM (""" + TOTALS + """) x
                       WHERE paid=%s AND (spent_cent<%s OR (spent_cent=%s AND invitee<%s))
                       ORDER BY spent_cent DESC,invitee DESC LIMIT 2""",
                    (*bounds(month), inviter, paid, last_spent, last_spent, last_invitee))
        return [key for (key,) in cur.fetchall()]


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE ranking_lab")
    cfg = dict(config, database="ranking_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for q in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if q.strip():
                cur.execute(q)
        cur.executemany("INSERT INTO invitation VALUES (%s,%s)", [(1, n) for n in range(1, 6)] + [(2, 8), (2, 9)])
        # Amounts are already committed trusted facts; credit is per event, not per month.
        cur.executemany("INSERT INTO paid_event VALUES (%s,%s,%s,%s,%s,%s,%s)", [
            ("MALL", 1, 1, 1, "2026-11-30 16:00:00", 699, 6),
            ("BOX", 1, 1, 1, "2026-12-01", 501, 5),
            ("MALL", 2, 1, 2, "2026-12-02", 1000, 10),
            ("MALL", 3, 1, 3, "2026-12-02", 900, 9),
            ("MALL", 4, 1, 4, "2026-12-02", 800, 8),
            ("MALL", 5, 1, 5, "2026-11-30 15:59:59.999999", 9900, 99),
            ("MALL", 6, 1, 1, "2026-12-31 16:00:00", 9999, 99),
            ("MALL", 7, 2, 8, "2026-12-02", 100, 1),
            ("MALL", 8, 2, 9, "2026-12-02", 100, 1),
        ])
    old = publish(cfg, 1, MONTH)
    assert latest(cfg, 1, MONTH) == old
    initial, next_page = page(cfg, 1, MONTH, 1, old)
    assert initial == [(1,1200,11), (2,1000,10)] and next_page, initial
    assert page(cfg, 1, MONTH, 0, old)[0] == [(5,0,0)]
    assert len(page(cfg, 1, MONTH, None, old, size=50)[0]) == 5

    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("INSERT INTO paid_event VALUES ('BOX',2,1,3,'2026-12-03',200,2)")
        cur.execute("INSERT INTO paid_event VALUES ('BOX',3,1,5,'2026-12-03',100,1)")
    assert live_after(cfg, 1, MONTH, 1, next_page.spent, next_page.invitee) == [4, 5]
    stable, tail = page(cfg, 1, MONTH, 1, old, next_page)
    assert stable == [(3,900,9), (4,800,8)] and tail is None, stable
    assert page(cfg, 1, MONTH, 0, old)[0] == [(5,0,0)]

    # Simulate a failed publication before commit; neither header nor rows are visible.
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        staged = stage(cur, 1, MONTH)
        assert latest(cfg, 1, MONTH) == old
        db.rollback()
    try:
        page(cfg, 1, MONTH, 1, staged)
        raise AssertionError("aborted version visible")
    except ValueError as e:
        assert str(e) == "unknown ranking version"

    new = publish(cfg, 1, MONTH)
    assert latest(cfg, 1, MONTH) == new
    assert [row[0] for row in page(cfg, 1, MONTH, 1, new, size=50)[0]] == [1,3,2,4,5]
    assert page(cfg, 1, MONTH, 0, new)[0] == []
    for request in [(2, MONTH, 1, old), (1, MONTH, 0, old),
                    (1, MONTH, 1, new), (1, date(2027,1,1), 1, old)]:
        try:
            page(cfg, *request, cursor=next_page)
            raise AssertionError("accepted a mismatching scope")
        except ValueError as e:
            assert str(e) == "cursor scope changed; start at page one"
    # Changing the supplied request and stripping the cursor still cannot read another inviter's version.
    try:
        page(cfg, 2, MONTH, 1, old)
        raise AssertionError("cross-inviter read")
    except ValueError as e:
        assert str(e) == "unknown ranking version"

    other = publish(cfg, 2, MONTH)
    head, tie = page(cfg, 2, MONTH, 1, other, size=1)
    assert head == [(9,100,1)] and tie
    assert page(cfg, 2, MONTH, 1, other, tie, size=1) == ([(8,100,1)], None)

    just_before = datetime(2026,12,31,15,59,59,999999,tzinfo=timezone.utc)
    just_after = datetime(2026,12,31,16,0,0,tzinfo=timezone.utc)
    assert month_at(just_before) == MONTH
    january = month_at(just_after)
    assert january == date(2027,1,1)
    january_version = publish(cfg, 1, january)
    assert page(cfg, 1, january, 1, january_version)[0] == [(1,9999,99)]
    assert page(cfg, 1, MONTH, 1, old, next_page) == (stable, None)
    print("MySQL 8.0.46 / InnoDB / TLS, first page (1,2); live after update (4,5), pinned (3,4)")
    print("fresh ranks (1,3,2,4,5); old unpaid row still 5; ties, atomic rollback, scope, Beijing rollover passed")
    print("two payments 699+501 cents, stored credit 6+5=11 cents (not aggregate 12)")
    check_consumption(cfg, MONTH, bounds)
    check_snapshots(cfg, MONTH, bounds)
    check_retention(cfg, MONTH, bounds)
    check_publication(cfg, MONTH, bounds)
    check_receipts(cfg, MONTH, bounds)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
