"""Run the fixed two-SPU price publication in an isolated real MySQL."""
import signal
import sys
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pymysql
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
DISPLAY = (HERE / "display-price.sql").read_text()


def query(conn, sql, args=()):
    with conn.cursor() as cursor:
        cursor.execute(sql, args)
        return cursor.fetchall() if cursor.description else cursor.rowcount


def snapshot(conn):
    generation, = query(conn, "SELECT generation FROM price_catalog_revision WHERE scope_id=1")
    prices = query(conn, DISPLAY)
    return generation[0], tuple(price for _, price in prices)


def publish(conn, changes, staged=lambda: None):
    """Apply one bounded batch; a stale member aborts every change."""
    ids = [row[0] for row in changes]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("require non-empty unique SKU IDs")
    conn.begin()
    try:
        if not query(conn, "SELECT generation FROM price_catalog_revision WHERE scope_id=1 FOR UPDATE"):
            raise RuntimeError("missing list generation")
        for sku, expected, new_spu, price in sorted(changes):
            if query(conn, """
                UPDATE sku SET spu_id=%s, mall_price=%s, price_state='PUBLISHED', rev=rev+1
                WHERE id=%s AND rev=%s AND mall_status=1
                """, (new_spu, price, sku, expected)) != 1:
                conn.rollback()
                return False
        query(conn, "UPDATE price_catalog_revision SET generation=generation+1 WHERE scope_id=1")
        staged()
        conn.commit()
        return True
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader, \
         closing(pymysql.connect(**cfg)) as old_request:
        query(writer, "CREATE DATABASE price_batch")
        for conn in (writer, reader, old_request):
            conn.select_db("price_batch")
        query(writer, "CREATE TABLE spu (id INT PRIMARY KEY) ENGINE=InnoDB")
        query(writer, """
            CREATE TABLE sku (
                id INT PRIMARY KEY, spu_id INT NOT NULL,
                mall_price DECIMAL(10,2) NOT NULL CHECK (mall_price >= 0),
                mall_status BOOLEAN NOT NULL, price_state VARCHAR(12) NOT NULL,
                rev INT NOT NULL, FOREIGN KEY (spu_id) REFERENCES spu(id)
            ) ENGINE=InnoDB
            """)
        for statement in (HERE / "generation.sql").read_text().split(";"):
            if statement.strip():
                query(writer, statement)
        query(writer, "INSERT INTO spu VALUES (1),(2)")
        query(writer, "INSERT INTO sku VALUES (10,1,5,1,'PUBLISHED',1),(11,1,20,1,'PUBLISHED',1),"
                      "(20,2,7,1,'PUBLISHED',1),(21,2,30,1,'PUBLISHED',1)")
        baseline = (1, (Decimal("5.00"), Decimal("7.00")))
        final = (2, (Decimal("8.00"), Decimal("9.00")))
        changes = [(10, 1, 2, 9), (20, 1, 1, 8)]
        assert snapshot(reader) == baseline

        # Control: one transaction per row exposes the intermediate catalogue.
        assert publish(writer, changes[:1])
        mixed = (2, (Decimal("20.00"), Decimal("7.00")))
        assert snapshot(reader) == mixed
        print("separate publish: generation=2, minimums=20.00/7.00 (mixed)")

        # Reset only these isolated fixtures for the atomic run.
        writer.begin()
        query(writer, "UPDATE sku SET spu_id=1,mall_price=5,rev=1 WHERE id=10")
        query(writer, "UPDATE price_catalog_revision SET generation=1 WHERE scope_id=1")
        writer.commit()

        def versions(conn):
            return query(conn, "SELECT id,spu_id,mall_price,rev FROM sku WHERE id IN (10,20) ORDER BY id")

        initial_rows = versions(reader)
        assert not publish(writer, [changes[0], (20, 0, 1, 8)])
        assert snapshot(reader) == baseline and versions(reader) == initial_rows
        print("stale second row: both SKU rows and generation unchanged")

        query(old_request, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        query(old_request, "START TRANSACTION READ ONLY")
        assert snapshot(old_request) == baseline

        def before_commit():
            assert snapshot(writer) == final
            assert snapshot(reader) == baseline

        assert publish(writer, changes, staged=before_commit)
        assert snapshot(old_request) == baseline
        old_request.commit()
        assert snapshot(reader) == final
        moved = ((10, 2, Decimal("9.00"), 2), (20, 1, Decimal("8.00"), 2))
        assert versions(reader) == moved
        assert not publish(writer, changes)
        assert snapshot(reader) == final and versions(reader) == moved
        print("atomic publish: outside still 5.00/7.00 before commit; new read 8.00/9.00 at generation=2")
        print("repeatable read keeps old pair; stale replay does not change rows or advance generation")
        print("MySQL", query(writer, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
