"""A contiguous inbox can still lack the final revocation. Use an independent head."""
from contextlib import closing
from pathlib import Path
import signal
import sys
import time

import pymysql

from check import balances, claim, race
from consent_events import confirm_head, db_ms, event_snapshot, receive
from verify import interrupt, main, tx
from verify_audience import request, select_members
from verify_consent import freeze, send
from verify_events import seed_events


def grant(cur, member, batch, key=None):
    return claim(cur, 6, member, key or request(member), require_targeted=True, batch=batch)


def test_conflicts(conn, cur, t):
    with tx(conn):
        for m in (14, 15, 16, 18):
            receive(cur, 6, m, 1, 1)
        # A delayed middle observation exposes a regression even though the latest is unchanged.
        confirm_head(cur, 6, 14, t, 1)
        confirm_head(cur, 6, 14, t + 2, 3)
        assert confirm_head(cur, 6, 14, t + 1, 4)[1] == "head_conflict"
        confirm_head(cur, 6, 15, t, 1)
        assert confirm_head(cur, 6, 15, t, 2)[1] == "head_conflict"
        for m in (14, 15):
            assert confirm_head(cur, 6, m, t + 3, 5)[1] == "head_conflict"
        assert confirm_head(cur, 6, 16, t + 120000, 1)[1] == "head_future"
        receive(cur, 6, 18, 3, 1)
        assert confirm_head(cur, 6, 18, t, 3)[1] == "consent_gap"
        assert receive(cur, 6, 18, 3, 0)[1] == "consent_conflict"
    for sql in ("UPDATE consent_head SET head_seq=9 WHERE member_id=14",
                "DELETE FROM consent_head WHERE member_id=14",
                "UPDATE consent_grant_check SET checked_ms=checked_ms+1",
                "DELETE FROM consent_grant_check"):
        try:
            with tx(conn):
                cur.execute(sql)
        except pymysql.MySQLError as exc:
            assert exc.args[0] == 1644
        else:
            raise AssertionError(sql)
    print("PASS mismatched coupon evidence and edits blocked")
    print("PASS late regression, same-time conflict, future head, gap and conflicting events excluded")


def test_expiry(conn, cur, scoped, obs):
    with tx(conn):
        receive(cur, 6, 17, 1, 1)
        observed = db_ms(cur) - 57000
        assert confirm_head(cur, 6, 17, observed, 1)[1] == "eligible"
    assert freeze(conn, 6, 25, policy=4) == (17,)

    def hold_candidate(c):
        c.execute("""SELECT member_id FROM audience_candidate WHERE tenant=7 AND campaign_id=6
                     AND member_id=17 AND batch_id=25 FOR UPDATE""")
        assert c.fetchone() == (17,)

    def wait_for_expiry():
        end = observed + 60000
        assert db_ms(obs) < end
        while db_ms(obs) < end:
            time.sleep(.025)

    _, blocked = race(scoped, obs, hold_candidate, lambda c: grant(c, 17, 25),
                      after_wait=wait_for_expiry)
    assert blocked == ("head_expired", None)
    with tx(conn):
        assert confirm_head(cur, 6, 17, observed, 1) == ("replay", "head_expired", None)
    assert freeze(conn, 6, 26, policy=4) == ()
    with tx(conn):
        assert confirm_head(cur, 6, 17, db_ms(cur), 1)[1:] == ("eligible", 1)
    with closing(pymysql.connect(**scoped)) as lost, lost.cursor() as c:
        lost.begin()
        assert grant(c, 17, 25)[0] == "issued"
        c.execute("SELECT COUNT(*) FROM consent_grant_check WHERE member_id=17")
        assert c.fetchone() == (1,)
        # Disconnect before commit. Both the grant and its evidence must disappear.
    print("PASS candidate lock crossed expiry; replay did not renew; fresh observation allowed retry")


