#!/usr/bin/env python3
import argparse
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import tempfile

INITIAL_ORDERS = [(101, "PAID", 1200), (102, "PENDING", 800)]
LATER_ORDERS = [(101, "SHIPPED", 1200), (102, "PENDING", 800), (103, "PACKED", 500)]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run_litestream(binary, *arguments):
    command = [binary, *map(str, arguments)]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=30)
    require(result.returncode == 0, f"Litestream {arguments[0]} failed:\n{result.stdout}")
    return result.stdout.strip()


def orders_in(connection):
    return connection.execute(
        "SELECT order_id, status, amount_cents FROM shipment_orders ORDER BY order_id"
    ).fetchall()


def restore(binary, replica, destination, expected_orders):
    require(not destination.exists(), f"Restore target already exists: {destination}")
    run_litestream(binary, "restore", "-o", destination, replica)
    require(destination.is_file(), f"Litestream did not produce {destination}")
    with closing(sqlite3.connect(destination.as_uri() + "?mode=ro", uri=True)) as restored:
        integrity = restored.execute("PRAGMA integrity_check").fetchall()
        require(integrity == [("ok",)], f"Restored database failed integrity_check: {integrity}")
        actual = orders_in(restored)
        require(actual == expected_orders, f"Unexpected orders in {destination.name}: {actual}")
        return actual


def initialize(writer):
    mode = writer.execute("PRAGMA journal_mode = WAL").fetchone()
    require(mode == ("wal",), f"SQLite did not enter WAL mode: {mode}")
    writer.execute("PRAGMA synchronous = FULL")
    writer.execute("PRAGMA fullfsync = ON")
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    with writer:
        writer.execute("""
            CREATE TABLE shipment_orders (
                order_id INTEGER PRIMARY KEY,
                status TEXT NOT NULL,
                amount_cents INTEGER NOT NULL
            )
        """)
        writer.executemany("INSERT INTO shipment_orders VALUES (?, ?, ?)", INITIAL_ORDERS)
    result = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    require(result == (0, 0, 0), f"Could not checkpoint the initial orders: {result}")


def update_orders(writer):
    with writer:
        writer.execute("UPDATE shipment_orders SET status = 'SHIPPED' WHERE order_id = 101")
        writer.execute("INSERT INTO shipment_orders VALUES (103, 'PACKED', 500)")
    writer.execute("BEGIN")
    writer.execute("UPDATE shipment_orders SET status = 'CANCELLED' WHERE order_id = 101")
    writer.execute("INSERT INTO shipment_orders VALUES (104, 'CANCELLED', 300)")
    writer.rollback()
    require(orders_in(writer) == LATER_ORDERS, "Unexpected source rows after commit and rollback")


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


def verify(binary, root):
    primary = root / "primary"
    primary.mkdir()
    source = primary / "orders.sqlite"
    replica = (root / "replica").as_uri()
    recovery = root / "recovery"
    recovery.mkdir()
    print(f"Litestream {run_litestream(binary, 'version')} | SQLite {sqlite3.sqlite_version}")

    with closing(sqlite3.connect(source, timeout=1)) as writer:
        initialize(writer)
        run_litestream(binary, "replicate", "-once", "-force-snapshot", source, replica)
        first = restore(binary, replica, recovery / "initial.sqlite", INITIAL_ORDERS)
        print(f"First restore: {first}")

        main_before = file_digest(source)
        update_orders(writer)
        wal = source.with_name(source.name + "-wal")
        require(wal.is_file() and wal.stat().st_size > 32, "The source WAL has no frames")
        require(file_digest(source) == main_before, "The later commit already changed the source database file")
        print("Later committed orders visible through SQLite while the main file is unchanged")

        run_litestream(binary, "replicate", "-once", source, replica)

    primary.rename(root / "offline-primary")
    require(not source.exists() and not wal.exists(), "Source database files remain at their original paths")
    latest = restore(binary, replica, recovery / "latest.sqlite", LATER_ORDERS)
    print(f"Latest restore with primary offline: {latest}")
    print("Both integrity_check results: ok. Rolled-back order 104 is absent.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replicate and restore SQLite shipment orders with Litestream")
    parser.add_argument("--litestream", default="litestream", help="Path to the Litestream executable")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="litestream-orders-") as temporary:
        verify(args.litestream, Path(temporary))
