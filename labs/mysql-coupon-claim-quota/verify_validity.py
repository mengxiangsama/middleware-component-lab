"""Resolve a claim's expiry once inside the existing MySQL quota transaction."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import signal
import sys
import time

import pymysql

from check import claim, balances, race
from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def issue(cur, campaign, member, request, *, fixture_time=None):
    # Caller must commit only issued/replay, and roll back any failure.
    status, cid = claim(cur, campaign, member, request)
    if status not in ("issued", "replay"):
        return status, None
    if status == "issued":
        # claim already acquired campaign FOR UPDATE. Policy publisher uses that same row first.
        cur.execute("""SELECT revision, rolling_hours, fixed_end FROM validity_policy
                       WHERE tenant=7 AND campaign_id=%s FOR SHARE""", (campaign,))
        rule = cur.fetchone()
        if not rule:
            raise ValueError("missing issue validity policy")
        rev, hours, fixed_end = rule
        # Separate statement after acquiring the lock. Fixture times are not API inputs.
        if fixture_time is None:
            cur.execute("SELECT UTC_TIMESTAMP(6)")
        else:
            cur.execute("SELECT CAST(%s AS DATETIME(6))", (fixture_time,))
        accepted, = cur.fetchone()
        cur.execute("SELECT CAST(CASE WHEN %s IS NULL THEN %s ELSE DATE_ADD(CAST(%s AS DATETIME(6)), INTERVAL %s HOUR) END AS DATETIME(6))",
                    (hours, fixed_end, accepted, hours))
        cutoff, = cur.fetchone()
        if cutoff is None or cutoff <= accepted:
            raise ValueError("cutoff is not later than acceptance")
        cur.execute("""INSERT INTO grant_validity(coupon_id, rule_rev, accepted_utc, valid_until_utc)
                       VALUES (%s,%s,%s,%s)""", (cid, rev, accepted, cutoff))
    cur.execute("""SELECT rule_rev, accepted_utc, valid_until_utc FROM grant_validity
                   WHERE coupon_id=%s FOR SHARE""", (cid,))
    snapshot = cur.fetchone()
    if snapshot is None:
        raise ValueError("missing historical cutoff: reconcile; do not assign current validity")
    return status, (cid, *snapshot)


def edit(conn, campaign, hours):
    conn.begin()
    with conn.cursor() as cur:
        cur.execute("SELECT campaign_id FROM campaign WHERE tenant=7 AND campaign_id=%s FOR UPDATE", (campaign,))
        assert cur.fetchone()
        cur.execute("""UPDATE validity_policy SET revision=revision+1,rolling_hours=%s
                       WHERE tenant=7 AND campaign_id=%s""", (hours, campaign))
        assert cur.rowcount == 1
    conn.commit()


def deadline_while_waiting(cfg, observer):
    """Compare same-statement time against a new clock read after taking the row lock."""
    cutoff = None

    def publish(cur):
        nonlocal cutoff
        cur.execute("SELECT campaign_id FROM campaign WHERE tenant=7 AND campaign_id=6 FOR UPDATE")
        assert cur.fetchone() == (6,)
        cur.execute("SELECT UTC_TIMESTAMP(6) + INTERVAL 3 SECOND")
        cutoff, = cur.fetchone()
        cur.execute("UPDATE validity_policy SET revision=2, fixed_end=%s "
                    "WHERE tenant=7 AND campaign_id=6", (cutoff,))
        assert cur.rowcount == 1
        return cutoff

    def wait_past_cutoff():
        # Keep the publisher's lock until the real MySQL clock passes its unpublished cutoff.
        end = time.monotonic() + 6
        while time.monotonic() < end:
            observer.execute("SELECT UTC_TIMESTAMP(6), fixed_end FROM validity_policy "
                             "WHERE tenant=7 AND campaign_id=6")
            now, original_end = observer.fetchone()
            assert original_end.year == 2099  # uncommitted replacement is not visible here
            if now >= cutoff:
                return
            time.sleep(.03)
        raise AssertionError("database time did not reach the replacement cutoff")

    def attempt(cur):
        # MySQL can return the clock from the start of this statement, before the row was unlocked.
        cur.execute("SELECT UTC_TIMESTAMP(6) FROM campaign WHERE tenant=7 AND campaign_id=6 FOR UPDATE")
        stale, = cur.fetchone()
        cur.execute("SELECT UTC_TIMESTAMP(6)")
        live, = cur.fetchone()
        cur.execute("SAVEPOINT attempt")
        try:
            issue(cur, 6, 601, b"stalled")
        except ValueError as exc:
            assert str(exc) == "cutoff is not later than acceptance"
            cur.execute("ROLLBACK TO SAVEPOINT attempt")
        else:
            raise AssertionError("a waited claim must not issue after the cutoff")
        assert balances(cur, 6) == (0, (), 0)
        status, wrong = issue(cur, 6, 601, b"stalled", fixture_time=stale)
        assert status == "issued" and wrong[1] == 2 and wrong[2] == stale
        cur.execute("ROLLBACK TO SAVEPOINT attempt")  # discard the counterexample
        cur.execute("SELECT COUNT(*) FROM grant_validity WHERE coupon_id=%s", (wrong[0],))
        assert cur.fetchone() == (0,)
        return stale, live, wrong[3]

    cutoff, (stale, live, wrong_end) = race(cfg, observer, publish, attempt, after_wait=wait_past_cutoff)
    assert stale < cutoff <= live and wrong_end == cutoff
    assert balances(observer, 6) == (0, (), 0)
    observer.execute("SELECT revision,fixed_end FROM validity_policy WHERE tenant=7 AND campaign_id=6")
    assert observer.fetchone() == (2, cutoff)
    print("real campaign lock wait: same-statement time < new cutoff <= fresh time; "
          "stale clock would issue, fresh clock denies; activity/member/receipt all unchanged")


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as root, root.cursor() as o:
        o.execute("SELECT VERSION(), @@session.time_zone")
        version, tz = o.fetchone()
        assert version.startswith("8.0.46")
        print("MySQL", version, "session", tz)
        o.execute("CREATE DATABASE coupon_validity")
        o.execute("USE coupon_validity")
        for name in ("schema.sql", "validity.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    o.execute(ddl)
        o.execute("INSERT INTO campaign VALUES(7,1,4,1,0,0),(7,2,2,1,0,0),(7,3,2,1,0,0),(7,4,2,1,0,0),(7,5,2,1,0,0), (7,6,2,1,0,0)")
        o.execute("""INSERT INTO validity_policy VALUES
                     (7,1,1,24,NULL),(7,2,1,NULL,'2026-12-16 12:00:00'),(7,3,1,24,NULL),(7,5,1,24,NULL),(7,6,1,NULL,'2099-01-01 00:00:00')""")
        cfg = cfg | {"database": "coupon_validity"}
        with closing(pymysql.connect(**cfg)) as user, user.cursor() as cur:
            def request(campaign, member, key, at, *, commit=True):
                user.begin()
                try:
                    out = issue(cur, campaign, member, key, fixture_time=at)
                    if commit:
                        user.commit()
                    else:
                        user.rollback()
                    return out
                except Exception:
                    user.rollback()
                    raise

            dec15a = datetime(2026, 12, 15)
            dec15b = datetime(2026, 12, 15, 6)
            dec16a = datetime(2026, 12, 16)
            dec16b = datetime(2026, 12, 16, 6)
            dec16noon = datetime(2026, 12, 16, 12)
            a = request(1, 101, b"a", dec15a)[1]
            b = request(1, 102, b"b", dec15b)[1]
            f1 = request(2, 101, b"a", dec15a)[1]
            f2 = request(2, 102, b"b", dec15b)[1]
            assert a[1:] == (1, dec15a, dec16a) and b[1:] == (1, dec15b, dec16b)
            assert f1[3] == f2[3] == dec16noon
            assert request(2, 101, b"a", dec16noon) == ("replay", f1)

            dropped = request(3, 103, b"same", dec15a, commit=False)[1]
            assert dropped[3] == dec16a and balances(o, 3) == (0, (), 0)
            o.execute("SELECT 1 FROM grant_validity WHERE coupon_id=%s", (dropped[0],))
            assert o.fetchone() is None
            edit(root, 1, 48)
            edit(root, 3, 48)
            assert request(1, 101, b"a", dec16a) == ("replay", a)
            fresh = request(3, 103, b"same", dec15b)[1]
            assert fresh[1:] == (2, dec15b, datetime(2026, 12, 17, 6))
            assert balances(o, 1) == (2, ((101, 1), (102, 1)), 2)
            assert balances(o, 3) == (1, ((103, 1),), 1)

            # Missing validity is not a successful issue and must roll back the quota writes.
            try:
                request(4, 101, b"no-policy", dec15a)
            except ValueError as exc:
                assert str(exc) == "missing issue validity policy"
            else:
                raise AssertionError("expected missing policy to fail closed")
            assert balances(o, 4) == (0, (), 0)

            cur.execute("SELECT UTC_TIMESTAMP(6)")
            lower = cur.fetchone()[0]
            live = request(5, 101, b"server-clock", None)[1]
            cur.execute("SELECT UTC_TIMESTAMP(6)")
            upper = cur.fetchone()[0]
            assert lower <= live[2] <= upper and live[3] - live[2] == timedelta(hours=24)

            # Illustrative consumers directly use the same persisted cutoff.
            def available(coupon, at):
                cur.execute("""SELECT IF(held_order IS NOT NULL,'HELD',
                                IF(valid_until_utc>%s,'AVAILABLE','EXPIRED'))
                               FROM grant_validity WHERE coupon_id=%s""", (at, coupon))
                return cur.fetchone()[0]

            def hold(coupon, order, at):
                cur.execute("""UPDATE grant_validity SET held_order=%s
                               WHERE coupon_id=%s AND held_order IS NULL AND valid_until_utc>%s""",
                            (order, coupon, at))
                return cur.rowcount

            assert available(a[0], dec16a) == "EXPIRED" and hold(a[0], 51, dec16a) == 0
            assert available(b[0], dec16a) == "AVAILABLE" and hold(b[0], 52, dec16a) == 1
            cur.execute("UPDATE grant_validity SET held_order=NULL WHERE coupon_id=%s AND held_order=52", (b[0],))
            assert cur.rowcount == 1 and available(b[0], dec16b) == "EXPIRED"
            assert hold(b[0], 53, dec16b) == 0
            cur.execute("SELECT valid_until_utc FROM grant_validity WHERE coupon_id=%s", (b[0],))
            assert cur.fetchone() == (dec16b,)
        deadline_while_waiting(cfg, o)
        print("rolling=00:00/06:00 fixed=12:00/12:00 all UTC")
        print("edit 24h -> 48h: same receipt unchanged, rolled-back claim retries at rev2, no-policy zero writes")
        print("wallet/hold at exact cutoff=expired/denied; clearing original hold does not extend expiry")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
