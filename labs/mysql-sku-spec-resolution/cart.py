"""Add to a non-reserving cart. All writers for one shopper lock cart_owner first."""
import json
import re
from contextlib import suppress
from typing import NamedTuple

from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS

from selection import check_for_add, validate


class Result(NamedTuple):
    status: str
    sku: int | None = None
    quantity_after: int | None = None


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def add(db, tenant, buyer, request_id, product, revision, values, *, chosen=None, delta=1, generation=1):
    """Own a fresh transaction. tenant and buyer come from authenticated server context."""
    if not db.get_autocommit() or db.server_status & SERVER_STATUS_IN_TRANS:
        raise ValueError("expected an idle autocommit connection")
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        raise ValueError("invalid request id")
    ids = (tenant, buyer, product, revision, delta, generation)
    if chosen is not None:
        ids += (chosen,)
    for value in ids:
        if type(value) is not int or not 0 < value < 2**64:
            raise ValueError("expected a positive integer")
    validate(values)
    if len(values) > 32 or len({axis for axis, _ in values}) != len(values):
        raise ValueError("at most 32 distinct axes, each selected once")
    pairs = sorted([axis, value] for axis, value in values)
    payload = encode([generation, product, revision, pairs, chosen, delta])
    with db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            result = _apply(cur, tenant, buyer, request_id.encode("ascii"), payload,
                            product, revision, pairs, chosen, delta, generation)
            db.commit()
            return result
        except BaseException:
            # A broken connection can fail both COMMIT and ROLLBACK. Preserve the first error.
            try:
                db.rollback()
            except Exception:
                with suppress(Exception):
                    db.close()
            raise


def _apply(cur, tenant, buyer, key, payload, product, revision, pairs, chosen, delta, generation):
    # Lock an existing account row even when the receipt and line don't exist yet.
    cur.execute("SELECT generation FROM cart_owner WHERE tenant=%s AND buyer=%s FOR UPDATE",
                (tenant, buyer))
    active = cur.fetchone()
    if active is None:
        return Result("no_cart")
    scope = (tenant, buyer, key)
    cur.execute("""SELECT payload, sku_id, quantity_after FROM cart_add_receipt
                   WHERE tenant=%s AND buyer=%s AND request_id=%s
                   UNION ALL
                   SELECT payload, sku_id, quantity_after FROM cart_add_receipt_archive
                   WHERE tenant=%s AND buyer=%s AND request_id=%s""", (*scope, *scope))
    rows = cur.fetchall()
    if len(rows) > 1:
        return Result("receipt_conflict")
    previous = rows[0] if rows else None
    if previous:
        if previous[0] != payload:
            return Result("conflict")
        return Result("replay", previous[1], previous[2])

    if active[0] != generation:
        return Result("stale_cart")

    match = check_for_add(cur, tenant, product, revision, pairs, chosen)
    if isinstance(match, str):
        return Result(match)
    _, sku, stock = match
    identity = (tenant, buyer, product, revision, sku)
    cur.execute("""SELECT selection, quantity FROM cart_line
                   WHERE tenant=%s AND buyer=%s AND product_id=%s AND revision=%s AND sku_id=%s
                   FOR UPDATE""", identity)
    line = cur.fetchone()
    snapshot = encode(pairs)
    if line and line[0] != snapshot:
        return Result("mapping_conflict")
    quantity = (line[1] if line else 0) + delta
    if quantity > stock:
        return Result("not_sellable")
    if line:
        cur.execute("""UPDATE cart_line SET quantity=%s
                       WHERE tenant=%s AND buyer=%s AND product_id=%s AND revision=%s AND sku_id=%s""",
                    (quantity, *identity))
    else:
        cur.execute("INSERT INTO cart_line VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (*identity, snapshot, quantity))
    cur.execute("INSERT INTO cart_add_receipt VALUES (%s,%s,%s,%s,%s,%s)",
                (tenant, buyer, key, payload, sku, quantity))
    return Result("added", sku, quantity)


def snapshot(db, tenant, buyer):
    """Return the active generation and its rows from a single statement."""
    with db.cursor() as cur:
        cur.execute("""SELECT o.generation,c.product_id,c.revision,c.sku_id,c.selection,c.quantity,
                              CASE WHEN p.revision=c.revision THEN 'CURRENT' ELSE 'RESELECT' END
                       FROM cart_owner o LEFT JOIN cart_line c USING (tenant,buyer)
                       LEFT JOIN product p ON p.tenant=c.tenant AND p.product_id=c.product_id
                       WHERE o.tenant=%s AND o.buyer=%s
                       ORDER BY c.product_id,c.revision,c.sku_id""", (tenant,buyer))
        rows = cur.fetchall()
        if not rows:
            return None, []
        return rows[0][0], [(product, rev, sku, json.loads(pairs), qty, state)
                            for _, product, rev, sku, pairs, qty, state in rows if product is not None]


def view(db, tenant, buyer):
    """Show the stored selection. A current revision is not a promise of stock."""
    return snapshot(db, tenant, buyer)[1]


def reset(db, tenant, buyer, generation, *, after_clear=lambda: None):
    """Clear an explicitly identified active cart, not its committed add receipts."""
    if not db.get_autocommit() or db.server_status & SERVER_STATUS_IN_TRANS:
        raise ValueError("expected an idle autocommit connection")
    if any(type(value) is not int or not 0 < value < 2**64
           for value in (tenant, buyer, generation)):
        raise ValueError("expected positive integer identifiers")
    db.begin()
    try:
        with db.cursor() as cur:
            cur.execute("SELECT generation FROM cart_owner WHERE tenant=%s AND buyer=%s FOR UPDATE",
                        (tenant, buyer))
            row = cur.fetchone()
            if row != (generation,):
                db.rollback()
                return "no_cart" if row is None else "stale_cart"
            cur.execute("DELETE FROM cart_line WHERE tenant=%s AND buyer=%s", (tenant, buyer))
            after_clear()
            cur.execute("UPDATE cart_owner SET generation=generation+1 WHERE tenant=%s AND buyer=%s",
                        (tenant, buyer))
        db.commit()
        return "reset"
    except BaseException:
        with suppress(Exception):
            db.rollback()
        raise
