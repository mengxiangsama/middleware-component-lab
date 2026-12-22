"""Exercise the rolling buyer report against DuckDB, including coverage failures."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from random import Random

import duckdb

HERE = Path(__file__).resolve().parent
QUERY = (HERE / "rolling.sql").read_text(encoding="utf-8")
DAY = timedelta(days=1)
BASE = date(2026, 12, 1)


def day(n):
    return BASE + (n - 1) * DAY


def read(db, first, last):
    if first > last:
        raise ValueError("inverted display range")
    return db.execute(QUERY, [first, last]).fetchall()


def load(db, orders, approved, seals):
    db.execute((HERE / "rolling-schema.sql").read_text(encoding="utf-8"))
    db.executemany("INSERT INTO payment_order VALUES (?, ?, 'PAID', ?, ?, ?)", orders)
    db.executemany("INSERT INTO approved_paid VALUES (?, ?, ?, ?, ?)", approved)
    db.executemany("INSERT INTO day_seal VALUES (?, ?)", seals)


def fixture(db):
    orders = [
        ("old", day(0), "web", "Z", 999),
        ("a1", day(1), "app", "A", 100),
        ("b1", day(2), "app", "B", 120),
        ("b2", day(2), "web", "B", 130),
        ("guest", day(3), "web", None, 50),
        ("c1", day(4), None, "C", 250),
        ("a2", day(7), "web", "A", 200),
        ("future", day(18), "app", "Z", 888),
    ]
    # Independent fixture, never SELECT the approval from the data under review.
    approved = [
        ("a1", day(1), "app", "A", 100),
        ("b1", day(2), "app", "B", 120),
        ("b2", day(2), "web", "B", 130),
        ("guest", day(3), "web", None, 50),
        ("c1", day(4), None, "C", 250),
        ("a2", day(7), "web", "A", 200),
    ]
    counts = [1, 2, 1, 1, 0, 0, 1] + [0] * 10
    load(db, orders, approved, [(day(i), n) for i, n in enumerate(counts, 1)])
    db.execute("INSERT INTO payment_order VALUES ('unpaid', ?, 'PENDING', 'app', 'Z', 555)", [day(7)])


def assert_held(db, baseline, invalid):
    observed = read(db, day(7), day(17))
    assert len(observed) == len(baseline)
    for item, original in zip(observed, baseline):
        end = original[0]
        pending = sorted(d for d in invalid if end - 6 * DAY <= d <= end)
        expected = (end, pending, *([None] * 5)) if pending else original
        assert item == expected, (item, expected)


def check_windows(db):
    fixture(db)
    baseline = read(db, day(7), day(17))
    assert len(baseline) == 11
    assert read(db, day(7), day(7)) == [baseline[0]]
    assert baseline[0] == (day(7), [], 6, 850, 3, 2, 1), baseline[0]
    assert baseline[1] == (day(8), [], 5, 750, 3, 1, 0)
    assert baseline[2] == (day(9), [], 3, 500, 2, 0, 0)
    assert baseline[7] == (day(14), [], 0, 0, 0, 0, 0)
    daily, channels = db.execute("""
        SELECT count(DISTINCT (paid_day, member_id)), count(DISTINCT (channel, member_id))
        FROM payment_order WHERE status='PAID' AND member_id IS NOT NULL
        AND paid_day BETWEEN ? AND ?
    """, [day(1), day(7)]).fetchone()
    assert (daily, channels) == (4, 5)
    print("Dec 7: daily sum=4, channel sum=5, orders/cents/buyers/multi/repeat=6/850/3/2/1")
    print("Dec 8: 5/750/3/1/0; Dec 14: sealed zero")

    db.execute("DELETE FROM day_seal WHERE paid_day=?", [day(5)])
    assert_held(db, baseline, {day(5)})
    db.execute("INSERT INTO day_seal VALUES (?, 0)", [day(5)])
    assert read(db, day(7), day(17)) == baseline
    print("missing Dec 5 seal: Dec 7..11 held, Dec 12 unaffected, reseal restored")

    faults = [
        ("UPDATE payment_order SET member_id='D' WHERE order_id='a2'", {day(7)}),
        ("UPDATE payment_order SET member_id='A' WHERE order_id='guest'", {day(3)}),
        ("UPDATE payment_order SET channel='app' WHERE order_id='c1'", {day(4)}),
        ("UPDATE payment_order SET amount_cents=199 WHERE order_id='a2'", {day(7)}),
        ("UPDATE payment_order SET paid_day=DATE '2026-12-08' WHERE order_id='a2'", {day(7), day(8)}),
        ("DELETE FROM payment_order WHERE order_id='b1'", {day(2)}),
        ("DELETE FROM approved_paid WHERE order_id='a1'", {day(1)}),
        ("UPDATE day_seal SET expected_orders=1 WHERE expected_orders=2", {day(2)}),
        ("DELETE FROM payment_order WHERE order_id='a2'; "
         "DELETE FROM approved_paid WHERE order_id='a2'", {day(7)}),
    ]
    for sql, invalid in faults:
        db.execute("BEGIN")
        try:
            db.execute(sql)
            assert_held(db, baseline, invalid)
        finally:
            db.execute("ROLLBACK")
        assert read(db, day(7), day(17)) == baseline

    # A second connection keeps serving the committed version until the correction is complete.
    with db.cursor() as viewer:
        db.execute("BEGIN")
        db.execute("UPDATE payment_order SET member_id='D' WHERE order_id='a2'")
        assert_held(db, baseline, {day(7)})
        assert read(viewer, day(7), day(17)) == baseline
        db.execute("UPDATE approved_paid SET member_id='D' WHERE order_id='a2'")
        assert read(viewer, day(7), day(17)) == baseline
        db.execute("COMMIT")
        corrected = read(viewer, day(7), day(17))
    assert corrected[0] == (day(7), [], 6, 850, 4, 1, 0)
    assert corrected[1:] == baseline[1:]
    assert read(db, day(7), day(17)) == corrected
    print(f"{len(faults)} faults rolled back; second connection: old until commit, then 6/850/4/1/0; rerun stable")


def check_reference(db):
    # Seeded clean input for an independent, direct seven-day scan at every end date.
    rng = Random(207)
    orders = []
    for i in range(1, 51):
        for _ in range(rng.randrange(9)):
            orders.append((str(len(orders)), day(i), rng.choice(["web", "app", None]),
                           rng.choice(["A", "B", "C", "D", "E", None]), rng.randrange(1, 900)))
    counts = Counter(row[1] for row in orders)
    load(db, orders, orders, [(day(i), counts[day(i)]) for i in range(1, 51)])
    results = read(db, day(7), day(50))
    assert len(results) == 44
    for i, result in enumerate(results, 7):
        rows = [row for row in orders if day(i - 6) <= row[1] <= day(i)]
        visits = defaultdict(list)
        for _, paid_day, _, member, _ in rows:
            if member is not None:
                visits[member].append(paid_day)
        expected = (day(i), [], len(rows), sum(row[4] for row in rows), len(visits),
                    sum(len(v) > 1 for v in visits.values()),
                    sum(len(set(v)) > 1 for v in visits.values()))
        assert result == expected, (result, expected)
    print(f"DuckDB {duckdb.__version__}: {len(orders)} orders, 44 cross-year windows match Python")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without optimization to keep all assertions active")
    with duckdb.connect() as con:
        check_windows(con)
    with duckdb.connect() as con:
        check_reference(con)
