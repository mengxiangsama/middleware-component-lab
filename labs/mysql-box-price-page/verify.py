"""Compare sorting before LIMIT, compound continuation and refresh in isolated MySQL."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import runpy
import signal
import sys

import pymysql


HERE = Path(__file__).resolve().parent
CORE = runpy.run_path(str(HERE.parent / "mysql-commission-settlement/verify.py"))
query = CORE["execute"]
page_sql = (HERE / "page.sql").read_text()


def page(conn, viewer, after=None):
    status, price, box_id = after if after is not None else (None, None, None)
    return query(conn, page_sql, (viewer, status, status, status, price,
                                  status, price, box_id, 2))


def ids(rows):
    return [r[0] for r in rows]


def cursor(row):
    return row[1], row[2], row[0]


def seed(config, data):
    with closing(pymysql.connect(**config)) as connection:
        version, directory, address, isolation = query(connection,
            "SELECT VERSION(),@@datadir,@@bind_address,@@transaction_isolation")[0]
        assert version == "8.0.46" and Path(directory) == data and address == "127.0.0.1"
        assert isolation == "REPEATABLE-READ"
        assert query(connection, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        query(connection, "CREATE DATABASE lab")
        query(connection, "USE lab")
        query(connection, """CREATE TABLE box_catalog (
          box_id BIGINT NOT NULL PRIMARY KEY,
          status_order TINYINT NOT NULL,
          visible TINYINT NOT NULL,
          base_price DECIMAL(10,2) NOT NULL CHECK (base_price >= 0),
          promo_price DECIMAL(10,2) NULL,
          CHECK (promo_price BETWEEN 0 AND base_price)
        ) ENGINE=InnoDB""")
        query(connection, """CREATE TABLE visitor_quote (
          viewer_id BIGINT NOT NULL,
          box_id BIGINT NOT NULL,
          eligible_price DECIMAL(10,2) NOT NULL CHECK (eligible_price >= 0),
          PRIMARY KEY (viewer_id, box_id)
        ) ENGINE=InnoDB""")
        query(connection, """INSERT INTO box_catalog VALUES
          (21,0,1,10.00,NULL),(31,0,1,10.00,NULL),(11,0,1,15.00,10.50),
          (41,0,1,15.00,NULL),(51,1,1,1.00,NULL),(61,0,0,25.00,NULL)""")
        query(connection, """INSERT INTO visitor_quote VALUES
          (101,11,9.00),(101,61,0.00),(102,41,0.00),(102,21,11.00)""")
        query(connection, """CREATE TABLE listing_generation (
          scope_id TINYINT PRIMARY KEY, generation BIGINT NOT NULL
        ) ENGINE=InnoDB""")
        query(connection, "INSERT INTO listing_generation VALUES (1,1)")
    return dict(config, database="lab")


def run(config, data):
    cfg = seed(config, data)
    with (closing(pymysql.connect(**cfg)) as reader,
          closing(pymysql.connect(**cfg)) as writer,
          closing(pymysql.connect(**cfg)) as fresh):
        bad = query(reader, """WITH prematurely_paged AS (
            SELECT * FROM box_catalog WHERE visible = 1
            ORDER BY status_order, COALESCE(promo_price,base_price), box_id LIMIT 2
          )
          SELECT b.box_id FROM prematurely_paged b
          LEFT JOIN visitor_quote q ON q.viewer_id = %s AND q.box_id = b.box_id
          ORDER BY b.status_order,
            LEAST(COALESCE(b.promo_price,b.base_price),
                  COALESCE(q.eligible_price,b.promo_price,b.base_price)), b.box_id""", (101,))
        assert ids(bad) == [21, 31]
        assert ids(page(reader, None)) == [21, 31]
        zero = page(reader, 102)
        assert ids(zero) == [41, 21] and zero[0][2:] == (Decimal("0.00"), "MEMBER_COUPON")
        assert zero[1][2:] == (Decimal("10.00"), "PUBLIC")
        query(reader, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        try:
            first = page(reader, 101)
            assert ids(first) == [11, 21] and first[0][2:] == (Decimal("9.00"), "MEMBER_COUPON")
            after = cursor(first[-1])
            # Move one already-shown box downward and a not-yet-shown one upward.
            query(writer, "START TRANSACTION")
            query(writer, "DELETE FROM visitor_quote WHERE viewer_id=101 AND box_id=11")
            query(writer, "INSERT INTO visitor_quote VALUES (101,41,2.00)")
            writer.commit()
            old_next = page(reader, 101, after)
            old_end = page(reader, 101, cursor(old_next[-1]))
            assert ids(old_next) == [31, 41] and ids(old_end) == [51]
            assert page(reader, 101, cursor(old_end[-1])) == ()
        finally:
            reader.rollback()
        mixed = page(fresh, 101, after)
        reset = page(fresh, 101)
        assert ids(mixed) == [31, 11]  # 11 repeats, 41 would be lost using the old cursor.
        assert ids(reset) == [41, 21]
        assert ids(page(fresh, None)) == [21, 31]
        version = query(fresh, "SELECT VERSION()")[0][0]
        print(f"MySQL {version} / InnoDB / loopback TLS")
        print("premature LIMIT [21,31]; viewer 101 correct [11,21]; viewer 102 [41:0.00,21:10.00]")
        print("one snapshot [11,21] -> [31,41] -> [51]; live old cursor [31,11]; refresh [41,21]")
        print("PASS status, equal-price tie, hidden box, viewer quote, concurrent revision")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, CORE["interrupt"])
    CORE["main"](*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
