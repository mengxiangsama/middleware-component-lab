"""Publish and read a bounded immutable spend list, not a commission ledger."""
from contextlib import closing
from datetime import date

import pymysql

from consumption import SQL, STATES, monthly_list

MAX_ROWS = 1000
PAGE_TEMPLATE = """
WITH header AS (
    {header}
), filtered AS (
    SELECT s.invitee, s.spent_cent, s.credit_cent, s.spend_status
    FROM spend_snapshot_row s JOIN header h USING (version_id)
    WHERE %(status)s IS NULL OR s.spend_status=%(status)s
), totals AS (
    SELECT COUNT(*) AS total FROM filtered
), page_rows AS (
    SELECT * FROM filtered
    ORDER BY credit_cent DESC, invitee DESC
    LIMIT %(size)s OFFSET %(offset)s
)
SELECT totals.total, h.sources_ready, p.invitee, p.spent_cent, p.credit_cent, p.spend_status, h.version_id
FROM header h CROSS JOIN totals LEFT JOIN page_rows p ON TRUE
ORDER BY p.credit_cent DESC, p.invitee DESC
"""

PINNED = PAGE_TEMPLATE.format(header="""
    SELECT version_id, sources_ready FROM spend_snapshot
    WHERE version_id=%(version)s AND inviter=%(inviter)s AND month_start=%(month)s
""")
FIRST = PAGE_TEMPLATE.format(header="""
    SELECT s.version_id, s.sources_ready
    FROM spend_current c JOIN spend_snapshot s USING (inviter, month_start, version_id)
    WHERE c.inviter=%(inviter)s AND c.month_start=%(month)s
""")


def stage(cur, inviter, month, bounds, row_limit):
    if not 1 <= row_limit <= MAX_ROWS:
        raise ValueError("invalid snapshot row limit")
    start, stop = bounds(month)
    # Identical consistent read to the live list, now bounded and deliberately unfiltered.
    cur.execute(SQL, dict(inviter=inviter, month=month, start=start, stop=stop,
                          status=None, size=row_limit, offset=0))
    rows = cur.fetchall()
    total, ready = rows[0][:2]
    if total > row_limit:
        raise ValueError("snapshot too large; refusing a partial publication")
    entries = [row[2:] for row in rows if row[2] is not None]
    if total != len(entries):
        raise RuntimeError("snapshot source count changed")
    cur.execute("INSERT INTO spend_snapshot (inviter,month_start,sources_ready) VALUES (%s,%s,%s)",
                (inviter, month, ready))
    version = cur.lastrowid
    if entries:
        cur.executemany("""INSERT INTO spend_snapshot_row
                            (version_id,invitee,spent_cent,credit_cent,spend_status)
                            VALUES (%s,%s,%s,%s,%s)""", [(version, *row) for row in entries])
    return version


def publish(cfg, inviter, month, bounds, row_limit=MAX_ROWS):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            version = stage(cur, inviter, month, bounds, row_limit)
            db.commit()
            return version
        except BaseException:
            db.rollback()
            raise


class SnapshotUnavailable(ValueError):
    # Same result for absent and out-of-scope snapshots.
    pass


def page(cfg, inviter, month, version, status=None, *, size=50, offset=0):
    _, total, ready, entries = read_page(cfg, PINNED, inviter, month, version, status, size, offset)
    return total, ready, entries


def first_page(cfg, inviter, month, status=None, *, size=50):
    # Resolve the active pointer and return its rows in the same consistent statement.
    return read_page(cfg, FIRST, inviter, month, None, status, size, 0)


def read_page(cfg, query, inviter, month, version, status, size, offset):
    if status not in STATES or not 1 <= size <= 50 or offset < 0:
        raise ValueError("invalid invitee list request")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute(query, dict(inviter=inviter, month=month, version=version,
                               status=status, size=size, offset=offset))
        rows = cur.fetchall()
    if not rows:
        raise SnapshotUnavailable("unknown spend snapshot in this scope")
    total, ready = rows[0][:2]
    return rows[0][6], total, bool(ready), [(i, int(s), int(c), k)
                                           for _, _, i, s, c, k, _ in rows if i is not None]


