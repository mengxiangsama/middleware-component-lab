"""Out-of-order consent and coupon issuance against a real loopback MySQL."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from check import balances, claim, race
from consent_events import event_snapshot, receive
from verify import interrupt, main, tx
from verify_audience import dispatch, request, seed, select_members, withdraw
from verify_consent import consent, freeze, send


def seed_events(cur):
    seed(cur)
    cur.execute("INSERT INTO campaign VALUES(7,4,4,1,0,3),(7,5,1,1,0,3)")
    cur.executemany("""INSERT INTO campaign_audience
                       (tenant,campaign_id,member_id,returning_user,consented,refunded,test_user,blocked)
                       VALUES(7,%s,%s,1,0,0,0,0)""",
                    [(4, member) for member in range(12, 19)] + [(5, 12)])


def guard_inputs(conn, cur):
    for args in [(4, 12, 0, 1), (4, 12, True, 1), (4, 12, 2**64, 1),
                 (4, 12, 1, "1"), (4, 12, 1, False), (4, 100, 1, 1), (1, 12, 1, 1)]:
        try:
            with tx(conn):
                receive(cur, *args)
        except ValueError:
            continue
        raise AssertionError(args)
    for operation in (lambda: consent(cur, 4, 12, 1), lambda: withdraw(cur, 4, 12)):
        try:
            with tx(conn):
                operation()
        except ValueError:
            continue
        raise AssertionError("legacy writer accepted event campaign")
    try:
        receive(cur, 4, 12, 1, 1)
    except ValueError as error:
        assert "transaction" in str(error)
    else:
        raise AssertionError("autocommit")
    cur.execute("SELECT COUNT(*) FROM consent_event")
    assert cur.fetchone() == (0,)


def exercise(cfg, data):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as obs:
        obs.execute("SELECT VERSION(),@@transaction_isolation,@@datadir,@@bind_address")
        version, isolation, directory, address = obs.fetchone()
        assert (version, isolation, Path(directory), address) == (
            "8.0.46", "REPEATABLE-READ", data, "127.0.0.1")
        obs.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert obs.fetchone()[1]
        seed_events(obs)
        scoped = cfg | {"database": "coupon_targeted"}
        with closing(pymysql.connect(**scoped)) as conn, conn.cursor() as cur:
            guard_inputs(conn, cur)
            assert freeze(conn, 4, 20, policy=3) == ()
            with tx(conn):
                assert send(cur, 18, 20) == ("consent_missing", None)
                for member in range(12, 18):
                    assert receive(cur, 4, member, 1, 1) == ("stored", "eligible", 1)
                assert receive(cur, 5, 12, 1, 0) == ("stored", "ineligible", None)
                assert send(cur, 12, 20) == ("not_selected", None)
            assert freeze(conn, 4, 21, policy=3) == tuple(range(12, 18))
            assert dispatch(conn, 4, 12) == ("batch_required", None)
            try:
                send(cur, 12, 21)
            except ValueError as error:
                assert "transaction" in str(error)
            else:
                raise AssertionError("claim accepted autocommit")
            try:
                with tx(conn):
                    cur.execute("UPDATE campaign_audience SET consented=1 WHERE campaign_id=4 AND member_id=12")
                    send(cur, 12, 21)
            except ValueError as error:
                assert "mixed sources" in str(error)
            else:
                raise AssertionError("local consent used in event campaign")
            assert balances(obs, 4) == (0, (), 0)
            print("PASS missing consent, legacy writes, no batch, mixed consent and autocommit blocked")

            def stale_reader(c):
                # This nonlocking read still sees just event 1 during the wait.
                assert 12 in select_members(event_snapshot(c, 4))
                return send(c, 12, 21)

            first, stopped = race(scoped, obs, lambda c: receive(c, 4, 12, 3, 1), stale_reader)
            assert first == ("stored", "consent_gap", None) and stopped == ("consent_gap", None)
            assert freeze(conn, 4, 22, policy=3) == (13, 14, 15, 16, 17)
            with tx(conn):
                assert receive(cur, 4, 12, 3, 1) == ("replay", "consent_gap", None)
            with closing(pymysql.connect(**scoped)) as lost, lost.cursor() as c:
                lost.begin()
                assert receive(c, 4, 12, 2, 0) == ("stored", "eligible", 3)
                # Close before COMMIT. A new connection must still observe the gap.
            with tx(conn):
                assert send(cur, 12, 21) == ("consent_gap", None)
            print("PASS events 1,3: old snapshot waited, gap blocked claim and shortlist; disconnect kept gap")

            filled, old = race(scoped, obs, lambda c: receive(c, 4, 12, 2, 0),
                               lambda c: send(c, 12, 21))
            assert filled == ("stored", "eligible", 3) and old == ("stale_consent", None)
            with tx(conn):
                assert receive(cur, 4, 12, 2, 0) == ("replay", "eligible", 3)
                assert send(cur, 12, 22) == ("not_selected", None)
                assert receive(cur, 4, 13, 2, 0) == ("stored", "ineligible", None)
                assert receive(cur, 4, 13, 1, 1) == ("replay", "ineligible", None)
                assert send(cur, 13, 21) == ("ineligible", None)
            assert balances(obs, 4) == (0, (), 0)
            print("PASS late withdrawal 2: epoch 1 -> 3, batch 21 stale, batch 22 excluded; replay 1 cannot reopen")

            # Conflict is a committed business outcome, including when a gap also exists.
            conflict, repeated = race(scoped, obs, lambda c: receive(c, 4, 14, 1, 0),
                                      lambda c: receive(c, 4, 14, 1, 1))
            assert conflict == ("stored", "consent_conflict", None)
            assert repeated == ("replay", "consent_conflict", None)
            with tx(conn):
                assert receive(cur, 4, 15, 3, 1)[1] == "consent_gap"
                assert receive(cur, 4, 15, 3, 0)[1] == "consent_conflict"
            with tx(admin):
                assert receive(obs, 4, 15, 2, 1)[1] == "consent_conflict"
                for member in (14, 15):
                    assert send(obs, member, 21) == ("consent_conflict", None)
            for sql in ("DELETE FROM consent_event", "UPDATE consent_event SET allowed=0"):
                try:
                    obs.execute(sql + " WHERE campaign_id=4 AND member_id=14 AND allowed=1")
                except pymysql.MySQLError as error:
                    assert error.args[0] == 1644
                else:
                    raise AssertionError("event history changed")
            obs.execute("""SELECT event_seq, allowed FROM consent_event
                           WHERE tenant=7 AND campaign_id=4 AND member_id=14 ORDER BY allowed""")
            assert obs.fetchall() == ((1, 0), (1, 1))
            assert balances(obs, 4) == (0, (), 0)
            print("PASS conflicting applied/pending values retained; fill, UPDATE and DELETE cannot clear them")

            issued, revoked = race(scoped, obs, lambda c: send(c, 16, 21),
                                   lambda c: receive(c, 4, 16, 2, 0))
            assert issued[0] == "issued" and revoked == ("stored", "ineligible", None)
            with tx(conn):
                assert send(cur, 16, 21) == ("replay", issued[1])
                assert claim(cur, 4, 16, b"fresh", batch=21) == ("ineligible", None)
                assert receive(cur, 4, 17, 3, 1)[1] == "consent_gap"
                assert receive(cur, 4, 17, 2, 1) == ("stored", "eligible", 1)
            _, kept = race(scoped, obs, lambda c: receive(c, 4, 17, 4, 0),
                           lambda c: send(c, 17, 21), rollback=True)
            assert kept[0] == "issued"
            print("PASS issue before revoke kept receipt; no transition or rolled-back withdrawal kept epoch 1")

            assert freeze(conn, 4, 23, policy=3) == (12, 17)
            with tx(conn):
                assert receive(cur, 4, 12, 4, 1) == ("stored", "eligible", 3)
                cur.execute("UPDATE campaign_audience SET refunded=1 WHERE campaign_id=4 AND member_id=12")
                assert send(cur, 12, 23) == ("ineligible", None)
                cur.execute("UPDATE campaign_audience SET refunded=0 WHERE campaign_id=4 AND member_id=12")
            first, replay = race(scoped, obs, lambda c: send(c, 12, 23), lambda c: send(c, 12, 23))
            assert first[0] == "issued" and replay == ("replay", first[1])
            with tx(conn):
                assert receive(cur, 4, 12, 6, 0)[1] == "consent_gap"
                assert send(cur, 12, 21) == ("replay", first[1])
                assert receive(cur, 4, 12, 4, 0)[1] == "consent_conflict"
                assert send(cur, 12, 23) == ("replay", first[1])
                assert claim(cur, 4, 13, request(12), batch=21) == ("conflict", None)
            obs.execute("""SELECT e.member_id,e.source_batch,c.consent_version
                           FROM entitlement e JOIN audience_candidate c
                           ON (c.tenant,c.campaign_id,c.member_id,c.batch_id)=
                              (e.tenant,e.campaign_id,e.member_id,e.source_batch)
                           WHERE e.tenant=7 AND e.campaign_id=4 ORDER BY e.member_id""")
            actual = obs.fetchall()
            assert actual == ((12, 23, 3), (16, 21, 1), (17, 21, 1))
            assert balances(obs, 4) == (3, ((12, 1), (16, 1), (17, 1)), 3)
            print("PASS member/batch/epoch", actual, "issued=3 coupons=3; replay survived new gap and conflict")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
