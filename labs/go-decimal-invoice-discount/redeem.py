"""Single-store checkout of a trusted immutable quote. Order ID is the retry key."""
import json
import sqlite3

DDL = """
CREATE TABLE quote(
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, steps TEXT NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0, 1))
) STRICT;
CREATE TABLE orders(
    id TEXT PRIMARY KEY, owner TEXT NOT NULL,
    quote_id TEXT NOT NULL UNIQUE REFERENCES quote(id),
    due INTEGER NOT NULL CHECK(due >= 0), steps TEXT NOT NULL
) STRICT;
CREATE TABLE coupon(
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, used_by TEXT REFERENCES orders(id)
) STRICT;
CREATE INDEX coupon_order ON coupon(used_by);
CREATE TABLE outcome(
    order_id TEXT PRIMARY KEY REFERENCES orders(id),
    evidence TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('PAID', 'CLOSED_UNPAID'))
) STRICT;
"""


def replay_amount(db, owner, order, quote, due, stored):
    # The original quote is immutable and retained for the entire replay window.
    row = db.execute("SELECT steps FROM quote WHERE id=? AND owner=? AND active=0",
                     (quote, owner)).fetchone()
    if row is None or stored != row[0]:
        raise ValueError("checkout receipt mismatch")
    steps = json.loads(stored)
    expected = sorted((step["CouponID"], owner) for step in steps)
    assigned = db.execute("SELECT id, owner FROM coupon WHERE used_by=? ORDER BY id",
                          (order,)).fetchall()
    if assigned != expected or due != sum(line["Due"] for line in steps[-1]["Shares"]):
        raise ValueError("checkout receipt mismatch")
    return due


def validate(db, *keys):
    # With autocommit=True, "with db" does not commit even an explicit BEGIN.
    if (db.in_transaction or db.isolation_level is None
            or (hasattr(db, "autocommit") and db.autocommit != sqlite3.LEGACY_TRANSACTION_CONTROL)
            or db.execute("PRAGMA foreign_keys").fetchone() != (1,)):
        raise ValueError("need idle transactional connection with foreign keys")
    if any(type(x) is not str or not x.strip() for x in keys):
        raise ValueError("missing checkout identity")


def checkout(db, owner, order, quote):
    """Use an idle sqlite3 connection with default transaction handling and foreign keys on."""
    validate(db, owner, order, quote)
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT owner, quote_id, due, steps FROM orders WHERE id=?", (order,)).fetchone()
        if prior:
            if prior[:2] != (owner, quote):
                raise ValueError("order conflict")
            if db.execute("SELECT 1 FROM outcome WHERE order_id=? AND state='CLOSED_UNPAID'",
                          (order,)).fetchone():
                raise ValueError("order already closed")
            return replay_amount(db, owner, order, quote, prior[2], prior[3])

        row = db.execute("SELECT steps FROM quote WHERE id=? AND owner=? AND active=1",
                         (quote, owner)).fetchone()
        if row is None:
            raise ValueError("unavailable quote")
        steps = json.loads(row[0])
        due = sum(line["Due"] for line in steps[-1]["Shares"])
        db.execute("INSERT INTO orders VALUES (?,?,?,?,?)", (order, owner, quote, due, row[0]))
        db.execute("UPDATE quote SET active=0 WHERE id=?", (quote,))
        for step in steps:
            changed = db.execute("UPDATE coupon SET used_by=? WHERE id=? AND owner=? AND used_by IS NULL",
                                 (order, step["CouponID"], owner))
            if changed.rowcount != 1:
                raise ValueError("coupon unavailable")
        return due


def finalize(db, owner, order, quote, evidence, state):
    """Only call with an authenticated, final decision for this exact order."""
    validate(db, owner, order, quote, evidence, state)
    if state not in ("PAID", "CLOSED_UNPAID"):
        raise ValueError("unconfirmed outcome")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT due, steps FROM orders WHERE id=? AND owner=? AND quote_id=?",
                         (order, owner, quote)).fetchone()
        if row is None:
            raise ValueError("order mismatch")
        prior = db.execute("SELECT evidence, state FROM outcome WHERE order_id=?", (order,)).fetchone()
        if prior:
            if prior != (evidence, state):
                raise ValueError("outcome conflict")
            return "replay"  # Freed coupons may now belong to a later order.

        replay_amount(db, owner, order, quote, *row)
        db.execute("INSERT INTO outcome VALUES (?,?,?)", (order, evidence, state))
        if state == "CLOSED_UNPAID":
            for step in json.loads(row[1]):
                result = db.execute(
                    "UPDATE coupon SET used_by=NULL WHERE id=? AND owner=? AND used_by=?",
                    (step["CouponID"], owner, order))
                if result.rowcount != 1:
                    raise ValueError("coupon release mismatch")
        return state
