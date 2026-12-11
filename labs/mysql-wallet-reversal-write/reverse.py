"""Single full reversal for a verified, posted redemption debit in one InnoDB database."""
from contextlib import contextmanager


@contextmanager
def transaction(conn):
    """Own a fresh connection per operation; do not nest or reuse an open transaction."""
    conn.begin()
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def apply_credit(conn, wallet_id, debit_id, request_id, *, after_credit=lambda: None):
    # Only call inside transaction(); callback is for fault injection in the lab.
    # The immutable debit (with current approval) is the serialization point.
    key = (wallet_id, debit_id)
    with conn.cursor() as cur:
        cur.execute("""SELECT units, cancel_approved FROM redeem_debit
                       WHERE wallet_id=%s AND debit_id=%s FOR UPDATE""", key)
        debit = cur.fetchone()
        if debit is None:
            raise ValueError("original debit not found in selected wallet")

        # A locking/current read also works if this transaction has an older RR snapshot.
        cur.execute("""SELECT units, initial_request FROM reversal_credit
                       WHERE wallet_id=%s AND debit_id=%s FOR UPDATE""", key)
        existing = cur.fetchone()
        if existing is not None:
            if existing[0] != debit[0]:
                raise ValueError("existing credit differs from original debit; reconcile manually")
            return ("REPLAY", *existing)
        if not debit[1]:
            raise ValueError("cancellation not approved")

        units = debit[0]
        cur.execute("INSERT INTO reversal_credit VALUES (%s,%s,%s,%s)",
                    (wallet_id, debit_id, units, request_id))
        after_credit()
        cur.execute("UPDATE wallet SET balance_units=balance_units+%s WHERE wallet_id=%s",
                    (units, wallet_id))
        if cur.rowcount != 1:
            raise RuntimeError("wallet update did not affect one row")
    return ("POSTED", units, request_id)


def reverse(conn, wallet_id, debit_id, request_id):
    with transaction(conn):
        result = apply_credit(conn, wallet_id, debit_id, request_id)
    return result
