"""A short, bounded scan of ready payments. EMPTY does not certify a completed day."""
from refund_release import release_locked
from verify import execute as sql, tx


def release_one(db, cutoff, *, staged=lambda: None):
    """Dedicated READ COMMITTED primary connection; release_ready_at uses UTC."""
    with tx(db):
        rows = sql(db, """SELECT payment_id FROM pending_commission FORCE INDEX (queue_due)
                          WHERE lifecycle='PENDING' AND release_ready_at<=%s
                          ORDER BY release_ready_at,payment_id LIMIT 1
                          FOR UPDATE SKIP LOCKED""", (cutoff,))
        if not rows:
            return None
        payment, = rows[0]
        return payment, release_locked(db, payment, staged=staged)


def release_batch(db, cutoff, budget):
    if type(budget) is not int or not 1 <= budget <= 100:
        raise ValueError("invalid payment budget")
    for _ in range(budget):
        item = release_one(db, cutoff)
        if item is None:
            return
        yield item
