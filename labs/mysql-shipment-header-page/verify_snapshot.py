"""Contrast shipment pagination snapshots under interleaved writer commits."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

PAGE = Path(__file__).with_name("page.sql").read_text()


def read(cur, sql, params=None):
    cur.execute(sql, params)
    return cur.fetchall()


def seed(writer):
    with writer.cursor() as cur:
        writer.begin()
        try:
            cur.execute("DELETE FROM tracking")
            cur.execute("DELETE FROM shipment")
            cur.execute("""INSERT INTO shipment VALUES
                (101,'2026-12-11 09:00:00',400),(102,'2026-12-11 10:00:00',800)""")
            cur.execute("INSERT INTO tracking VALUES (1,101,'A'),(2,102,'B')")
            writer.commit()
        except BaseException:
            writer.rollback()
            raise


def interleave(cur, writer):
    total = read(cur, "SELECT COUNT(*), SUM(fee_cent) FROM shipment")[0]
    # Insert a new dispatch after count, before the page headers.
    with writer.cursor() as out:
        writer.begin()
        out.execute("INSERT INTO shipment VALUES (103,'2026-12-11 11:00:00',500)")
        out.execute("INSERT INTO tracking VALUES (3,103,'C')")
        writer.commit()

    heads = read(cur, "SELECT id,fee_cent FROM shipment ORDER BY created_at DESC,id DESC LIMIT 5")
    # A new tracking label arrives after headers, before bulk detail reads.
    with writer.cursor() as out:
        writer.begin()
        out.execute("UPDATE shipment SET fee_cent=1000 WHERE id=102")
        out.execute("UPDATE tracking SET tracking_no='B-new' WHERE id=2")
        writer.commit()

    ids = [row[0] for row in heads]
    placeholders = ",".join(["%s"] * len(ids))
    children = read(cur, "SELECT shipment_id,tracking_no FROM tracking WHERE shipment_id IN "
                    f"({placeholders}) ORDER BY shipment_id DESC,id", tuple(ids))
    return (total, heads, children)


def exercise(cfg, _data):
    with (closing(pymysql.connect(**cfg)) as reader, reader.cursor() as inp,
          closing(pymysql.connect(**cfg)) as writer, writer.cursor() as out):
        assert read(inp, "SELECT VERSION()") == (("8.0.46",),)
        assert read(inp, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        out.execute("CREATE DATABASE shipment_snapshot")
        for cur in (inp, out):
            cur.execute("USE shipment_snapshot")
        out.execute("""CREATE TABLE shipment (
            id INT PRIMARY KEY, created_at DATETIME NOT NULL, fee_cent INT NOT NULL,
            INDEX timeline (created_at DESC,id DESC)) ENGINE=InnoDB""")
        out.execute("""CREATE TABLE tracking (
            id INT PRIMARY KEY, shipment_id INT NOT NULL, tracking_no VARCHAR(16) NOT NULL,
            INDEX shipment_tracking (shipment_id,tracking_no),
            FOREIGN KEY (shipment_id) REFERENCES shipment(id)) ENGINE=InnoDB""")
        for mode in ("autocommit", "READ COMMITTED", "REPEATABLE READ"):
            seed(writer)
            if mode != "autocommit":
                inp.execute("SET TRANSACTION ISOLATION LEVEL " + mode)
                inp.execute("START TRANSACTION " + (
                    "WITH CONSISTENT SNAPSHOT, READ ONLY" if mode == "REPEATABLE READ" else "READ ONLY"))
            try:
                actual = interleave(inp, writer)
                if mode == "REPEATABLE READ":
                    assert actual == ((2, 1200), ((102, 800), (101, 400)),
                                      ((102, "B"), (101, "A"))), actual
                else:
                    assert actual == ((2, 1200), ((103, 500), (102, 800), (101, 400)),
                                      ((103, "C"), (102, "B-new"), (101, "A"))), actual
            finally:
                reader.rollback()

            # With no reader-side transaction left open, a new statement observes both commits.
            fresh = read(inp, PAGE, {"offset": 0, "size": 5, "tracking": None})
            assert [(row[0], row[2], row[3], row[4]) for row in fresh] == [
                (103, "C", 3, 1900), (102, "B-new", 3, 1900), (101, "A", 3, 1900)], fresh
            print(mode, actual, "fresh single statement: 3 shipments at 1900 cents")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
