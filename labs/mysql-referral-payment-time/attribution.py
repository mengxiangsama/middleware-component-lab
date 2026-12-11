"""Choose a single referral decision for one already-verified successful payment."""
from contextlib import contextmanager


@contextmanager
def transaction(conn):
    conn.begin()
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def decide_in_transaction(conn, key, supplied_fact):
    """Use a fresh, dedicated RR connection. Lock payment, never lock by inviter."""
    with conn.cursor() as cur:
        cur.execute("""SELECT invitee,paid_utc,paid_cent FROM payment_fact
                       WHERE provider=%s AND merchant=%s AND trade_ref=%s FOR UPDATE""", key)
        fact = cur.fetchone()
        if fact is None or fact != supplied_fact:
            raise ValueError("missing or conflicting verified payment fact")

        cur.execute("""SELECT result,reason,inviter,version_id,rate_bps,earned_cent FROM attribution
                       WHERE provider=%s AND merchant=%s AND trade_ref=%s FOR UPDATE""", key)
        existing = cur.fetchone()
        if existing is not None:
            return existing

        invitee, paid_at, cents = fact
        review = lambda reason: ("REVIEW", reason, None, None, None, None)
        if paid_at is None:
            choice = review("MISSING_PAID_AT")
        else:
            cur.execute("""SELECT 1 FROM referral_coverage
                           WHERE invitee=%s AND checked_from<=%s AND %s<checked_until""",
                        (invitee, paid_at, paid_at))
            if cur.fetchone() is None:
                choice = review("HISTORY_UNVERIFIED")
            else:
                cur.execute("""SELECT inviter,version_id,rate_bps FROM referral_version
                               WHERE invitee=%s AND valid_from<=%s AND %s<valid_until
                               ORDER BY version_id LIMIT 2""", (invitee, paid_at, paid_at))
                options = cur.fetchall()
                if len(options) > 1:
                    choice = review("OVERLAPPING_HISTORY")
                elif not options:
                    choice = ("NO_REFERRAL", None, None, None, None, None)
                else:
                    inviter, version, rate = options[0]
                    choice = ("EARNED", None, inviter, version, rate, cents * rate // 10000)

        cur.execute("INSERT INTO attribution VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", (*key, *choice))
        return choice


def decide(conn, key, supplied_fact):
    with transaction(conn):
        result = decide_in_transaction(conn, key, supplied_fact)
    return result
