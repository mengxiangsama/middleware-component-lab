"""One immutable shipment per number, on a dedicated SQLite connection."""
from contextlib import closing


class RequestConflict(Exception):
    """The number was already accepted with different input."""


class ReceiptMismatch(Exception):
    """Reconcile the stored line and event before accepting a retry."""


def _read_receipt(db, number):
    return db.execute("""
        SELECT l.id, l.sku, l.packs, l.pieces,
               CASE WHEN o.line_id IS NULL THEN r.pieces
                    WHEN r.line_id IS NULL THEN o.pieces END
          FROM shipment_line AS l LEFT JOIN outbox AS o ON o.line_id = l.id
          LEFT JOIN delivery_receipt AS r ON r.line_id = l.id
         WHERE l.shipment_no = ?
    """, (number,)).fetchone()


def _record(db, number, sku, packs):
    row = _read_receipt(db, number)
    if row is None:
        with closing(db.execute("""
            INSERT INTO shipment_line(shipment_no, sku, packs)
            VALUES (?, ?, ?) RETURNING id
        """, (number, sku, packs))) as cursor:
            [(line_id,)] = cursor.fetchall()
        # The AFTER INSERT trigger has now applied the pack size.
        db.execute("""
            INSERT INTO outbox(line_id, pieces)
            SELECT id, pieces FROM shipment_line WHERE id = ?
        """, (line_id,))
        row = _read_receipt(db, number)

    if row is None:
        raise ReceiptMismatch(number)
    line_id, original_sku, original_packs, pieces, event_pieces = row
    if original_sku != sku or original_packs != packs:
        raise RequestConflict(number)
    if (type(pieces) is not int or pieces <= 0
            or type(event_pieces) is not int or pieces != event_pieces):
        raise ReceiptMismatch(number)
    return line_id, pieces


def register(db, number, sku, packs):
    """Return committed (line_id, pieces). Retry uncertain outcomes with identical input."""
    if not isinstance(number, str) or not number or not isinstance(sku, str) or not sku:
        raise ValueError("shipment number and SKU must be nonempty strings")
    if type(packs) is not int or not 1 <= packs <= 2**63 - 1:
        raise ValueError("packs must be a positive SQLite integer")

    db.execute("BEGIN IMMEDIATE")
    try:
        receipt = _record(db, number, sku, packs)
        db.execute("COMMIT")
        return receipt
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def archive_confirmed(db, number, expected_line, expected_pieces, confirmation):
    """Caller has independently verified an acknowledgement for this exact event."""
    if (type(expected_line) is not int or type(expected_pieces) is not int
            or not isinstance(confirmation, str) or not confirmation.strip()
            or confirmation != confirmation.strip()):
        raise ValueError("invalid confirmation")
    db.execute("BEGIN IMMEDIATE")
    try:
        row = _read_receipt(db, number)
        if (row is None or row[0] != expected_line or row[3] != expected_pieces
                or row[4] != expected_pieces or expected_pieces <= 0):
            raise ReceiptMismatch(number)
        prior = db.execute("SELECT confirmation FROM delivery_receipt WHERE line_id=?",
                           (expected_line,)).fetchone()
        if prior is None:
            db.execute("INSERT INTO delivery_receipt(line_id, confirmation, pieces) VALUES (?, ?, ?)",
                       (expected_line, confirmation, expected_pieces))
            if db.execute("DELETE FROM outbox WHERE line_id=?", (expected_line,)).rowcount != 1:
                raise ReceiptMismatch(number)
        elif prior != (confirmation,):
            raise ReceiptMismatch(number)
        db.execute("COMMIT")
        return prior is None
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
