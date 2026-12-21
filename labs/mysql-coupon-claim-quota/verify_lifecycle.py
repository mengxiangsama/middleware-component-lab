"""One campaign identity retains quota and successful requests across close/reopen."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from check import HERE, balances, claim, race
from consent_events import require_transaction
from verify import interrupt, main

SCOPE = (7, 1)


def lock(cur):
    require_transaction(cur)
    cur.execute("""SELECT revision, accepting, issued_count, issue_limit, targeted
                   FROM campaign WHERE tenant=%s AND campaign_id=%s FOR UPDATE""", SCOPE)
    row = cur.fetchone()
    if not row or row[4]:
        raise ValueError("example requires an ordinary campaign")
    return row[:4]


def change_campaign(cur, expected, accepting, *, new_limit=None):
    rev, opened, issued, supply = lock(cur)
    if rev != expected:
        return "stale"
    if opened == accepting:
        return "unchanged"
    limit = supply if new_limit is None else new_limit
    if limit < max(1, issued):
        return "below_issued"
    cur.execute("""UPDATE campaign SET revision=revision+1, accepting=%s, issue_limit=%s
                   WHERE tenant=%s AND campaign_id=%s""", (accepting, limit, *SCOPE))
    return "changed"


def request_coupon(cur, member, request, page_revision):
    rev, opened, _, _ = lock(cur)
    cur.execute("""SELECT coupon_id,member_id FROM entitlement
                  WHERE tenant=%s AND campaign_id=%s AND request_id=%s FOR UPDATE""",
                (*SCOPE, request))
    old = cur.fetchone()
    if old:
        return ("replay", old[0]) if old[1] == member else ("conflict", None)
    if not opened:
        return "closed", None
    if rev != page_revision:
        return "stale_page", None
    # Reuse the same locked campaign; assert both operations run in this transaction.
    return claim(cur, SCOPE[1], member, request)


def call(conn, fn):
    conn.begin()
    try:
        with conn.cursor() as cur:
            result = fn(cur)
        conn.commit()
        return result
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as root, root.cursor() as obs:
        obs.execute("SELECT VERSION()")
        assert obs.fetchone() == ("8.0.46",)
        obs.execute("CREATE DATABASE coupon_reopen")
        root.select_db("coupon_reopen")
        for stmt in (HERE / "schema.sql").read_text().split(";"):
            if stmt.strip():
                obs.execute(stmt)
        obs.execute("""ALTER TABLE campaign ADD COLUMN revision BIGINT UNSIGNED NOT NULL DEFAULT 1,
                       ADD COLUMN accepting TINYINT NOT NULL DEFAULT 1 CHECK (accepting IN (0,1))""")
        obs.execute("""INSERT INTO campaign (tenant,campaign_id,issue_limit,member_limit,targeted)
                       VALUES (7,1,3,1,0)""")
        scoped = dict(cfg, database="coupon_reopen")
        with closing(pymysql.connect(**scoped)) as api:
            first = call(api, lambda cur: request_coupon(cur, 101, b"original", 1))
            assert first[0] == "issued"
            close, blocked = race(scoped, obs, lambda cur: change_campaign(cur, 1, 0),
                                  lambda cur: request_coupon(cur, 102, b"second", 1))
            assert (close, blocked) == ("changed", ("closed", None))
            assert balances(obs, 1) == (1, ((101,1),), 1)
            assert call(api, lambda cur: request_coupon(cur, 101, b"original", 1)) == ("replay", first[1])
            assert call(api, lambda cur: request_coupon(cur, 999, b"original", 1)) == ("conflict", None)
            assert call(api, lambda cur: change_campaign(cur, 2, 1)) == "changed"
            assert call(api, lambda cur: change_campaign(cur, 1, 0)) == "stale"
            assert call(api, lambda cur: request_coupon(cur, 102, b"second", 1)) == ("stale_page", None)
            assert call(api, lambda cur: request_coupon(cur, 101, b"another", 3)) == ("member_limit", None)
            # A stop that rolls back must not hide still-available quota from the waiting claimant.
            close, second = race(scoped, obs, lambda cur: change_campaign(cur, 3, 0),
                                 lambda cur: request_coupon(cur, 102, b"second", 3), rollback=True)
            assert close == "changed" and second[0] == "issued"
            assert balances(obs, 1) == (2, ((101,1),(102,1)), 2)
            assert call(api, lambda cur: change_campaign(cur, 3, 0)) == "changed"
            assert call(api, lambda cur: change_campaign(cur, 4, 1, new_limit=1)) == "below_issued"
            assert call(api, lambda cur: change_campaign(cur, 4, 1, new_limit=3)) == "changed"
            third, denied = race(scoped, obs, lambda cur: request_coupon(cur, 103, b"last-a", 5),
                                 lambda cur: request_coupon(cur, 104, b"last-b", 5))
            assert third[0] == "issued" and denied == ("sold_out", None)
            assert balances(obs, 1) == (3, ((101,1),(102,1),(103,1)), 3)
            assert call(api, lambda cur: request_coupon(cur, 101, b"original", 1)) == ("replay", first[1])
            obs.execute("SELECT revision,accepting,issue_limit,issued_count FROM campaign")
            assert obs.fetchone() == (5,1,3,3)
            print("MySQL 8.0.46: committed stop blocks waiting new claim; rollback leaves it open")
            print("old page and stale operator revision refused; original request replays original coupon")
            print("reopen preserves per-member and campaign counts; 2 already issued; 1 remaining; final ledger 3/3")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
