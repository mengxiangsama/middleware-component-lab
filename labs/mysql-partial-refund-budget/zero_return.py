"""Local warehouse decisions. No zero-amount requests go to the payment adapter."""
from dataclasses import dataclass

import pymysql

from run_lab import lock_payment


@dataclass(frozen=True)
class Receipt:
    payment: int
    request: bytes
    line: int
    quantity: int
    token: bytes
    outcome: str


def find_return(cur, payment, key):
    cur.execute("""SELECT line_id,quantity,state,receipt FROM zero_cash_return
                   WHERE payment_id=%s AND request_key=%s""", (payment, key))
    return cur.fetchone()


def return_counts(cur, payment, line):
    cur.execute("""SELECT COALESCE(SUM(IF(state='ACCEPTED',quantity,0)),0),
                          COALESCE(SUM(state='AWAITING_RETURN'),0)
                   FROM zero_cash_return WHERE payment_id=%s AND line_id=%s""", (payment, line))
    return tuple(map(int, cur.fetchone()))


def decide_return(cur, receipt):
    """Use only a verified, final, single-request warehouse receipt inside transaction()."""
    if (type(receipt.payment) is not int or type(receipt.line) is not int
            or type(receipt.quantity) is not int or type(receipt.request) is not bytes
            or type(receipt.token) is not bytes or not 1 <= len(receipt.token) <= 64
            or receipt.outcome not in ("ACCEPTED", "REFUSED")):
        return "needs_reconciliation"
    if lock_payment(cur, receipt.payment) is None:
        return "needs_reconciliation"
    row = find_return(cur, receipt.payment, receipt.request)
    if not row or row[:2] != (receipt.line, receipt.quantity):
        return "needs_reconciliation"
    if row[2] != "AWAITING_RETURN":
        return "duplicate" if row[2:] == (receipt.outcome, receipt.token) else "needs_reconciliation"

    # One source of truth: only ACCEPTED rows contribute to the next line calculation.
    # The unique index also arbitrates receipt reuse across different payment locks.
    try:
        changed = cur.execute("""UPDATE zero_cash_return SET state=%s,receipt=%s
                                 WHERE payment_id=%s AND request_key=%s AND state='AWAITING_RETURN'""",
                              (receipt.outcome, receipt.token, receipt.payment, receipt.request))
    except pymysql.err.IntegrityError as exc:
        if exc.args[0] == 1062:  # Only unique key changed by this statement is receipt.
            return "needs_reconciliation"
        raise
    if changed != 1:
        raise RuntimeError("return changed outside the payment lock")
    return "applied"
