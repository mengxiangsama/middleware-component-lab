"""Read-side projection; both feeds are trusted committed posting evidence."""
import pymysql

from verify import execute, tx


def receive(conn, member, ref, side, units):
    if side not in ("WALLET", "BAG") or type(units) is not int or units <= 0:
        raise ValueError("bad leg")
    with tx(conn), conn.cursor() as cur:
        # Both writers lock head -> plan. If this waits behind a publisher,
        # the dispute is still committed against the correct reporting boundary.
        cur.execute("SELECT last_seq FROM released_segment WHERE member_id=%s FOR UPDATE", (member,))
        if cur.fetchone() is None:
            return "BASELINE_REQUIRED"
        cur.execute("""
            SELECT seq FROM conversion_plan WHERE member_id=%s AND conversion_ref=%s FOR UPDATE
        """, (member, ref))
        match = cur.fetchone()
        if not match:
            return "UNKNOWN_REFERENCE"
        key = (member, match[0], side)
        try:
            cur.execute("INSERT INTO conversion_leg VALUES (%s,%s,%s,%s)", (*key, units))
            return "RECORDED"
        except pymysql.IntegrityError as e:
            if e.args[0] != 1062:
                raise
        cur.execute("""
            SELECT units FROM conversion_leg
            WHERE member_id=%s AND seq=%s AND side=%s FOR SHARE
        """, key)
        if cur.fetchone() == (units,):
            return "REPLAY"
        # The plan lock serializes this write with the publisher. Preserve
        # original evidence and the first conflicting value, not an overwrite.
        cur.execute("""
            SELECT 1 FROM conversion_dispute WHERE member_id=%s AND seq=%s AND side=%s
        """, key)
        if not cur.fetchone():
            cur.execute("INSERT INTO conversion_dispute VALUES (%s,%s,%s,%s)", (*key, units))
        return "CONFLICT"


def publish_next(conn, member, *, before_commit=None):
    # RR readers keep the old pair while a transaction replaces all 3 fields.
    # One head lock serializes all publishers for the same member.
    with tx(conn), conn.cursor() as cur:
        cur.execute("""
            SELECT last_seq,wallet_units,bag_units FROM released_segment
            WHERE member_id=%s FOR UPDATE
        """, (member,))
        head = cur.fetchone()
        if head is None:
            return "BASELINE_REQUIRED", None
        last, wallet, bag = head
        cur.execute("""
            SELECT seq FROM conversion_dispute WHERE member_id=%s AND seq<=%s
            ORDER BY seq LIMIT 1 FOR SHARE
        """, (member, last))
        historical = cur.fetchone()
        if historical:
            return "HISTORICAL_REVIEW", historical[0]
        seq = last + 1
        cur.execute("""
            SELECT units FROM conversion_plan WHERE member_id=%s AND seq=%s FOR SHARE
        """, (member, seq))
        plan = cur.fetchone()
        if plan is None:
            return "WAIT_PLAN", seq
        cur.execute("""
            SELECT 1 FROM conversion_dispute WHERE member_id=%s AND seq=%s FOR SHARE
        """, (member, seq))
        if cur.fetchone():
            return "REVIEW", seq
        cur.execute("""
            SELECT side,units FROM conversion_leg WHERE member_id=%s AND seq=%s FOR SHARE
        """, (member, seq))
        recorded = dict(cur)
        if recorded.keys() != {"WALLET", "BAG"}:
            return "WAIT_LEGS", seq
        units = plan[0]
        if recorded["WALLET"] != units or recorded["BAG"] != units or bag < units:
            return "REVIEW", seq
        cur.execute("""
            UPDATE released_segment SET last_seq=%s,wallet_units=%s,bag_units=%s
            WHERE member_id=%s AND last_seq=%s
        """, (seq, wallet + units, bag - units, member, last))
        if cur.rowcount != 1:
            raise RuntimeError("projection unexpectedly changed")
        if before_commit:
            before_commit()
        return "PUBLISHED", seq


def snapshot(conn, member):
    return execute(conn, """
        SELECT r.last_seq,r.wallet_units,r.bag_units,
               CASE WHEN EXISTS (
                   SELECT 1 FROM conversion_dispute d
                   WHERE d.member_id=r.member_id AND d.seq<=r.last_seq
               ) THEN NULL ELSE (r.wallet_units + r.bag_units > 5000) END AS included
        FROM released_segment r WHERE r.member_id=%s
    """, (member,))
