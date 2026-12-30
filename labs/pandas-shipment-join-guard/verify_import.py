"""Exercise parallel imports, conflicting overlaps and committed replays."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from import_lines import ingest, initialize
from verify import HEADERS, LINES, rejects


def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("""
            SELECT carrier, order_ref, shipment_id, line_ref, sku, units
            FROM orders LEFT JOIN outbound USING(carrier, order_ref)
            ORDER BY carrier, order_ref, line_ref
        """).fetchall()


def run(path):
    initialize(path)
    gate = Barrier(2)

    def submit(_):
        gate.wait(timeout=5)
        return ingest(path, LINES, HEADERS)

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, range(2))) == [0, 3]
    # Reconnect with the original input.
    assert ingest(path, LINES, HEADERS) == 0
    original = snapshot(path)
    assert len(original) == 3 and sum(r[-1] for r in original) == 4
    print("parallel inserts: 0 + 3; replay: 0; persisted: 3 lines / 4 units")

    header, first, *_ = LINES.splitlines()
    extra = "C,000123,000123-1,SKU-GREEN,3"
    batch = "\n".join([header, extra, first])
    heads = HEADERS + "C,000123,000700-C"
    for changed in (batch.replace("RED", "BLUE"), batch.replace("RED,2", "RED,5")):
        rejects(lambda: ingest(path, changed, heads), ValueError, "line conflict")
        assert snapshot(path) == original
    new_line = batch.replace("A,000123,000123-1", "A,000123,000123-3")
    rejects(lambda: ingest(path, new_line, heads.replace("800-A", "801-A")),
            ValueError, "shipment conflict")
    assert snapshot(path) == original
    with closing(sqlite3.connect(path)) as holder:
        holder.execute("BEGIN IMMEDIATE")
        rejects(lambda: ingest(path, batch, heads, timeout=0), sqlite3.OperationalError, "locked")
        assert snapshot(path) == original
        holder.rollback()
    ingest(path, batch, heads)  # Commit succeeded, caller has no result.
    assert ingest(path, batch, heads) == 0
    final = snapshot(path)
    assert final == original + [("C", "000123", "000700-C", "000123-1", "SKU-GREEN", 3)]
    print("SKU, units, shipment conflicts rolled back; busy retry: 4 lines / 7 units")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        run(Path(folder) / "outbound.db")
