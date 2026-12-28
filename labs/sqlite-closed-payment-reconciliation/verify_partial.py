"""A missing close reason does not erase a known mismatch."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

from verify import Fact, SCHEMA, queue


def snapshot(db):
    with closing(sqlite3.connect(db)) as conn:
        orders = conn.execute("SELECT * FROM orders ORDER BY id").fetchall()
        routes = conn.execute("SELECT order_id, route FROM reconciliation ORDER BY order_id").fetchall()
        return orders, routes


def verify(db):
    with closing(sqlite3.connect(db, isolation_level=None)) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO orders VALUES (?, ?, 'CNY', 1990, ?, ?)", [
            ("a", "tx-a", "PENDING", 2), ("b", "tx-b", "PAID", 0),
            ("c", "tx-c", "PENDING", 1), ("d", "tx-d", "PENDING", 3),
        ])
    original, _ = snapshot(db)
    strong = Fact("a", "tx-a", "EXPIRED_UNPAID", "CNY", 1990)
    amount = Fact("a", "tx-a", amount_minor=1989)
    matching = Fact("a", "tx-a", amount_minor=1990)
    assert queue(db, matching) == "NEED_EVIDENCE"
    assert queue(db, strong) == "CHECK_UNPAID_CLOSE"
    assert queue(db, matching) == "CHECK_UNPAID_CLOSE"
    assert queue(db, amount, force_rollback=True) is None
    assert snapshot(db)[1] == [("a", "CHECK_UNPAID_CLOSE")]
    assert queue(db, amount) == "CONFLICT"
    assert queue(db, strong) == "CONFLICT"
    print("1990 vs 1989: rollback kept review; retry and replay CONFLICT")

    refund = Fact("b", "tx-b", "FULLY_REFUNDED", "CNY", 1990)
    assert queue(db, refund) == "CHECK_FULL_REFUND"
    assert queue(db, Fact("b", "tx-b", currency="CNY")) == "CHECK_FULL_REFUND"
    assert queue(db, Fact("b", "tx-b", currency="USD")) == "CONFLICT"
    assert queue(db, Fact("b", "tx-b")) == "CONFLICT"
    try:
        queue(db, Fact("c", "tx-a", currency="USD"))
    except ValueError as error:
        assert str(error) == "transaction identity mismatch"
    else:
        raise AssertionError("attached evidence to another trade")
    assert "c" not in dict(snapshot(db)[1])
    assert queue(db, Fact("c", "tx-c", amount_minor=1990.0)) == "CONFLICT"
    print("CNY vs USD: refund review blocked; wrong trade rejected; float blocked")

    gate = Barrier(2, timeout=5)

    def submit(fact):
        gate.wait()
        return queue(db, fact)

    facts = [Fact("d", "tx-d", "EXPIRED_UNPAID", "CNY", 1990),
             Fact("d", "tx-d", amount_minor=1989)]
    with ThreadPoolExecutor(2) as workers:
        first, second = workers.map(submit, facts)
    assert first in ("CHECK_UNPAID_CLOSE", "CONFLICT") and second == "CONFLICT"
    assert snapshot(db) == (original, [(key, "CONFLICT") for key in "abcd"])
    print("concurrent close and mismatch: one review row per order; orders and holds unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    with TemporaryDirectory() as tmp:
        verify(Path(tmp) / "review.db")
