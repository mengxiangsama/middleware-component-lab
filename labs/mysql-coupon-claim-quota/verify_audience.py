"""Targeted coupons: a batch is a shortlist, the MySQL transaction decides each grant."""
from contextlib import closing
import os
from pathlib import Path
import signal
import subprocess
import sys

import pymysql

from check import balances, claim, race
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
HIGH = 2**63
MAX_ID = 2**64 - 1
COLLISION = 2**32 + 12
OK = (1, 1, 0, 0, 0)


def snapshot(cur, campaign, policy):
    # One row per member in a single consistent read. No locks held during Java work.
    cur.execute("""SELECT member_id, returning_user, consented, refunded, test_user, blocked, consent_version
                   FROM campaign_audience JOIN campaign USING (tenant, campaign_id)
                   WHERE tenant=7 AND campaign_id=%s AND targeted=%s""", (campaign, policy))
    return cur.fetchall()


def shortlist(cur, campaign):
    return select_members(snapshot(cur, campaign, 1))


def select_members(rows):
    payload = "".join("\t".join(map(str, row[:6])) + "\n" for row in rows)
    result = subprocess.run(
        ["java", "-Djava.awt.headless=true", "-cp", os.environ["AUDIENCE_CP"],
         "io.github.middlewarelab.roaringaudience.ReturnAudience"],
        input=payload, text=True, capture_output=True, check=True, timeout=15)
    ids = tuple(int(item) for item in result.stdout.splitlines())
    if ids != tuple(sorted(set(ids))) or not set(ids).issubset(row[0] for row in rows):
        raise ValueError("invalid candidate list")
    return ids


def request(member):
    # The example grants once per campaign/member, even after resuming a different batch.
    return f"return:{member}".encode("ascii")


def withdraw(cur, campaign, member):
    cur.execute("""SELECT 1 FROM campaign WHERE tenant=7 AND campaign_id=%s
                   AND targeted IN (1,2) FOR UPDATE""", (campaign,))
    if not cur.fetchone():
        raise ValueError("unknown campaign")
    cur.execute("""UPDATE campaign_audience SET consented=0
                   WHERE tenant=7 AND campaign_id=%s AND member_id=%s""", (campaign, member))
    return cur.rowcount


def dispatch(conn, campaign, member):
    conn.begin()
    try:
        with conn.cursor() as cur:
            result = claim(cur, campaign, member, request(member), require_targeted=True)
        conn.commit()
        return result
    except BaseException:
        conn.rollback()
        raise


def receipts(cur, campaign):
    cur.execute("""SELECT member_id, request_id, coupon_id FROM entitlement
                   WHERE tenant=7 AND campaign_id=%s ORDER BY member_id""", (campaign,))
    return cur.fetchall()


