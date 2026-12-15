"""Compare a stale stored coupon state with a deterministic wallet display projection."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import importlib.util
import signal
import sys

import pymysql

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "mysql_fixture", HERE.parent / "mysql-commission-settlement" / "verify.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

WALLET = (HERE / "wallet.sql").read_text()
EXPIRES = datetime(2026, 4, 15, 12)
TICK = timedelta(microseconds=1)
TAB = {
    "available": ("AVAILABLE",),
    "history": ("USED", "EXPIRED"),
    "internal_review": ("REVIEW",),
}


def fetch(cur, sql, params=None):
    cur.execute(sql, params)
    return cur.fetchall()


def wallet(cur, as_of, tab, *, after=None, limit=3):
    clause = ", ".join(f"%(state{i})s" for i, _ in enumerate(TAB[tab]))
    params = dict(account=7, as_of=as_of, limit=limit)
    params.update({f"state{i}": status for i, status in enumerate(TAB[tab])})
    where = f" WHERE display_status IN ({clause}) "
    # Count has the same eligibility as the list, before its cursor and LIMIT.
    total = fetch(cur, WALLET + "SELECT COUNT(*) FROM wallet" + where, params)[0][0]
    if after:
        params.update(issued=after[1], issue=after[0])
        where += " AND (issued_at < %(issued)s OR (issued_at = %(issued)s AND issue_id < %(issue)s)) "
    rows = fetch(cur, WALLET + "SELECT issue_id, issued_at FROM wallet" + where
                 + " ORDER BY issued_at DESC, issue_id DESC LIMIT %(limit)s", params)
    return [r[0] for r in rows], total, rows[-1] if rows else None


def old(cur, as_of):
    p = dict(account=7, as_of=as_of)
    base = "SELECT issue_id FROM coupon_issue WHERE account_id=%(account)s AND "
    filters = (
        "(status=0 AND (expires_at IS NULL OR expires_at > %(as_of)s))",
        "(status=1 OR (status=2 AND (expires_at IS NULL OR expires_at < %(as_of)s)))",
    )
    return [[r[0] for r in fetch(cur, base + f + " ORDER BY issue_id DESC", p)] for f in filters]


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        v = fetch(cur, "SELECT VERSION()")[0][0]
        print("MySQL:", v)
        cur.execute("CREATE DATABASE coupon_wallet")
        cur.execute("USE coupon_wallet")
        cur.execute("""CREATE TABLE coupon_issue (
            account_id BIGINT NOT NULL, issue_id BIGINT NOT NULL,
            issued_at DATETIME(6) NOT NULL, expires_at DATETIME(6), status TINYINT NOT NULL,
            PRIMARY KEY (account_id, issue_id),
            KEY wallet_order (account_id, issued_at DESC, issue_id DESC)
        ) ENGINE=InnoDB""")
        # The fixture gives all issued rows the same sort time to exercise the real ID tie-break.
        issued = EXPIRES - timedelta(days=1)
        rows = [(7, 11, issued, EXPIRES, 0), (7, 12, issued, None, 0),
                (7, 13, issued, EXPIRES, 1), (7, 14, issued, EXPIRES, 2),
                (7, 15, issued, None, 2), (7, 16, issued, EXPIRES + timedelta(days=1), 0),
                (8, 51, issued, None, 0)]
        cur.executemany("INSERT INTO coupon_issue VALUES (%s,%s,%s,%s,%s)", rows)
        before, at, after = EXPIRES-TICK, EXPIRES, EXPIRES+TICK
        assert old(cur, before) == [[16, 12, 11], [15, 13]]
        assert old(cur, at) == [[16, 12], [15, 13]]
        assert old(cur, after) == [[16, 12], [15, 14, 13]]
        print("old unused #11: available -> missing -> missing; explicit #14: missing -> missing -> history")

        for as_of, wants in [(before, ([16, 12, 11], [13], [15, 14])),
                             (at, ([16, 12], [13, 11], [15, 14])),
                             (after, ([16, 12], [13, 11], [15, 14]))]:
            partition = []
            for tab, want in zip(TAB, wants):
                ids, total, _ = wallet(cur, as_of, tab)
                assert ids == want and total == len(want), (as_of, tab, ids, total)
                partition.extend(ids)
            assert sorted(partition) == list(range(11, 17)), partition
        assert fetch(cur, "SELECT status FROM coupon_issue WHERE account_id=7 AND issue_id=11") == ((0,),)
        ids, total, cursor = wallet(cur, before, "available", limit=2)
        assert (ids, total) == ([16, 12], 3)
        assert wallet(cur, before, "available", after=cursor, limit=2)[:2] == ([11], 3)
        assert wallet(cur, at, "available", after=cursor, limit=2)[:2] == ([], 2)
        print("projected #11: available -> expired -> expired, stored status=0; ties: [16, 12] -> [11]")

        # Same cutoff alone cannot freeze changes to status. Use a second actual connection.
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("START TRANSACTION READ ONLY")
        assert wallet(cur, at, "available")[:2] == ([16, 12], 2)
        with closing(pymysql.connect(**cfg)) as writer, writer.cursor() as wc:
            wc.execute("USE coupon_wallet")
            assert wc.execute("UPDATE coupon_issue SET status=1 WHERE account_id=7 AND issue_id=12") == 1
        assert wallet(cur, at, "available")[:2] == ([16, 12], 2)
        db.commit()
        assert wallet(cur, at, "available")[:2] == ([16], 1)
        assert wallet(cur, at, "history")[:2] == ([13, 12, 11], 3)
        print("same cutoff + same snapshot: [16, 12]; new snapshot: [16]; used #12 moved to history")

        # Separate read-only guard: the cutoff comes from the database, not the old display time.
        # Set a past expiry relative to DB UTC itself to avoid relying on the runner's wall clock/date.
        [[live]] = fetch(cur, "SELECT UTC_TIMESTAMP(6)")
        cur.execute("""UPDATE coupon_issue SET expires_at=%s
                       WHERE account_id=7 AND issue_id=11""", (live-timedelta(seconds=1),))
        assert wallet(cur, live-timedelta(seconds=5), "available", limit=6)[0].count(11) == 1
        assert fetch(cur, """SELECT issue_id FROM coupon_issue
            WHERE account_id=7 AND issue_id=11 AND status=0
              AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))""") == ()
        print("old wallet preview still shows #11; live DB-time eligibility guard rejects it (no redemption)")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
