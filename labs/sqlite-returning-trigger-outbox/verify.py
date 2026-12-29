from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

SCHEMA = """
CREATE TABLE sku_pack (sku TEXT PRIMARY KEY, pieces_per_pack INTEGER NOT NULL);
INSERT INTO sku_pack VALUES ('000042', 4);

CREATE TABLE shipment_line (
    id INTEGER PRIMARY KEY,
    shipment_no TEXT NOT NULL UNIQUE,
    sku TEXT NOT NULL REFERENCES sku_pack(sku),
    packs INTEGER NOT NULL CHECK (packs > 0),
    pieces INTEGER NOT NULL DEFAULT 0
);
CREATE TRIGGER compute_pieces AFTER INSERT ON shipment_line
BEGIN
    UPDATE shipment_line
    SET pieces = NEW.packs * (SELECT pieces_per_pack FROM sku_pack WHERE sku = NEW.sku)
    WHERE id = NEW.id;
END;
CREATE TABLE outbox (
    line_id INTEGER PRIMARY KEY REFERENCES shipment_line(id),
    pieces INTEGER NOT NULL
);
CREATE TABLE delivery_receipt (
    line_id INTEGER PRIMARY KEY REFERENCES shipment_line(id),
    confirmation TEXT NOT NULL UNIQUE,
    pieces INTEGER NOT NULL CHECK (pieces > 0)
);
"""


def connect(path):
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def capture(writer, reader, shipment, *, reread):
    writer.execute("BEGIN")
    try:
        with closing(writer.execute(
            "INSERT INTO shipment_line(shipment_no, sku, packs) VALUES (?, ?, ?) RETURNING id, pieces",
            (shipment, "000042", 3),
        )) as cursor:
            rows = cursor.fetchall()
        check(len(rows), 1)
        line_id, bound = rows[0]
        (actual,) = writer.execute("SELECT pieces FROM shipment_line WHERE id=?", (line_id,)).fetchone()
        check((bound, actual), (0, 12))
        writer.execute("INSERT INTO outbox VALUES (?, ?)", (line_id, actual if reread else bound))
        check(reader.execute(
            "SELECT count(*) FROM outbox WHERE line_id=?", (line_id,)
        ).fetchone(), (0,))
        writer.execute("COMMIT")
    except BaseException:
        if writer.in_transaction:
            writer.execute("ROLLBACK")
        raise

    return reader.execute("""
        SELECT l.shipment_no, l.sku, l.pieces, o.pieces
        FROM shipment_line AS l JOIN outbox AS o ON o.line_id = l.id WHERE l.id=?
    """, (line_id,)).fetchone()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="sqlite-returning-trigger-") as d:
        path = Path(d) / "shipments.db"
        with closing(connect(path)) as writer, closing(connect(path)) as reader:
            writer.executescript(SCHEMA)
            naive = capture(writer, reader, "000031", reread=False)
            fixed = capture(writer, reader, "000032", reread=True)
            check(naive, ("000031", "000042", 12, 0))
            check(fixed, ("000032", "000042", 12, 12))
            check(reader.execute("PRAGMA foreign_key_check").fetchall(), [])
            print(f"PASS SQLite {sqlite3.sqlite_version}: direct={naive} reread={fixed}")
