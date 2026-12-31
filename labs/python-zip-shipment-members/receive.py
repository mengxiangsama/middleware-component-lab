"""Immutable receipts for single-source or carrier-scoped databases."""
import re

from verify import read_lines

SCHEMA = """
CREATE TABLE receipt(batch TEXT PRIMARY KEY NOT NULL);
CREATE TABLE shipment(tracking TEXT PRIMARY KEY NOT NULL, units INTEGER NOT NULL CHECK(units>0),
                      batch TEXT NOT NULL REFERENCES receipt(batch));
CREATE INDEX shipment_batch ON shipment(batch);
"""


CARRIER_SCHEMA = """
CREATE TABLE receipt(carrier TEXT NOT NULL, batch TEXT NOT NULL, PRIMARY KEY(carrier, batch));
CREATE TABLE shipment(carrier TEXT NOT NULL, tracking TEXT NOT NULL,
                      units INTEGER NOT NULL CHECK(units>0), batch TEXT NOT NULL,
                      PRIMARY KEY(carrier, tracking),
                      FOREIGN KEY(carrier, batch) REFERENCES receipt(carrier, batch));
CREATE INDEX shipment_batch ON shipment(carrier, batch);
"""


class Conflict(Exception):
    pass


def receive(db, path, batch):
    """Use an idle connection with isolation_level=None and foreign_keys=ON."""
    return _receive(db, path, batch, None)


def receive_carrier(db, path, batch, carrier):
    """Carrier comes from the trusted intake job, never from the uploaded file."""
    if not isinstance(carrier, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", carrier):
        raise ValueError("invalid carrier code")
    if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ValueError("enable foreign keys before intake")
    return _receive(db, path, batch, carrier)


def _receive(db, path, batch, carrier):
    lines = read_lines(path, batch, carrier=carrier)
    if not lines or any(not key.isascii() or not key.isdecimal() for key in lines):
        raise ValueError("expected nonempty shipment with ASCII numeric tracking IDs")
    scope = () if carrier is None else (carrier,)
    where = "batch=?" if not scope else "carrier=? AND batch=?"
    receipt_key = (*scope, batch)
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM receipt WHERE " + where, receipt_key).fetchone():
            old = dict(db.execute("SELECT tracking, units FROM shipment WHERE " + where, receipt_key))
            if old != lines:
                raise Conflict("changed batch")
            result = "replay"
        else:
            db.execute("INSERT INTO receipt VALUES (?,?)" if scope else "INSERT INTO receipt VALUES (?)",
                       receipt_key)
            insert = ("INSERT INTO shipment VALUES (?,?,?,?) ON CONFLICT(carrier,tracking) DO NOTHING"
                      if scope else "INSERT INTO shipment VALUES (?,?,?) ON CONFLICT(tracking) DO NOTHING")
            for key, units in lines.items():
                row = db.execute(insert, (*scope, key, units, batch))
                if row.rowcount != 1:
                    raise Conflict("tracking already received")
            result = "accepted"
        db.execute("COMMIT")
        return result
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
