"""Recover textual identities from an independent manifest, never from int padding."""
import re

TRACKING = re.compile(r"[0-9]{1,30}")


def publish(db, manifest, *, before_commit=lambda: None):
    """manifest: approved triples of (stable source row, original text ID, fee cents)."""
    if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ValueError("enable foreign keys before publish")
    approved = {}
    for row, tracking, fee in manifest:
        if (type(row) is not int or row <= 0 or row in approved or type(tracking) is not str
                or not TRACKING.fullmatch(tracking) or type(fee) is not int or fee < 0):
            raise ValueError("invalid approved row")
        approved[row] = tracking, fee
    if not approved or len({item[0] for item in approved.values()}) != len(approved):
        raise ValueError("approved IDs must be distinct and nonempty")

    db.execute("BEGIN IMMEDIATE")
    try:
        old = db.execute("SELECT source_row,tracking,fee_cents FROM legacy ORDER BY source_row").fetchall()
        if set(approved) != {row for row, _, _ in old}:
            raise ValueError("approved source coverage mismatch")
        for row, stored, fee in old:
            tracking, expected_fee = approved[row]
            # Only exact legacy text and numeric INTEGER under the digits-only contract
            # are reproducible. A legacy REAL may already have lost more information.
            if (fee != expected_fee or
                not ((type(stored) is int and stored == int(tracking))
                     or (type(stored) is str and stored == tracking))):
                raise ValueError(f"legacy row {row} does not match approved original")
        db.execute("DELETE FROM canonical_parcel")
        db.execute("DELETE FROM canonical_shipment")
        db.executemany("INSERT INTO canonical_shipment VALUES (?,?,?)",
                       [(row, approved[row][0], fee) for row, _, fee in old])
        db.execute("""
          INSERT INTO canonical_parcel (parcel_id, tracking)
          SELECT p.parcel_id, s.tracking FROM legacy_parcel p
            JOIN canonical_shipment s USING (source_row)
        """)
        expected = sorted((parcel, approved[row][0]) for parcel,row in
                          db.execute("SELECT parcel_id,source_row FROM legacy_parcel"))
        actual = db.execute("SELECT parcel_id,tracking FROM canonical_parcel ORDER BY parcel_id").fetchall()
        if actual != expected or db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("parcel identity mismatch")
        before_commit()
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