def seed(cur):
    cur.execute("CREATE DATABASE coupon_targeted")
    cur.execute("USE coupon_targeted")
    for sql in (HERE / "schema.sql").read_text().split(";"):
        if sql.strip():
            cur.execute(sql)
    cur.execute("INSERT INTO campaign VALUES (7,1,2,1,0,1),(7,2,1,1,0,1),(7,3,1,1,0,0),(8,1,2,1,0,1)")
    cur.executemany("""INSERT INTO campaign_audience
                       (tenant,campaign_id,member_id,returning_user,consented,refunded,test_user,blocked)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", [
        (7, 1, 12, *OK), (7, 1, HIGH, *OK), (7, 1, MAX_ID, *OK), (7, 1, 99, *OK),
        (7, 1, COLLISION, 1, 1, 1, 0, 0),  # low 32 bits are 12
        (7, 1, 13, 1, 0, 0, 0, 0), (7, 1, 14, 0, 1, 0, 0, 0),
        (7, 1, 15, 1, 1, 0, 1, 0), (7, 1, 16, 1, 1, 0, 0, 1),
        (7, 2, 17, *OK), (7, 3, 12, *OK), (8, 1, 18, *OK), (8, 1, COLLISION, *OK),
    ])


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as observer:
        observer.execute("SELECT VERSION(), @@transaction_isolation")
        assert observer.fetchone() == ("8.0.46", "REPEATABLE-READ")
        observer.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert observer.fetchone()[1]
        seed(observer)
        scoped = cfg | {"database": "coupon_targeted"}
        candidates = shortlist(observer, 1)
        assert candidates == (12, 99, HIGH, MAX_ID)
        assert shortlist(observer, 2) == (17,)
        assert shortlist(observer, 3) == ()
        print("PASS MySQL 8.0.46 TLS -> RoaringBitmap 1.6.29 candidates", candidates)

        with closing(pymysql.connect(**scoped)) as conn:
            status, _ = dispatch(conn, 3, 12)
            assert status == "not_targeted" and balances(observer, 3) == (0, (), 0)
            print("PASS ordinary campaign:", status, balances(observer, 3))
            for outsider in (COLLISION, 13, 14, 15, 16, 17, 18):
                assert dispatch(conn, 1, outsider) == ("ineligible", None)
            for invalid in (0, True, float(HIGH), MAX_ID + 1, "12"):
                try:
                    dispatch(conn, 1, invalid)
                except ValueError:
                    pass
                else:
                    raise AssertionError("invalid member identity accepted")
            assert balances(observer, 1) == (0, (), 0)
            print("PASS no consent, not returning, refund, test, blocked, other campaign/tenant: zero issued")

            # Pin an earlier read view while withdrawal is still uncommitted, then wait on the campaign.
            def delayed(cur):
                cur.execute("SELECT consented FROM campaign_audience WHERE tenant=7 AND campaign_id=1 AND member_id=12")
                assert cur.fetchone() == (1,)
                return claim(cur, 1, candidates[0], request(candidates[0]))

            changed, skipped = race(scoped, observer, lambda c: withdraw(c, 1, 12), delayed)
            assert changed == 1 and skipped == ("ineligible", None)
            assert balances(observer, 1) == (0, (), 0)
            print("PASS withdrawal committed: old snapshot saw consent=1, locking read refused, counts=0/0")

            # The maximum unsigned ID is eligible when the competing withdrawal rolls back.
            first = candidates[-1]
            changed, issued = race(scoped, observer, lambda c: withdraw(c, 1, first),
                                   lambda c: claim(c, 1, first, request(first)), rollback=True)
            assert changed == 1 and issued[0] == "issued"
            assert dispatch(conn, 1, first) == ("replay", issued[1])
            with conn.cursor() as cur:
                conn.begin()
                # The ordinary entry point must also observe targeted restrictions.
                assert claim(cur, 1, 12, b"manual") == ("ineligible", None)
                conn.commit()
            assert balances(observer, 1) == (1, ((MAX_ID, 1),), 1)
            print("PASS withdrawal rolled back: uint64 max issued and replayed once")

            # The second grant never committed. Reconnect with the same request after interruption.
            second = candidates[-2]
            with closing(pymysql.connect(**scoped)) as lost, lost.cursor() as cur:
                lost.begin()
                assert claim(cur, 1, second, request(second))[0] == "issued"
            assert balances(observer, 1) == (1, ((MAX_ID, 1),), 1)
            done, removed = race(scoped, observer, lambda c: claim(c, 1, second, request(second)),
                                 lambda c: withdraw(c, 1, second))
            assert done[0] == "issued" and removed == 1
            assert dispatch(conn, 1, candidates[1]) == ("sold_out", None)
            assert dispatch(conn, 1, second) == ("replay", done[1])
            with conn.cursor() as cur:
                conn.begin()
                assert claim(cur, 1, second, b"again") == ("ineligible", None)
                assert claim(cur, 1, first, b"another") == ("member_limit", None)
                assert claim(cur, 1, first, request(second)) == ("conflict", None)
                conn.commit()
            print("PASS disconnect before commit rolled back; grant before withdrawal kept original receipt only")

        remaining = shortlist(observer, 1)
        assert remaining == (99, MAX_ID)
        assert second not in remaining
        assert receipts(observer, 1) == (
            (HIGH, request(HIGH), done[1]), (MAX_ID, request(MAX_ID), issued[1]))
        assert balances(observer, 1) == (2, ((HIGH, 1), (MAX_ID, 1)), 2)
        observer.execute("SELECT SUM(issued_count) FROM campaign WHERE tenant<>7 OR campaign_id<>1")
        assert observer.fetchone()[0] == 0
        print("PASS refreshed candidates", remaining, "issued members", (HIGH, MAX_ID), "counts=2/2")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
