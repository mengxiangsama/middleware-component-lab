"""Local reconciliation only: neither issues nor confirms a real payment refund."""
from verify import execute, tx


def reconcile(db, order_id, *, refund=None, return_proof=None, before_commit=lambda: None):
    """Accept exactly one already-verified fact. Both writers use the order PK."""
    if (refund is None) == (return_proof is None):
        raise ValueError("specify exactly one authoritative fact")
    if refund is not None:
        payment_id, refund_id, amount = refund
        if not payment_id or not refund_id or type(amount) is not int or amount <= 0:
            raise ValueError("invalid confirmed refund")
    elif not isinstance(return_proof, bytes) or not 1 <= len(return_proof) <= 64:
        raise ValueError("invalid full-return proof")

    def apply():
        row = execute(db, """SELECT payment_id, paid_minor, refunded_minor, coupon_id,
            coupon_generation, return_policy, all_items_proof, return_result
            FROM paid_coupon_order WHERE id=%s FOR UPDATE""", (order_id,))
        if not row:
            return "UNKNOWN_ORDER"
        payment, paid, total, coupon, generation, policy, proof, result = row[0]
        if refund is not None:
            if payment != payment_id:
                return "WRONG_PAYMENT"
            old = execute(db, """SELECT amount_minor FROM confirmed_coupon_refund
                WHERE payment_id=%s AND refund_id=%s FOR UPDATE""", (payment, refund_id))
            if old:
                return ("REPLAY", result) if old[0][0] == amount else "REFUND_CONFLICT"
            if paid - total < amount:
                return "OVER_REFUND"
            execute(db, "INSERT INTO confirmed_coupon_refund VALUES (%s,%s,%s)", (payment, refund_id, amount))
            total += amount
            execute(db, "UPDATE paid_coupon_order SET refunded_minor=%s WHERE id=%s", (total, order_id))
        else:
            if proof is not None:
                return ("REPLAY", result) if proof == return_proof else "PROOF_CONFLICT"
            proof = return_proof
            execute(db, "UPDATE paid_coupon_order SET all_items_proof=%s WHERE id=%s", (proof, order_id))
        if policy != "FULL_RETURN":
            return "POLICY_NO_RETURN"
        if total != paid or not proof:
            return "WAIT_BOTH"
        holds = execute(db, "SELECT generation, held_order, state FROM paid_coupon_wallet WHERE id=%s FOR UPDATE",
                        (coupon,))
        if holds != ((generation, order_id, "USED"),):
            # Do not leave a successful terminal fact with no release or retry path.
            raise ValueError("original coupon ownership does not match")
        # A separate statement provides a fresh DB time *after* any coupon lock wait.
        expires = execute(db, "SELECT expires_at <= UTC_TIMESTAMP(6) FROM paid_coupon_wallet WHERE id=%s",
                          (coupon,))[0][0]
        result = "EXPIRED" if expires else "READY"
        execute(db, "UPDATE paid_coupon_wallet SET state=%s, held_order=NULL WHERE id=%s", (result, coupon))
        execute(db, "UPDATE paid_coupon_order SET return_result=%s WHERE id=%s", (result, order_id))
        before_commit()
        return result

    with tx(db):
        return apply()
