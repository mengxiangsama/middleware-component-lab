"""Persist overlapping outbound extracts in one local SQLite database."""
import sqlite3
from contextlib import closing

from verify import KEYS, checked_merge, read


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS orders(
                carrier TEXT, order_ref TEXT, shipment_id TEXT NOT NULL,
                PRIMARY KEY(carrier, order_ref)
            ) STRICT;
            CREATE TABLE IF NOT EXISTS outbound(
                carrier TEXT, order_ref TEXT, line_ref TEXT,
                sku TEXT NOT NULL, units INTEGER NOT NULL CHECK(units > 0),
                PRIMARY KEY(carrier, order_ref, line_ref),
                FOREIGN KEY(carrier, order_ref) REFERENCES orders
            ) STRICT;
        """)


def ingest(path, lines_csv, headers_csv, timeout=5):
    lines = read(lines_csv, KEYS + ["line_ref", "sku"])
    headers = read(headers_csv, KEYS + ["shipment_id"])
    if (list(lines) != KEYS + ["line_ref", "sku", "units"]
            or list(headers) != KEYS + ["shipment_id"] or lines.empty):
        raise ValueError("unexpected feed")
    batch = checked_merge(lines, headers)
    added = 0
    with closing(sqlite3.connect(path, timeout=timeout, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            for row in batch.itertuples(index=False):
                order = (row.carrier, row.order_ref)
                key = (*order, row.line_ref)
                payload = (row.sku, int(row.units))
                if any(not isinstance(x, str) or not x.strip() or chr(0) in x
                       for x in (*key, row.sku, row.shipment_id)):
                    raise ValueError("invalid identity")
                head = db.execute(
                    "SELECT shipment_id FROM orders WHERE carrier=? AND order_ref=?", order
                ).fetchone()
                if head is None:
                    db.execute("INSERT INTO orders VALUES(?,?,?)", (*order, row.shipment_id))
                elif head != (row.shipment_id,):
                    raise ValueError("shipment conflict")
                old = db.execute(
                    "SELECT sku, units FROM outbound WHERE carrier=? AND order_ref=? AND line_ref=?",
                    key,
                ).fetchone()
                if old is None:
                    db.execute("INSERT INTO outbound VALUES(?,?,?,?,?)", (*key, *payload))
                    added += 1
                elif old != payload:
                    raise ValueError("line conflict")
    return added