def exercise(cfg, data):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as obs:
        obs.execute("SELECT VERSION(),@@transaction_isolation,@@datadir,@@bind_address")
        version, isolation, directory, address = obs.fetchone()
        assert (version, isolation, Path(directory), address) == (
            "8.0.46", "REPEATABLE-READ", data, "127.0.0.1")
        obs.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert obs.fetchone()[1]
        seed_events(obs)
        obs.execute("INSERT INTO campaign VALUES(7,6,8,1,0,4),(7,7,2,1,0,4)")
        obs.executemany("""INSERT INTO campaign_audience
                           (tenant,campaign_id,member_id,returning_user,consented,refunded,test_user,blocked)
                           VALUES(7,%s,%s,1,0,0,0,0)""",
                        [(6, m) for m in range(12, 19)] + [(7, 12)])
        scoped = cfg | {"database": "coupon_targeted"}
        with closing(pymysql.connect(**scoped)) as conn, conn.cursor() as cur:
            t = db_ms(cur) - 12000
            with tx(conn):
                receive(cur, 4, 12, 1, 1)
                confirm_head(cur, 7, 12, t, 1)
                assert receive(cur, 6, 12, 1, 1)[1] == "head_missing"
            assert freeze(conn, 4, 20, policy=3) == (12,)
            with tx(conn):
                control = send(cur, 12, 20)
                assert control[0] == "issued"
            assert freeze(conn, 6, 20, policy=4) == ()
            with tx(conn):
                assert confirm_head(cur, 6, 12, t, 1) == ("stored", "eligible", 1)
            try:
                with tx(conn):
                    # A real coupon and a real observation from different campaigns cannot be joined.
                    cur.execute("INSERT INTO consent_grant_check VALUES (%s,7,6,12,%s,1,%s)",
                                (control[1], t, t))
            except pymysql.IntegrityError as exc:
                assert exc.args[0] == 1452
            else:
                raise AssertionError("cross-campaign evidence")
            assert freeze(conn, 6, 21, policy=4) == (12,)
            print("PASS contiguous event 1 alone issued under policy 3; policy 4 required its own head")

            def stale_reader(c):
                assert 12 in select_members(event_snapshot(c, 6, 4))
                return grant(c, 12, 21)

            result = race(scoped, obs, lambda c: confirm_head(c, 6, 12, t + 1, 2), stale_reader)
            assert result == (("stored", "consent_tail", None), ("consent_tail", None))
            assert freeze(conn, 6, 22, policy=4) == ()
            with tx(conn):
                assert receive(cur, 6, 12, 2, 0)[1] == "ineligible"
                assert receive(cur, 6, 12, 3, 1)[1] == "head_behind"
                assert confirm_head(cur, 6, 12, t + 2, 3)[1:] == ("eligible", 3)
                assert grant(cur, 12, 21)[0] == "stale_consent"
                assert grant(cur, 12, 22)[0] == "not_selected"
                assert grant(cur, 12, None)[0] == "batch_required"
            assert balances(obs, 6) == (0, (), 0)
            print("PASS head 2 blocked stale reader and batch 22; revoke 2 then grant 3 invalidated batch 21")
            assert freeze(conn, 6, 23, policy=4) == (12,)
            first, second = race(scoped, obs, lambda c: grant(c, 12, 23), lambda c: grant(c, 12, 23))
            assert first[0] == "issued" and second == ("replay", first[1])
            with tx(conn):
                confirm_head(cur, 6, 12, t + 3, 4)
                assert grant(cur, 12, 23) == second
                assert grant(cur, 12, 23, b"another")[0] == "consent_tail"
                receive(cur, 6, 13, 1, 1)
                confirm_head(cur, 6, 13, t, 1)
            assert freeze(conn, 6, 24, policy=4) == (13,)
            with tx(conn):
                receive(cur, 6, 13, 2, 1)
                assert confirm_head(cur, 6, 13, t + 1, 2)[1:] == ("eligible", 1)
            # Both feeds can be late. An earlier issuer can still commit with fresh local evidence.
            issued, later = race(scoped, obs, lambda c: grant(c, 13, 24),
                                 lambda c: confirm_head(c, 6, 13, t + 2, 3))
            assert issued[0] == "issued" and later[1] == "consent_tail"
            with tx(conn):
                assert grant(cur, 13, 24) == ("replay", issued[1])
                assert grant(cur, 13, 24, b"retry")[0] == "consent_tail"
            print("PASS concurrent retry returned one coupon; grant before head advance kept its receipt")
            test_conflicts(conn, cur, t)
            test_expiry(conn, cur, scoped, obs)
            obs.execute("""SELECT e.member_id,e.source_batch,a.consent_version,h.head_seq
                           FROM entitlement e JOIN consent_grant_check h
                             USING(coupon_id,tenant,campaign_id,member_id)
                           JOIN audience_candidate a ON (a.tenant,a.campaign_id,a.member_id,a.batch_id)=
                               (e.tenant,e.campaign_id,e.member_id,e.source_batch)
                           WHERE e.tenant=7 AND e.campaign_id=6
                             AND h.checked_ms-h.observed_ms<60000 ORDER BY e.member_id""")
            actual = obs.fetchall()
            assert actual == ((12, 23, 3, 3), (13, 24, 1, 2))
            assert balances(obs, 6) == (2, ((12, 1), (13, 1)), 2)
            obs.execute("SELECT COUNT(*) FROM consent_grant_check")
            assert obs.fetchone() == (2,)
            print("PASS member/batch/epoch/head", actual, "issued=2 coupons=2 checks=2 after disconnect")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
