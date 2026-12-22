"""MySQL coupon claim invariants: request identity, member cap and campaign supply."""
from contextlib import closing
from pathlib import Path
from queue import Queue
from threading import Thread
import signal
import sys
import time

import pymysql

from consent_events import checked_state, db_ms, locked_heads, locked_history, require_transaction, resolve
from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def claim(cur, campaign, member, request, *, require_targeted=False, batch=None):
    require_transaction(cur)
    scope = (7, campaign)
    # Common lock order for all issuance sources sharing this campaign.
    cur.execute("""SELECT issue_limit, member_limit, issued_count, targeted FROM campaign
                  WHERE tenant=%s AND campaign_id=%s FOR UPDATE""", scope)
    policy = cur.fetchone()
    if policy is None:
        return "not_found", None
    supply, cap, issued, targeted = policy
    if batch is not None and (type(batch) is not int or not 0 < batch < 2**64):
        raise ValueError("positive integer batch ID required")
    if batch is not None and targeted not in (2, 3, 4):
        return "wrong_policy", None
    if require_targeted and not targeted:
        return "not_targeted", None
    if targeted and (type(member) is not int or not 0 < member < 2**64):
        raise ValueError("positive integer member ID required")
    cur.execute("""SELECT coupon_id, member_id FROM entitlement
                  WHERE tenant=%s AND campaign_id=%s AND request_id=%s FOR UPDATE""", (*scope, request))
    previous = cur.fetchone()
    if previous:
        return ("replay", previous[0]) if previous[1] == member else ("conflict", None)

    if targeted:
        # An old batch can identify a candidate, never authorize a new grant.
        cur.execute("""SELECT returning_user, consented, refunded, test_user, blocked, consent_version
                       FROM campaign_audience
                       WHERE tenant=%s AND campaign_id=%s AND member_id=%s FOR UPDATE""", (*scope, member))
        current = cur.fetchone()
        if not current or current[0] != 1 or current[2:5] != (0, 0, 0):
            return "ineligible", None
        if targeted in (3, 4):
            if current[1]:
                raise ValueError("mixed sources of consent")
            events = locked_history(cur, campaign, member)
            if targeted == 4:
                heads = locked_heads(cur, campaign, member)
            else:
                state, epoch = resolve(events)
                if state != "eligible":
                    return state, None
        else:
            if not current[1]:
                return "ineligible", None
            epoch = current[5]
        if targeted in (2, 3, 4):
            if batch is None:
                return "batch_required", None
            cur.execute("""SELECT consent_version FROM audience_candidate
                           WHERE tenant=%s AND campaign_id=%s AND batch_id=%s
                             AND member_id=%s FOR UPDATE""", (*scope, batch, member))
            candidate = cur.fetchone()
            if candidate is None:
                return "not_selected", None
            if targeted != 4 and candidate[0] != epoch:
                return "stale_consent", None

    cur.execute("""SELECT claimed_count FROM member_claims
                  WHERE tenant=%s AND campaign_id=%s AND member_id=%s FOR UPDATE""", (*scope, member))
    member_row = cur.fetchone()
    if targeted == 4:
        # The candidate and counter locks may also have taken time.
        checked_ms = db_ms(cur)
        state, epoch = checked_state(events, heads, checked_ms)
        if state != "eligible":
            return state, None
        if candidate[0] != epoch:
            return "stale_consent", None
    if member_row and member_row[0] >= cap:
        return "member_limit", None
    if issued >= supply:
        return "sold_out", None
    cur.execute("""UPDATE campaign SET issued_count=issued_count+1
                   WHERE tenant=%s AND campaign_id=%s AND issued_count<issue_limit""", scope)
    assert cur.rowcount == 1
    if member_row:
        cur.execute("""UPDATE member_claims SET claimed_count=claimed_count+1
                  WHERE tenant=%s AND campaign_id=%s AND member_id=%s""", (*scope, member))
    else:
        cur.execute("INSERT INTO member_claims VALUES (%s,%s,%s,1)", (*scope, member))
    cur.execute("""INSERT INTO entitlement(tenant,campaign_id,request_id,member_id,source_batch)
                   VALUES (%s,%s,%s,%s,%s)""", (*scope, request, member, batch))
    coupon_id = cur.lastrowid
    if targeted == 4:
        observed, head = max(heads)
        cur.execute("""INSERT INTO consent_grant_check
                       (coupon_id,tenant,campaign_id,member_id,observed_ms,head_seq,checked_ms)
                       VALUES (%s,7,%s,%s,%s,%s,%s)""",
                    (coupon_id, campaign, member, observed, head, checked_ms))
    return "issued", coupon_id


