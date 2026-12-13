"""Verify MySQL page counts against a wholly synthetic set of visit events."""
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
import runpy
import signal
import sys

import pymysql


HERE = Path(__file__).resolve().parent
fixture = runpy.run_path(str(HERE.parent / "mysql-commission-settlement" / "verify.py"))
sql = fixture["execute"]


def record(conn, values):
    """A repeat of one delivered event is not a new visit; distinct visits have distinct IDs."""
    event, page, stamp, member = values
    try:
        sql(conn, "INSERT INTO page_visit VALUES (%s,%s,%s,%s)", values)
    except pymysql.err.IntegrityError as error:
        if error.args[0] != 1062:
            raise
        # Duplicate-key checks use current rows. An older RR snapshot may
        # not see the winning insert, so compare using a locking read.
        prior = sql(conn, """
            SELECT page,occurred_utc,member_id FROM page_visit
            WHERE event_id=%s FOR SHARE
        """, (event,))
        if not prior:
            raise RuntimeError("duplicate event row missing; retry or reconcile") from error
        return "REPLAY" if prior == ((page, stamp, member),) else "CONFLICT"
    return "STORED"


def report(conn, first, until, page):
    if not 1 <= (until - first).days <= 90:
        raise ValueError("choose 1 to 90 days, with an exclusive end")
    if page not in {b"HOME", b"BAG", b"SEARCH"}:
        raise ValueError("unsupported page")
    # Parameterized, shared scope for the whole-period card and all daily rows.
    return sql(conn, (HERE / "report.sql").read_text(), (first, until, page))


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        sql(admin, "CREATE DATABASE lab")
    config = dict(cfg, database="lab")
    with closing(pymysql.connect(**config)) as ingest, closing(pymysql.connect(**config)) as read:
        sql(ingest, (HERE / "schema.sql").read_text())
        # Non-default connection time zone: the report uses explicit UTC storage and fixed +08 offset.
        sql(read, "SET SESSION time_zone='-05:00'")
        home, bag = b"HOME", b"BAG"
        def event(id_, utc, who, page=home):
            return id_.encode("ascii"), page, datetime.fromisoformat(utc), who

        guest1 = event("g-1", "2026-12-06 16:00:00.000000", None)  # exact beginning, Beijing 7th
        events = [
            event("outside-before", "2026-12-06 15:59:59.999999", 90),
            guest1,
            event("g-2", "2026-12-07 08:00:00", None),
            event("a-1", "2026-12-07 00:10:00", 1),
            event("a-2", "2026-12-07 15:30:00", 1),
            event("b-1", "2026-12-07 15:59:59.999999", 2),
            event("a-3", "2026-12-07 16:00:00.000000", 1),  # Beijing 8th
            event("c-1", "2026-12-08 03:00:00", 3),
            event("g-3", "2026-12-08 04:00:00", None),
            event("bag-other-scope", "2026-12-09 02:00:00", 4, page=bag),
            event("outside-end", "2026-12-09 16:00:00.000000", 91),  # Beijing 10th excluded
        ]
        assert all(record(ingest, row) == "STORED" for row in events)
        assert record(ingest, guest1) == "REPLAY"
        assert record(ingest, (*guest1[:-1], 777)) == "CONFLICT"  # no retroactive login
        assert sql(read, "SELECT member_id FROM page_visit WHERE event_id=%s", (guest1[0],)) == ((None,),)
        try:
            record(ingest, event("invalid-user-zero", "2026-12-07 08:00:00", 0))
        except pymysql.err.OperationalError as error:
            assert error.args[0] == 3819
        else:
            raise AssertionError("invalid member placeholder would corrupt exact UV")

        first, day2, day3, until = (date(2026, 12, d) for d in (7, 8, 9, 10))
        rows = report(read, first, until, home)
        assert rows == (
            ("DAY", first, 5, 3, 2, 2),
            ("DAY", day2, 3, 2, 1, 2),
            ("DAY", day3, 0, 0, 0, 0),
            ("PERIOD", None, 8, 5, 3, 3),
        )
        assert sum(row[-1] for row in rows if row[0] == "DAY") == 4 != rows[-1][-1]
        assert all(row[2] == row[3] + row[4] for row in rows)
        assert report(read, first, day2, home) == (
            ("DAY", first, 5, 3, 2, 2), ("PERIOD", None, 5, 3, 2, 2),
        )
        assert report(read, first, until, bag)[-1] == ("PERIOD", None, 1, 1, 0, 1)
        assert report(read, first, until, b"SEARCH")[-1] == ("PERIOD", None, 0, 0, 0, 0)
        for bad in ((first, first, home), (first, date(2027, 4, 1), home), (first, until, b"UNKNOWN")):
            try:
                report(read, *bad)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid report range or page accepted")
        print("Beijing dates 7/8/9: PV 5/3/0, guest PV 2/1/0, logged UV 2/2/0")
        print("HOME full-period PV 8 = logged PV 5 + guest PV 3; logged UV 3, not daily sum 4")
        print("cutoffs, page filters, replay/conflict, zero-member rejection and zero-day output passed")
        # The retry worker did a normal read before the first delivery committed.
        # Its old consistent snapshot cannot see that row, but the unique check can.
        with closing(pymysql.connect(**config)) as old:
            committed = event("guest-late-commit", "2026-12-07 01:20:00", None)
            identity = (committed[0],)
            sql(old, "START TRANSACTION WITH CONSISTENT SNAPSHOT")
            try:
                assert sql(old, "SELECT member_id FROM page_visit WHERE event_id=%s", identity) == ()
                assert record(ingest, committed) == "STORED"
                assert sql(old, "SELECT member_id FROM page_visit WHERE event_id=%s", identity) == ()
                retry = record(old, committed)
                assert retry == "REPLAY", f"same event with stale snapshot yielded {retry}"
                assert record(old, (*committed[:-1], 777)) == "CONFLICT"
                assert sql(old, "SELECT member_id FROM page_visit WHERE event_id=%s", identity) == ()
            finally:
                old.rollback()
            assert sql(read, "SELECT member_id FROM page_visit WHERE event_id=%s", identity) == ((None,),)
            assert report(read, first, until, home)[-1] == ("PERIOD", None, 9, 5, 4, 3)
            print("old RR snapshot: identical retry REPLAY, changed member CONFLICT; HOME 9/5/4/3")
        print("MySQL 8.0.46 synthetic page events, READ from isolated TCP/TLS; no BI service")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    fixture["main"](*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
