"""Reconcile disjoint acquisition counts against the existing daily report."""
from pathlib import Path

import duckdb

from replay import first_changes, first_products, load_batch, report
from verify_replay import DAY, END, MICROSECOND, MIDNIGHT, T1, T2, T3, rejects


def verify(db, batch, before, after):
    rows = first_products(db, batch, DAY, END)
    daily = report(db, batch, DAY, END)
    assert [(r[0], r[1]) for r in rows] == [(r[0], r[2]) for r in daily]
    assert [r[1:] for r in rows] == [before, after, (0,) * 4, (0,) * 4], rows
    assert all(total == draw + mall + pending for _, total, draw, mall, pending in rows)
    assert first_products(db, batch, MIDNIGHT.date(), END) == rows[1:]
    print(f"batch={batch} Nov30={before} Dec01={after}")
    return rows


def verify_changes():
    dec = MIDNIGHT.date()
    with duckdb.connect(":memory:") as db:
        db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
        load_batch(db, 1, T1, [("D", "A", "draw", MIDNIGHT), ("M", "B", "mall", MIDNIGHT)], [])
        load_batch(db, 2, T2, [], [], owner_changes=[("D", "A", 0, "B"), ("M", "B", 0, "A")])
        assert report(db, 1, DAY, END) == report(db, 2, DAY, END)
        assert first_products(db, 1, DAY, END) == first_products(db, 2, DAY, END)
        swapped = [("A", dec, "draw", dec, "mall"), ("B", dec, "mall", dec, "draw")]
        assert first_changes(db, 1, 2, DAY, END) == swapped
        assert first_changes(db, 1, 2, DAY, dec) == []
        load_batch(db, 3, T3, [
            ("early", "A", "mall", MIDNIGHT - MICROSECOND),
            ("C1", "C", "draw", MIDNIGHT),
            ("C2", "C", "mall", MIDNIGHT),
        ], [("void-D", "D")])
        moved = ("A", dec, "mall", DAY, "mall")
        assert first_changes(db, 2, 3, dec, END) == [
            moved, ("B", dec, "draw", None, None), ("C", None, None, dec, "pending")]
        assert first_changes(db, 2, 3, DAY, dec) == [moved]
        assert first_changes(db, 1, 2, DAY, END) == swapped
        assert first_changes(db, 3, 3, DAY, END) == []
        with rejects(ValueError, "unknown batch"):
            first_changes(db, 1, 4, DAY, END)
        print("same totals: A draw->mall, B mall->draw; next: A Dec01->Nov30, B removed, C pending")


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    verify_changes()
    with duckdb.connect(":memory:") as db:
        db.execute("SET TimeZone='UTC'")
        db.execute(Path(__file__).with_name("history.sql").read_text(encoding="utf-8"))
        payments = [
            ("A-draw", "A", "draw", MIDNIGHT),
            ("A-mall", "A", "mall", MIDNIGHT),
            ("B1", "B", "mall", MIDNIGHT),
            ("B2", "B", "mall", MIDNIGHT),
            ("C1", "C", "draw", MIDNIGHT),
            ("C2", "C", "mall", MIDNIGHT + MICROSECOND),
        ]
        load_batch(db, 1, T1, payments, [])
        assert report(db, 1, DAY, END)[1][2:5] == (3, 2, 3)
        zero = (0,) * 4
        original = verify(db, 1, zero, (3, 1, 1, 1))
        load_batch(db, 2, T2, [("early", "A", "mall", MIDNIGHT - MICROSECOND)], [])
        verify(db, 2, (1, 0, 1, 0), (2, 1, 1, 0))
        load_batch(db, 3, T3, [], [("v1", "early"), ("v2", "A-mall")])
        verify(db, 3, zero, (3, 2, 1, 0))
        assert first_products(db, 1, DAY, END) == original
        with rejects(ValueError, "unknown batch"):
            first_products(db, 4, DAY, END)
        with rejects(ValueError, "empty date range"):
            first_products(db, 1, DAY, DAY)
        print(f"DuckDB {duckdb.__version__} first product split and replay OK")


if __name__ == "__main__":
    main()