def balances(cur, campaign):
    scope = (7, campaign)
    cur.execute("SELECT issued_count FROM campaign WHERE tenant=%s AND campaign_id=%s", scope)
    supply = cur.fetchone()[0]
    cur.execute("""SELECT member_id,claimed_count FROM member_claims
                   WHERE tenant=%s AND campaign_id=%s ORDER BY member_id""", scope)
    members = cur.fetchall()
    cur.execute("SELECT COUNT(*) FROM entitlement WHERE tenant=%s AND campaign_id=%s", scope)
    return supply, members, cur.fetchone()[0]


def contend(cfg, observer, opener, challenger):
    first, second = race(cfg, observer, lambda c: claim(c, *opener), lambda c: claim(c, *challenger))
    assert first[0] == "issued"
    return first, second


def race(cfg, observer, opener, challenger, *, rollback=False, after_wait=None):
    """Hold the first transaction until a third connection observes the second one waiting."""
    ready, result = Queue(), Queue()
    with closing(pymysql.connect(**cfg)) as winner, winner.cursor() as w:
        w.execute("SELECT CONNECTION_ID()")
        blocker = w.fetchone()[0]
        winner.begin()
        first = opener(w)

        def worker():
            try:
                with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
                    cur.execute("SELECT CONNECTION_ID()")
                    ready.put(cur.fetchone()[0])
                    conn.begin()
                    second = challenger(cur)
                    conn.commit()
                    result.put(second)
            except Exception as exc:
                result.put(exc)

        t = Thread(target=worker, daemon=True)
        t.start()
        try:
            waiting = ready.get(timeout=4)
            until = time.monotonic() + 4
            while time.monotonic() < until:
                observer.execute("""SELECT COUNT(*) FROM performance_schema.data_lock_waits AS q
                    JOIN performance_schema.threads AS a ON a.THREAD_ID=q.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads AS b ON b.THREAD_ID=q.BLOCKING_THREAD_ID
                    WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s""", (waiting, blocker))
                if observer.fetchone()[0] > 0:
                    break
                time.sleep(.02)
            else:
                raise AssertionError("did not observe a real row-lock wait")
            if after_wait:
                after_wait()
            if rollback:
                winner.rollback()
            else:
                winner.commit()
        finally:
            winner.rollback()
            t.join(7)
        assert not t.is_alive()
        second = result.get(timeout=1)
        if isinstance(second, Exception):
            raise second
        return first, second


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as root, root.cursor() as o:
        o.execute("SELECT VERSION()")
        print("MySQL", o.fetchone()[0])
        o.execute("CREATE DATABASE coupon_claim")
        o.execute("USE coupon_claim")
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                o.execute(ddl)
        o.execute("INSERT INTO campaign VALUES (7,1,2,1,0,0),(7,2,1,1,0,0),(7,3,3,2,0,0),(8,1,2,1,0,0)")
        scoped = cfg | {"database": "coupon_claim"}

        first, denied = contend(scoped, o, (1,101,b"a1"), (1,101,b"a2"))
        assert denied == ("member_limit", None)
        assert balances(o, 1) == (1, ((101,1),), 1)
        with closing(pymysql.connect(**scoped)) as conn, conn.cursor() as cur:
            conn.begin()
            assert claim(cur, 1, 101, b"a1") == ("replay", first[1])
            assert claim(cur, 1, 102, b"a1") == ("conflict", None)
            assert claim(cur, 1, 102, b"b1")[0] == "issued"
            conn.commit()
        assert balances(o, 1) == (2, ((101,1),(102,1)), 2)
        print("same member + different request waited, cap hit; distinct member used remaining supply")

        last, denied = contend(scoped, o, (2,101,b"last-a"), (2,102,b"last-b"))
        assert denied == ("sold_out", None)
        assert balances(o, 2) == (1, ((101,1),), 1)
        with closing(pymysql.connect(**scoped)) as conn, conn.cursor() as cur:
            conn.begin()
            assert claim(cur, 2, 101, b"last-a") == ("replay", last[1])
            conn.commit()
            assert balances(o, 2) == (1, ((101,1),), 1)
            print("different members waited on final coupon; original request replay survives sellout")

            conn.begin()
            assert claim(cur, 3, 101, b"error")[0] == "issued"
            assert balances(o, 3) == (0, (), 0)
            conn.rollback()
            assert balances(o, 3) == (0, (), 0)
            conn.begin()
            assert claim(cur, 3, 101, b"error")[0] == "issued"
            assert claim(cur, 3, 101, b"another")[0] == "issued"
            assert claim(cur, 3, 101, b"third") == ("member_limit", None)
            conn.commit()
        assert balances(o, 3) == (2, ((101,2),), 2)
        o.execute("SELECT issued_count FROM campaign WHERE tenant=8 AND campaign_id=1")
        assert o.fetchone() == (0,)
        print("rollback left no issue or counters; retry and second claim consume exactly 2, cap remains 2")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
