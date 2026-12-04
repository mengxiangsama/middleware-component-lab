from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE shipment (id INTEGER PRIMARY KEY);
CREATE TABLE package (
    id INTEGER PRIMARY KEY,
    shipment_id INTEGER NOT NULL,
    FOREIGN KEY (shipment_id) REFERENCES shipment(id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX package_shipment_idx ON package(shipment_id);
"""


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise RuntimeError("foreign keys were not enabled on this connection")
        return db
    except BaseException:
        db.close()
        raise


def import_package_before_header(db, package_id: int, shipment_id: int, include_header: bool):
    db.execute("BEGIN")
    try:
        db.execute("INSERT INTO package VALUES (?, ?)", (package_id, shipment_id))
        if include_header:
            db.execute("INSERT INTO shipment VALUES (?)", (shipment_id,))
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
