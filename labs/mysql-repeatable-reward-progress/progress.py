"""Positive progress events from trusted producers; never grants a reward."""
from contextlib import contextmanager

TRUSTED_PRODUCERS = (b"mall-paid-v1", b"draw-finished-v1")


@contextmanager
def transaction(conn):
    conn.begin()
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def apply_locked(conn, scope, producer, event_id, delta, *, before_commit=None):
    """Caller owns the transaction and must not ACK until it commits."""
    if producer not in TRUSTED_PRODUCERS or not isinstance(event_id, bytes) or not 1 <= len(event_id) <= 64:
        return "REVIEW_INVALID_IDENTITY", None
    if type(delta) is not int or not 1 <= delta <= 100_000:
        return "REVIEW_INVALID_DELTA", None
    key = (*scope, producer, event_id)
    with conn.cursor() as cur:
        cur.execute("""SELECT progress_units, units_per_round FROM task_progress
                       WHERE tenant_id=%s AND member_id=%s AND task_instance_id=%s FOR UPDATE""", scope)
        task = cur.fetchone()
        if task is None:
            return "REVIEW_UNKNOWN_TASK", None
        old, step = task
        cur.execute("""SELECT delta, progress_after FROM progress_receipt
                       WHERE tenant_id=%s AND member_id=%s AND task_instance_id=%s
                         AND producer=%s AND event_id=%s FOR UPDATE""", key)
        receipt = cur.fetchone()
        if receipt is not None:
            stored_delta, stored_result = receipt
            if delta != stored_delta:
                return "REVIEW_CHANGED_DELTA", None
            return "REPLAY", stored_result

        new = old + delta
        cur.execute("""INSERT INTO progress_receipt
                       (tenant_id,member_id,task_instance_id,producer,event_id,delta,progress_after)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""", (*key, delta, new))
        cur.execute("""UPDATE task_progress SET progress_units=%s
                       WHERE tenant_id=%s AND member_id=%s AND task_instance_id=%s""", (new, *scope))
        unlocks = [(*scope, n, producer, event_id) for n in range(old // step + 1, new // step + 1)]
        if unlocks:
            cur.executemany("""INSERT INTO unlocked_round
                               (tenant_id,member_id,task_instance_id,round_no,producer,event_id)
                               VALUES (%s,%s,%s,%s,%s,%s)""", unlocks)
        if before_commit is not None:
            before_commit()
        return "APPLIED", new


def apply(conn, scope, producer, event_id, delta):
    with transaction(conn):
        return apply_locked(conn, scope, producer, event_id, delta)
