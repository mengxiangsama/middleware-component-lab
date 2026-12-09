"""Verify the commission list against posted RELEASE rows in isolated MySQL."""
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
import signal
import sys

import pymysql
from verify import DDL, execute, interrupt, main, post, tx

PAGE = 50
FIRST = """
    SELECT day_on,ref,input_minor FROM posting
    WHERE promoter=%s AND kind='RELEASE'
    ORDER BY day_on DESC,ref DESC LIMIT %s
"""
AFTER = """
    SELECT day_on,ref,input_minor FROM posting
    WHERE promoter=%s AND kind='RELEASE'
      AND (day_on < %s OR (day_on = %s AND ref < %s))
    ORDER BY day_on DESC,ref DESC LIMIT %s
"""


@dataclass(frozen=True)
class Cursor:
    promoter: str
    day: date
    ref: bytes


@dataclass(frozen=True)
class Page:
    grants: tuple
    count: int
    pending_summary: int | None
    next_cursor: Cursor | None

    def compatible_items(self):
        pending = (("PENDING", self.pending_summary),) if self.pending_summary is not None else ()
        return pending + tuple(("GRANTED", row) for row in self.grants)


def list_page(conn, promoter, cursor=None, *, after_list=lambda: None):
    # A real HTTP API must get promoter from authorization, and bind a signed or
    # server-stored cursor to that promoter and all original filters.
    if cursor is not None and cursor.promoter != promoter:
        raise ValueError("cursor not valid for this promoter")
    execute(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    execute(conn, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    try:
        if cursor is None:
            entries = execute(conn, FIRST, (promoter, PAGE+1))
        else:
            entries = execute(conn, AFTER, (promoter, cursor.day, cursor.day, cursor.ref, PAGE+1))
        after_list()   # test a separately committed settlement before the COUNT/summary reads
        count = execute(conn, "SELECT COUNT(*) FROM posting WHERE promoter=%s AND kind='RELEASE'",
                        (promoter,))[0][0]
        grants = entries[:PAGE]
        next_cursor = Cursor(promoter, *grants[-1][:2]) if len(entries)>PAGE else None
        pending_summary = None
        if cursor is None:
            balance = execute(conn, "SELECT pending FROM account WHERE promoter=%s", (promoter,))
            if balance and balance[0][0] > 0:
                pending_summary = balance[0][0]
        return Page(grants, count, pending_summary, next_cursor)
    finally:
        conn.rollback()  # request-local READ ONLY transaction; don't keep a snapshot between pages


def identifiers(grants):
    return tuple(int(ref.decode("ascii")) for _, ref, _ in grants)


def run(config, _data):
    with closing(pymysql.connect(**config)) as browser:
        assert execute(browser, "SELECT VERSION()") == (("8.0.46",),)
        assert execute(browser, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        execute(browser, "CREATE DATABASE lab")
        execute(browser, "USE lab")
        for stmt in DDL:
            execute(browser, stmt)
        execute(browser, "CREATE INDEX grant_page ON posting "
                         "(promoter,kind,day_on DESC,ref DESC)")
        execute(browser, "INSERT INTO account VALUES ('demo',0,0),('pending-only',0,0),('exactly-50',0,0),('empty',0,0)")
        cfg = dict(config, database="lab")
        start = date(2026, 9, 1)

        def release(conn, promoter, i, day):
            ref = f"{i:05d}".encode("ascii")
            assert post(conn, promoter, "RELEASE", ref, 1, 0, day) == "posted"

        with closing(pymysql.connect(**cfg)) as writer:
            with tx(writer):
                assert post(writer,"demo","EARN",b"original",101,10_000,start) == "posted"
                assert post(writer,"exactly-50","EARN",b"original",50,10_000,start) == "posted"
                assert post(writer,"pending-only","EARN",b"original",7,10_000,start) == "posted"
                for i in range(1,101):
                    release(writer,"demo",i,start+timedelta(days=i//2))
                for i in range(1,51):
                    release(writer,"exactly-50",i,start+timedelta(days=i//2))

            def extra_posting():
                # This is a truly separate SQL transaction, not a process-local mutation.
                with tx(writer):
                    release(writer,"demo",101,start+timedelta(days=51))
                assert execute(writer,"SELECT pending,withdrawable FROM account WHERE promoter='demo'")==((0,101),)

            first = list_page(browser,"demo",after_list=extra_posting)
            assert identifiers(first.grants) == tuple(range(100,50,-1))
            assert first.count == 100 and first.pending_summary == 1
            assert len(first.compatible_items()) == 51 and first.compatible_items()[0] == ("PENDING",1)
            assert first.next_cursor == Cursor("demo",start+timedelta(days=25),b"00051")
            second = list_page(browser,"demo",first.next_cursor)
            assert identifiers(second.grants) == tuple(range(50,0,-1))
            assert second.count == 101 and second.next_cursor is None and second.pending_summary is None
            assert len(second.compatible_items()) == 50
            ids = identifiers(first.grants+second.grants)
            assert len(ids) == len(set(ids)) == 100 and sorted(ids) == list(range(1,101))
            # Negative controls: OFFSET includes the old last row, and date-only
            # seek incorrectly skips the tied 00050.
            by_offset = identifiers(execute(browser,FIRST + " OFFSET 50",("demo",PAGE)))
            assert by_offset == tuple(range(51,1,-1))
            by_day = identifiers(execute(browser,"""
                SELECT day_on,ref,input_minor FROM posting WHERE promoter='demo' AND kind='RELEASE'
                  AND day_on<%s ORDER BY day_on DESC,ref DESC LIMIT 50
                """, (first.next_cursor.day,)))
            assert by_day == tuple(range(49,0,-1))
            refreshed = list_page(browser,"demo")
            assert refreshed.count == 101 and identifiers(refreshed.grants)[0] == 101
            assert refreshed.pending_summary is None and len(refreshed.compatible_items()) == 50

        only = list_page(browser,"pending-only")
        exact = list_page(browser,"exactly-50")
        empty = list_page(browser,"empty")
        assert only == Page((),0,7,None) and only.compatible_items() == (("PENDING",7),)
        assert exact.pending_summary is None and len(exact.grants) == exact.count == 50 and exact.next_cursor is None
        assert empty == Page((),0,None,None) and empty.compatible_items() == ()
        try:
            list_page(browser,"exactly-50",first.next_cursor)
        except ValueError:
            pass
        else:
            raise AssertionError("cursor escaped its original promoter scope")
        c = first.next_cursor
        with browser.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute("ANALYZE TABLE posting")
            cur.fetchall()
            cur.execute("EXPLAIN " + AFTER,(c.promoter,c.day,c.day,c.ref,PAGE+1))
            plan = cur.fetchone()
        assert plan["key"] == "grant_page" and "filesort" not in (plan["Extra"] or "").lower(), plan
        print(f"PASS: EXPLAIN key={plan['key']} access={plan['type']} extra={plan['Extra']}")
        # The boundary prevents shifting for a new record at the top, but
        # the next request is not a frozen multi-page snapshot for backfills.
        with closing(pymysql.connect(**cfg)) as writer, tx(writer):
            assert post(writer,"demo","EARN",b"backfill-funding",1,10_000,start) == "posted"
            release(writer,"demo",102,start+timedelta(days=24))
        backfilled = list_page(browser,"demo",first.next_cursor)
        assert identifiers(backfilled.grants) == (50,102,*range(49,1,-1))
        assert backfilled.count == 102 and backfilled.next_cursor is not None
        tail = list_page(browser,"demo",backfilled.next_cursor)
        assert identifiers(tail.grants) == (1,) and tail.next_cursor is None
        print("PASS: backdated 102 enters older cursor window; cursor is not a frozen cross-page snapshot")
    print("PASS: 50 posted grants + one pending summary, real total=100 even with a commit during the request")
    print("PASS: next page IDs 50..1, real total now=101; OFFSET repeats 51, date-only skips 50")
    print("PASS: refresh sees 101; pending-only total=0; empty and exact-50 have no next cursor; scope checked")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    assert len(sys.argv) == 4
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