def check_snapshots(cfg, month, bounds):
    def assert_unavailable(inviter, month, version):
        try:
            page(cfg, inviter, month, version)
        except ValueError as e:
            assert str(e) == "unknown spend snapshot in this scope"
        else:
            raise AssertionError("leaked or uncommitted snapshot")

    # A genuine empty snapshot and a missing/out-of-scope version are different.
    empty = publish(cfg, 99, month, bounds)
    assert page(cfg, 99, month, empty) == (0, False, [])
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("DELETE FROM monthly_source_ready WHERE inviter=3 AND month_start=%s AND channel='BOX'",
                    (month,))
    old = publish(cfg, 3, month, bounds)
    assert page(cfg, 3, month, old, "SPENT", size=2) == (
        3, False, [(22,300,3,"SPENT"), (26,90,0,"SPENT")])
    assert page(cfg, 3, month, old, "PENDING")[0] == 3

    # A new paid row and certified coverage cause both ranking and category changes.
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        db.begin()
        cur.execute("INSERT INTO paid_event VALUES ('BOX',37,3,24,'2026-12-15',999,9)")
        cur.execute("INSERT INTO monthly_source_ready VALUES (3,%s,'BOX')", (month,))
        db.commit()
        db.begin()
        staged = stage(cur, 3, month, bounds, MAX_ROWS)
        assert_unavailable(3, month, staged)
        db.rollback()
    assert_unavailable(3, month, staged)

    assert monthly_list(cfg, 3, month, bounds, "SPENT", size=2, offset=2) == (
        4, True, [(26,90,0,"SPENT"), (21,99,0,"SPENT")])  # Repeats 26 from the old first page.
    assert page(cfg, 3, month, old, "PENDING")[0] == 3
    new = publish(cfg, 3, month, bounds)
    assert page(cfg, 3, month, old, "SPENT", size=2, offset=2) == (
        3, False, [(21,99,0,"SPENT")])
    assert page(cfg, 3, month, new, "SPENT", size=2) == (
        4, True, [(24,999,9,"SPENT"), (22,300,3,"SPENT")])
    assert page(cfg, 3, month, new, "SPENT", offset=50) == (4, True, [])
    assert page(cfg, 3, month, new, "PENDING") == (0, True, [])
    assert page(cfg, 3, month, new, "UNSPENT") == (
        2, True, [(25,0,0,"UNSPENT"), (23,0,0,"UNSPENT")])
    assert_unavailable(2, month, new)
    assert_unavailable(3, date(2027, 1, 1), new)
    try:
        publish(cfg, 3, month, bounds, row_limit=5)
    except ValueError as e:
        assert "refusing a partial publication" in str(e)
    else:
        raise AssertionError("published incomplete snapshot")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM spend_snapshot WHERE inviter=3 AND month_start=%s", (month,))
        assert cur.fetchone() == (2,)
    check_retirement(cfg, month, old, new)
    print("pinned spend list: old page 2 keeps 99-cent/0-credit member and total 3; live offset repeats member 26")
    print("pinned spend list: refreshed first page adds 999 cents/9 credit; total 4, coverage complete")
    print("pinned spend list: abort invisible, oversize refused, empty and unknown distinct, inviter/month fenced")


def check_retirement(cfg, month, expired, current):
    # Simulate already selected versions, not retention policy or automatic GC.
    scope = (3, month)
    old_page = (3, False, [(21, 99, 0, "SPENT")])
    fresh_page = (4, True, [(24, 999, 9, "SPENT"), (22, 300, 3, "SPENT")])
    delete_rows = """DELETE r FROM spend_snapshot_row r JOIN spend_snapshot h USING (version_id)
                     WHERE h.inviter=%s AND h.month_start=%s AND h.version_id=%s"""
    delete_header = "DELETE FROM spend_snapshot WHERE inviter=%s AND month_start=%s AND version_id=%s"

    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        db.begin()
        assert cur.execute(delete_rows, (99, month, expired)) == 0
        assert cur.execute(delete_header, (99, month, expired)) == 0
        assert cur.execute(delete_rows, (*scope, expired)) == 6
        # A reader on a different connection never sees the partial cleanup.
        assert page(cfg, *scope, expired, "SPENT", size=2, offset=2) == old_page
        assert cur.execute(delete_header, (*scope, expired)) == 1
        assert page(cfg, *scope, expired, "SPENT", size=2, offset=2) == old_page
        db.rollback()
        assert page(cfg, *scope, expired, "SPENT", size=2, offset=2) == old_page

        db.begin()
        assert cur.execute(delete_rows, (*scope, expired)) == 6
        assert cur.execute(delete_header, (*scope, expired)) == 1
        db.commit()
        cur.execute("SELECT COUNT(*) FROM spend_snapshot_row WHERE version_id=%s", (expired,))
        assert cur.fetchone() == (0,)

    for inviter, selected_month, version in ((*scope, expired), (99, month, current),
                                               (3, date(2027, 1, 1), current)):
        try:
            page(cfg, inviter, selected_month, version, "SPENT", size=2, offset=2)
        except SnapshotUnavailable as err:
            assert str(err) == "unknown spend snapshot in this scope"
        else:
            raise AssertionError("missing version must not return latest or an empty successful page")

    assert page(cfg, *scope, current, "PENDING") == (0, True, [])
    assert page(cfg, *scope, current, "SPENT", size=2) == fresh_page
    print("snapshot retention: previous page 2 intact until commit; rollback keeps it; after commit unavailable")
    print("explicit refresh starts new page 1: total 4, members 24 and 22; empty valid filter still total 0")
