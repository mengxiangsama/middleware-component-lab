"""One trusted source, one non-reusable tracking namespace, immutable receipts."""
from verify import read_lines

SCHEMA = """
CREATE TABLE receipt(batch TEXT PRIMARY KEY NOT NULL);
CREATE TABLE shipment(tracking TEXT PRIMARY KEY NOT NULL, units INTEGER NOT NULL CHECK(units>0),
                      batch TEXT NOT NULL REFERENCES receipt(batch));
CREATE INDEX shipment_batch ON shipment(batch);
"""


class Conflict(Exception):
    pass


def receive(db, path, batch):
    """Use an idle connection with isolation_level=None and foreign_keys=ON."""
    lines = read_lines(path, batch)
    if not lines or any(not key.isascii() or not key.isdecimal() for key in lines):
        raise ValueError("expected nonempty shipment with ASCII numeric tracking IDs")
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM receipt WHERE batch=?", (batch,)).fetchone():
            old = dict(db.execute("SELECT tracking, units FROM shipment WHERE batch=?", (batch,)))
            if old != lines:
                raise Conflict("changed batch")
            result = "replay"
        else:
            db.execute("INSERT INTO receipt VALUES (?)", (batch,))
            for key, units in lines.items():
                row = db.execute("INSERT INTO shipment VALUES (?,?,?) ON CONFLICT(tracking) DO NOTHING",
                                 (key, units, batch))
                if row.rowcount != 1:
                    raise Conflict("tracking already received")
            result = "accepted"
        db.execute("COMMIT")
        return result
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
