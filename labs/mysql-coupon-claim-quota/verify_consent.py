"""Compare current consent with consent pinned to a durable RoaringBitmap batch."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from check import balances, claim, race
from consent_events import event_snapshot
from verify import interrupt, main, tx
from verify_audience import MAX_ID, dispatch, request, seed, select_members, snapshot


def freeze(conn, campaign, batch, *, after_read=None, policy=2):
    if type(policy) is not int or policy not in (2, 3, 4):
        raise ValueError("consent-pinned campaign required")
    if type(batch) is not int or not 0 < batch < 2**64:
        raise ValueError("positive integer batch ID required")
    # One SELECT binds all flags and versions before sending the flags to Java.
    with conn.cursor() as cur:
        rows = event_snapshot(cur, campaign, policy) if policy in (3, 4) else snapshot(cur, campaign, 2)
    if after_read:
        after_read()
    ids = select_members(rows)
    versions = {row[0]: row[6] for row in rows}
    with tx(conn), conn.cursor() as cur:
        cur.execute("SELECT targeted FROM campaign WHERE tenant=7 AND campaign_id=%s FOR UPDATE",
                    (campaign,))
        if cur.fetchone() != (policy,):
            raise ValueError("consent-pinned campaign required")
        # Reserve even an empty batch. Reusing its ID cannot refresh its candidates.
        cur.execute("INSERT INTO audience_batch VALUES(7,%s,%s)", (campaign, batch))
        if ids:
            cur.executemany("INSERT INTO audience_candidate VALUES(7,%s,%s,%s,%s)",
                            [(campaign, batch, member, versions[member]) for member in ids])
    return ids


def consent(cur, campaign, member, enabled):
    cur.execute("""SELECT 1 FROM campaign WHERE tenant=7 AND campaign_id=%s
                   AND targeted IN (1,2) FOR UPDATE""", (campaign,))
    if not cur.fetchone():
        raise ValueError("unknown campaign")
    cur.execute("""UPDATE campaign_audience SET consented=%s
                   WHERE tenant=7 AND campaign_id=%s AND member_id=%s""",
                (enabled, campaign, member))
    return cur.rowcount


def send(cur, member, batch):
    return claim(cur, 4, member, request(member), require_targeted=True, batch=batch)


def exercise(cfg, data):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as obs:
        obs.execute("SELECT VERSION(),@@transaction_isolation,@@datadir,@@bind_address")
        version, isolation, directory, address = obs.fetchone()
        assert (version, isolation, Path(directory), address) == (
            "8.0.46", "REPEATABLE-READ", data, "127.0.0.1")
        obs.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert obs.fetchone()[1]
        seed(obs)
        obs.execute("INSERT INTO campaign VALUES (7,4,2,1,0,2),(7,5,1,1,0,2)")
        obs.execute("""INSERT INTO campaign_audience
                       (tenant,campaign_id,member_id,returning_user,consented,refunded,test_user,blocked)
                       VALUES (7,4,12,1,1,0,0,0),(7,4,%s,1,1,0,0,0),
                              (7,4,99,1,0,0,0,0),(7,5,12,1,1,0,0,0)""", (MAX_ID,))
        scoped = cfg | {"database": "coupon_targeted"}
        with closing(pymysql.connect(**scoped)) as conn, conn.cursor() as cur:
            def renew(campaign):
                for enabled in (0, 1):
                    with tx(admin):
                        assert consent(obs, campaign, 12, enabled) == 1

            assert 12 in select_members(snapshot(cur, 1, 1))
            renew(1)
            assert dispatch(conn, 1, 12)[0] == "issued"
            assert balances(obs, 1) == (1, ((12, 1),), 1)
            print("PASS current eligibility: old list issued after 1 -> 0 -> 1")

            assert freeze(conn, 4, 10, after_read=lambda: renew(4)) == (12, MAX_ID)
            obs.execute("""SELECT a.consent_version,c.consent_version FROM campaign_audience a
                           JOIN audience_candidate c USING(tenant,campaign_id,member_id)
                           WHERE tenant=7 AND campaign_id=4 AND batch_id=10 AND member_id=12""")
            assert obs.fetchone() == (3, 1)
            try:
                freeze(conn, 4, 10)
            except pymysql.IntegrityError as exc:
                assert exc.args[0] == 1062
            else:
                raise AssertionError("reused batch replaced")
            with tx(conn):
                assert consent(cur, 5, 12, 0) == 1
            assert freeze(conn, 5, 9) == ()
            with tx(conn):
                assert consent(cur, 5, 12, 1) == 1
                assert claim(cur, 5, 12, request(12), batch=9) == ("not_selected", None)
            assert freeze(conn, 5, 11) == (12,)
            assert balances(obs, 5) == (0, (), 0)
            with tx(conn):
                assert send(cur, 12, 10) == ("stale_consent", None)
                assert claim(cur, 4, 12, b"manual") == ("batch_required", None)
                assert send(cur, 12, 11) == ("not_selected", None)
                assert claim(cur, 1, 99, b"wrong", batch=10) == ("wrong_policy", None)
                assert consent(cur, 4, 99, 1) == 1
                assert send(cur, 99, 10) == ("not_selected", None)
            assert balances(obs, 4) == (0, (), 0)
            print("PASS frozen=1 current=3 stale_consent; reused, missing or foreign batch blocked; 0/0")

            for sql, errno in (("DELETE FROM campaign_audience", 1644),
                               ("UPDATE campaign_audience SET member_id=44", 3819)):
                try:
                    obs.execute(sql + " WHERE tenant=7 AND campaign_id=4 AND member_id=99")
                except pymysql.MySQLError as exc:
                    assert exc.args[0] == errno, exc.args[0]
                else:
                    raise AssertionError("identity reused")
            for statement, errno in (
                ("UPDATE campaign SET targeted=1 WHERE tenant=7 AND campaign_id=4", 3819),
                ("UPDATE audience_candidate SET consent_version=3 "
                 "WHERE tenant=7 AND campaign_id=4 AND batch_id=10 AND member_id=12", 1644),
                ("DELETE FROM audience_candidate "
                 "WHERE tenant=7 AND campaign_id=4 AND batch_id=10 AND member_id=12", 1644),
            ):
                try:
                    obs.execute(statement)
                except pymysql.MySQLError as exc:
                    assert exc.args[0] == errno, exc.args[0]
                else:
                    raise AssertionError("published candidate or campaign policy changed")
            with tx(conn):
                assert send(cur, 12, 10) == ("stale_consent", None)
            assert balances(obs, 4) == (0, (), 0)
            print("PASS policy downgrade and candidate rewrite/delete rejected; original batch stale")
            assert freeze(conn, 4, 12) == (12, 99, MAX_ID)
            with tx(conn):
                assert consent(cur, 4, 12, 1) == 0
                cur.execute("UPDATE campaign_audience SET refunded=1 WHERE tenant=7 AND campaign_id=4 AND member_id=99")
                assert send(cur, 99, 12) == ("ineligible", None)
            print("PASS delete and identity change rejected; current refund overrides frozen selection")

            # Only consent transitions invalidate a prior consent, not every flag change.
            conn.begin()
            try:
                cur.execute("SELECT 1 FROM campaign WHERE tenant=7 AND campaign_id=4 FOR UPDATE")
                assert cur.fetchone() == (1,)
                cur.execute("UPDATE campaign_audience SET refunded=0 WHERE tenant=7 AND campaign_id=4 AND member_id=99")
                assert send(cur, 99, 12)[0] == "issued"
            finally:
                conn.rollback()
            assert balances(obs, 4) == (0, (), 0)
            print("PASS refund flag cleared: same batch eligible again; probe rolled back")

            def delayed(c):
                c.execute("SELECT consent_version FROM campaign_audience WHERE tenant=7 AND campaign_id=4 AND member_id=12")
                assert c.fetchone() == (3,)
                return send(c, 12, 12)

            def change(c):
                assert consent(c, 4, 12, 0) == 1
                assert consent(c, 4, 12, 1) == 1

            _, denied = race(scoped, obs, change, delayed)
            assert denied == ("stale_consent", None) and balances(obs, 4) == (0, (), 0)
            obs.execute("SELECT consent_version FROM campaign_audience WHERE tenant=7 AND campaign_id=4 AND member_id=12")
            assert obs.fetchone() == (5,)
            assert freeze(conn, 4, 13) == (12, MAX_ID)
            with closing(pymysql.connect(**scoped)) as lost, lost.cursor() as c:
                lost.begin()
                assert send(c, 12, 13)[0] == "issued"
            assert balances(obs, 4) == (0, (), 0)
            print("PASS old snapshot v3 waited for v5 and refused; precommit disconnect left 0/0")

            _, won = race(scoped, obs, change, lambda c: send(c, 12, 13), rollback=True)
            assert won[0] == "issued"
            with closing(pymysql.connect(**scoped)) as retry, retry.cursor() as again, tx(retry):
                assert send(again, 12, 13) == ("replay", won[1])
            assert balances(obs, 4) == (1, ((12, 1),), 1)
            with tx(conn):
                assert consent(cur, 4, 12, 0) == 1
                assert send(cur, 12, 13) == ("replay", won[1])
                assert send(cur, 12, 10) == ("replay", won[1])
                assert claim(cur, 4, MAX_ID, request(12), batch=13) == ("conflict", None)
            obs.execute("""SELECT coupon_id,source_batch FROM entitlement
                           WHERE tenant=7 AND campaign_id=4 AND member_id=12""")
            assert obs.fetchall() == ((won[1], 13),)
            print("PASS rollback kept v5; batch 10 replay found the original coupon from batch 13")

            # A different member's unchanged consent keeps their original batch valid.
            with tx(conn):
                assert consent(cur, 4, 12, 1) == 1
            assert freeze(conn, 4, 14) == (12, MAX_ID)
            with tx(conn):
                assert send(cur, 12, 14) == ("replay", won[1])
                assert claim(cur, 4, 12, b"another", batch=14) == ("member_limit", None)
            first, repeat = race(scoped, obs, lambda c: send(c, MAX_ID, 10),
                                 lambda c: send(c, MAX_ID, 14))
            assert first[0] == "issued" and repeat == ("replay", first[1])
            obs.execute("""SELECT member_id,source_batch FROM entitlement
                           WHERE tenant=7 AND campaign_id=4 ORDER BY member_id""")
            assert obs.fetchall() == ((12, 13), (MAX_ID, 10))
            assert balances(obs, 4) == (2, ((12, 1), (MAX_ID, 1)), 2)
            print("PASS concurrent batches 10/14: uint64 max issued once; sources 12=13 max=10; 2/2")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
