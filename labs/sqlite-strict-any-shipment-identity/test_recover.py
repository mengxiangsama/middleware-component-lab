"""File-backed SQLite WAL and separately approved original IDs."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3

from recover import publish

SCHEMA = """
CREATE TABLE legacy(source_row INTEGER PRIMARY KEY,tracking ANY,fee_cents INTEGER NOT NULL);
CREATE TABLE legacy_parcel(parcel_id INTEGER PRIMARY KEY,source_row INTEGER NOT NULL REFERENCES legacy);
CREATE TABLE canonical_shipment(source_row INTEGER PRIMARY KEY,
 tracking TEXT NOT NULL UNIQUE,fee_cents INTEGER NOT NULL) STRICT;
CREATE TABLE canonical_parcel(parcel_id INTEGER PRIMARY KEY,
 tracking TEXT NOT NULL REFERENCES canonical_shipment(tracking)) STRICT;
INSERT INTO legacy VALUES (51,'000042',1200),(52,'42',900);
INSERT INTO legacy_parcel VALUES (701,51),(702,52),(703,51);
INSERT INTO canonical_shipment VALUES (40,'0011',1400);
INSERT INTO canonical_parcel VALUES (601,'0011');
"""
MANIFEST = [(51,"000042",1200),(52,"42",900)]


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def rejected(f, kind, contains):
    try:
        f()
    except kind as error:
        if contains not in str(error):
            raise
    else:
        raise AssertionError(f"expected: {contains}")


def state(db):
    return (db.execute("SELECT * FROM canonical_shipment ORDER BY source_row").fetchall(),
            db.execute("SELECT * FROM canonical_parcel ORDER BY parcel_id").fetchall())


def run(w, reader):
    w.executescript(SCHEMA)
    check(w.execute("SELECT typeof(tracking),tracking FROM legacy ORDER BY source_row").fetchall(),
          [("integer",42),("integer",42)])
    old = ([(40,"0011",1400)],[(601,"0011")])
    new = (MANIFEST,[(701,"000042"),(702,"42"),(703,"000042")])
    rejected(lambda: publish(w, MANIFEST[:1]),ValueError,"coverage")
    rejected(lambda: publish(w, [(51,"42",1200),(52,"42",900)]),ValueError,"distinct")
    rejected(lambda: publish(w, [(51,"424",1200),(52,"42",900)]),ValueError,"does not match")
    rejected(lambda: publish(w, [(51,"000042",900),(52,"42",1200)]),ValueError,"does not match")
    check(state(reader),old)

    def fail():
        check(state(reader),old)
        raise RuntimeError("injected before commit")

    rejected(lambda: publish(w, MANIFEST,before_commit=fail),RuntimeError,"before commit")
    check(state(reader),old)
    reader.execute("BEGIN IMMEDIATE")
    try:
        rejected(lambda: publish(w, MANIFEST),sqlite3.OperationalError,"locked")
        check(state(reader),old)
    finally:
        reader.execute("ROLLBACK")
    # Hold a WAL read snapshot over the successful rebuild.
    reader.execute("BEGIN")
    check(state(reader),old)
    publish(w, MANIFEST)
    check(state(reader),old)
    reader.execute("COMMIT")
    check(state(reader),new)
    check(w.execute("SELECT SUM(fee_cents) FROM canonical_shipment").fetchone(),(2100,))
    publish(w, list(reversed(MANIFEST)))
    check(state(reader),new)
    print(f"SQLite {sqlite3.sqlite_version} WAL: legacy integers both 42; recovered '000042' and '42' with 3 parcel links")
    print("partial/ambiguous/wrong rows, blocked writer and injected rollback kept old 1400; successful report 2100")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="carrier-text-identity-") as tmp:
        path = Path(tmp)/"shipment.sqlite"
        def connect():
            conn=sqlite3.connect(path,timeout=0,isolation_level=None)
            conn.execute("PRAGMA foreign_keys=ON")
            return conn
        with closing(connect()) as writer, closing(connect()) as reader:
            check(writer.execute("PRAGMA journal_mode=WAL").fetchone(),("wal",))
            run(writer,reader)
