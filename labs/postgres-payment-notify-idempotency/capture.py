"""Synthetic, already verified successful payments. One notification per transaction."""
from dataclasses import dataclass

from psycopg.pq import TransactionStatus


@dataclass(frozen=True)
class Payment:
    provider: str
    merchant: str
    event_id: str
    trade_id: str
    order_id: str
    cents: int
    currency: str


class Conflict(Exception):
    """Reject this evidence and roll back any tentative writes."""


def record(conn, payment):
    """Return only after the top-level transaction commits. Let failures escape."""
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("use an idle autocommit connection")
    with conn.transaction():
        return _apply(conn, payment)


def _apply(conn, p):
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("payment transaction required")
    conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    fields = (p.provider, p.merchant, p.event_id, p.trade_id, p.order_id, p.currency)
    if (not all(isinstance(x, str) and x.strip() for x in fields)
            or type(p.cents) is not int or not 0 < p.cents < 2**63):
        raise Conflict("invalid-input")

    scope = (p.provider, p.merchant)
    order = conn.execute("""
        SELECT provider, merchant, cents, currency, status
        FROM sale_order WHERE id = %s FOR UPDATE
    """, (p.order_id,)).fetchone()
    if not order or order[:4] != (*scope, p.cents, p.currency):
        raise Conflict("order-mismatch")

    key = (*scope, p.trade_id)
    payload = (p.order_id, p.cents, p.currency)
    outcome = "ACCEPTED" if order[4] == "PENDING" else "REVIEW"
    new_trade = conn.execute("""
        INSERT INTO pay_trade(provider, merchant, trade_id, order_id, cents, currency, outcome)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (provider, merchant, trade_id) DO NOTHING RETURNING trade_id
    """, (*key, *payload, outcome)).fetchone()
    if not new_trade:
        # A concurrent winner may be invisible to the INSERT snapshot.
        # Use a separate statement at READ COMMITTED, never overwrite it.
        prior = conn.execute("""
            SELECT order_id, cents, currency, outcome FROM pay_trade
            WHERE provider = %s AND merchant = %s AND trade_id = %s
        """, key).fetchone()
        if not prior or prior[:3] != payload:
            raise Conflict("trade-conflict")
        outcome = prior[3]

    event = (*scope, p.event_id)
    new_event = conn.execute("""
        INSERT INTO pay_notice(provider, merchant, event_id, trade_id)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (provider, merchant, event_id) DO NOTHING RETURNING event_id
    """, (*event, p.trade_id)).fetchone()
    if not new_event:
        prior = conn.execute("""
            SELECT trade_id FROM pay_notice
            WHERE provider = %s AND merchant = %s AND event_id = %s
        """, event).fetchone()
        if prior != (p.trade_id,) or new_trade:
            # Do not commit a provisional trade when the event belongs elsewhere.
            raise Conflict("event-conflict")
        return "same-event:" + outcome
    if not new_trade:
        return "same-trade:" + outcome

    if outcome == "ACCEPTED":
        changed = conn.execute("""
            UPDATE sale_order SET status = 'PAID'
            WHERE id = %s AND status = 'PENDING' RETURNING id
        """, (p.order_id,)).fetchone()
        if changed != (p.order_id,):
            raise RuntimeError("payment state changed")
        conn.execute("""
            INSERT INTO pay_outbox(order_id, provider, merchant, trade_id)
            VALUES (%s, %s, %s, %s)
        """, (p.order_id, *key))
    return outcome
