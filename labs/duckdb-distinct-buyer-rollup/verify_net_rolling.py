"""Refund-adjusted seven-day order and buyer counts, checked in a real DuckDB file."""
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

import duckdb

from net_rolling import report
from verify_rolling import DAY, HERE, day, fixture, load, read

DDL = (HERE / "refund-schema.sql").read_text(encoding="utf-8")
HELD = (None,) * 5


def refunds(db, actual, approved, seals):
    db.execute(DDL)
    db.executemany("INSERT INTO refund_fact VALUES (?, ?, 'SUCCESS', ?, ?)", actual)
    db.executemany("INSERT INTO approved_refund VALUES (?, ?, ?, ?)", approved)
    db.executemany("INSERT INTO refund_day_seal VALUES (?, ?)", seals)


def setup(db):
    fixture(db)
    # A Nov payment refunded in December, and a new order outside the Dec 7 report.
    db.execute("INSERT INTO approved_paid VALUES ('old', DATE '2026-11-30', 'web', 'Z', 999)")
    db.execute("INSERT INTO day_seal VALUES (DATE '2026-11-30', 1)")
    db.execute("INSERT INTO payment_order VALUES ('new', DATE '2026-12-09', 'PAID', 'web', 'D', 400)")
    db.execute("INSERT INTO approved_paid VALUES ('new', DATE '2026-12-09', 'web', 'D', 400)")
    db.execute("UPDATE day_seal SET expected_orders=1 WHERE paid_day=DATE '2026-12-09'")
    actual = [
        ("old-r", "old", day(6), 99), ("b-part", "b1", day(5), 20),
        ("a-part", "a2", day(8), 80), ("a-rest", "a2", day(9), 120),
        ("c-full", "c1", day(9), 250), ("g-part", "guest", day(10), 30),
        ("b-rest", "b1", day(10), 100), ("b-full", "b2", day(11), 130),
        ("a-full", "a1", day(11), 100), ("g-rest", "guest", day(12), 20),
    ]
    # Independent synthetic attestation. Never generate it from the table being checked.
    approved = [
        ("b-part", "b1", day(5), 20), ("old-r", "old", day(6), 99),
        ("a-part", "a2", day(8), 80), ("c-full", "c1", day(9), 250),
        ("a-rest", "a2", day(9), 120), ("b-rest", "b1", day(10), 100),
        ("g-part", "guest", day(10), 30), ("a-full", "a1", day(11), 100),
        ("b-full", "b2", day(11), 130), ("g-rest", "guest", day(12), 20),
    ]
    counts = [0, 0, 0, 0, 1, 1, 0, 1, 2, 2, 2, 1] + [0] * 5
    refunds(db, actual, approved, [(day(i), n) for i, n in enumerate(counts, 1)])
    db.execute("""INSERT INTO refund_fact VALUES
        ('waiting','a1','PENDING',NULL,100), ('rejected','guest','FAILED',DATE '2026-12-07',50)""")


def check_review(db):
    original = (6, 850, 3, 2, 1)
    expected = [
        (6, 830, 3, 2, 1), (6, 750, 3, 2, 1), (4, 380, 2, 1, 0),
        (3, 250, 2, 0, 0), (1, 20, 0, 0, 0), (0, 0, 0, 0, 0),
    ]
    for cutoff, net in enumerate(expected, 7):
        row, = report(db, day(7), day(7), day(cutoff))
        assert row == (day(7), day(cutoff), [], [], *original, *net), row
    rows = report(db, day(7), day(17))
    for row, gross in zip(rows, read(db, day(7), day(17)), strict=True):
        assert row[:4] == (gross[0], gross[0], [], []) and row[4:9] == gross[2:], row
    assert rows[0][-5:] == expected[0]
    assert rows[1][-5:] == (5, 650, 3, 1, 0)
    assert rows[2][-5:] == (2, 450, 1, 0, 0)
    assert rows[-1][-5:] == (0,) * 5
    assert report(db, day(7), day(9), day(9))[0][-5:] == expected[2]
    for dates in [(day(8), day(7)), (day(7), day(9), day(8))]:
        try:
            report(db, *dates)
        except ValueError:
            continue
        raise AssertionError(dates)
    for amount in (80, 81):
        try:
            db.execute("INSERT INTO refund_fact VALUES ('a-part','a2','SUCCESS',?,?)", [day(8), amount])
        except duckdb.ConstraintException:
            continue
        raise AssertionError("duplicate refund accepted")
    assert report(db, day(7), day(17)) == rows
    print("NET Dec 7 gross", original, "review through Dec 7..12", expected)
    print("NET daily Dec 8", rows[1][-5:], "Dec 9", rows[2][-5:], "duplicate IDs rejected")
    return rows


def check_failures(db, original):
    # Each failure should block only windows covering the suspect refund day.
    cases = [
        ("DELETE FROM refund_day_seal WHERE refund_day='2026-12-08'", {8}),
        ("DELETE FROM refund_day_seal WHERE refund_day='2026-12-07'", {7}),
        ("DELETE FROM refund_fact WHERE refund_id='a-rest'", {9}),
        ("DELETE FROM approved_refund WHERE refund_id='a-rest'", {9}),
        ("DELETE FROM refund_fact WHERE refund_id='a-rest'; "
         "DELETE FROM approved_refund WHERE refund_id='a-rest'", {9}),
        ("UPDATE refund_fact SET state='PENDING' WHERE refund_id='b-part'", {5}),
        ("UPDATE refund_fact SET refund_day='2026-12-10' WHERE refund_id='a-rest'", {9, 10}),
        ("UPDATE refund_fact SET order_id=CASE refund_id WHEN 'b-rest' THEN 'a1' ELSE 'b1' END "
         "WHERE refund_id IN ('b-rest','a-full')", {10, 11}),
        ("UPDATE refund_fact SET amount_cents=81 WHERE refund_id='a-part'", {8, 9}),
        ("UPDATE refund_fact SET amount_cents=121 WHERE refund_id='a-rest'; "
         "UPDATE approved_refund SET amount_cents=121 WHERE refund_id='a-rest'", {9}),
        ("UPDATE refund_fact SET order_id='gone' WHERE refund_id='old-r'; "
         "UPDATE approved_refund SET order_id='gone' WHERE refund_id='old-r'", {6}),
        ("UPDATE refund_fact SET order_id='future' WHERE refund_id='a-part'; "
         "UPDATE approved_refund SET order_id='future' WHERE refund_id='a-part'", {8}),
    ]
    for sql, invalid in cases:
        db.execute("BEGIN")
        try:
            db.execute(sql)
            observed = report(db, day(7), day(17))
            for row, good in zip(observed, original, strict=True):
                end = good[0]
                bad = sorted(day(i) for i in invalid if end - 6 * DAY <= day(i) <= end)
                expected = (*good[:3], bad, *good[4:9], *HELD) if bad else good
                assert row == expected, (sql, row, expected)
        finally:
            db.execute("ROLLBACK")
    assert report(db, day(7), day(17)) == original
    print("NET rollback:", len(cases), "refund faults; gross retained, affected net withheld")


def check_edges(db):
    # A sealed zero-sales week cannot imply that the refund feed is complete.
    db.execute("BEGIN")
    db.execute("DELETE FROM refund_day_seal WHERE refund_day='2026-12-17'")
    row, = report(db, day(17), day(17))
    assert row[3] == [day(17)] and row[4:9] == (0,) * 5 and row[-5:] == HELD
    db.execute("ROLLBACK")
    db.execute("BEGIN")
    db.execute("DELETE FROM refund_day_seal WHERE refund_day='2026-12-08'")
    assert report(db, day(7), day(7))[0][3] == []
    row, = report(db, day(7), day(7), day(9))
    assert row[3] == [day(8)] and row[4:9] == (6, 850, 3, 2, 1) and row[-5:] == HELD
    db.execute("DELETE FROM day_seal WHERE paid_day='2026-12-05'")
    row, = report(db, day(7), day(7), day(9))
    assert row[2:4] == ([day(5)], [day(8)]) and row[4:] == HELD * 2
    db.execute("ROLLBACK")
    db.execute("BEGIN")
    db.execute("UPDATE payment_order SET member_id='X' WHERE order_id='b2'")
    row, = report(db, day(7), day(7))
    assert row[2:4] == ([day(2)], []) and row[4:] == HELD * 2
    db.execute("ROLLBACK")
    # Both feeds agree on a refund before its payment, even with a valid original order.
    db.execute("BEGIN")
    for table in ("refund_fact", "approved_refund"):
        db.execute(f"UPDATE {table} SET order_id='new' WHERE refund_id='a-part'")
    for i in (8, 9, 15):
        row, = report(db, day(i), day(i))
        assert row[3] == [day(8)] and row[-5:] == HELD
    assert report(db, day(16), day(16))[0][3] == []
    db.execute("ROLLBACK")
    for table in ("refund_fact", "approved_refund"):
        db.execute("BEGIN")
        db.execute(f"UPDATE {table} SET refund_day=? WHERE refund_id='a-part'", [day(0)])
        row, = report(db, day(7), day(7))
        assert row[3] == [day(0)] and row[-5:] == HELD
        db.execute("ROLLBACK")
    print("NET missing Dec 8: Dec 7 day-end valid; Dec 9 review held; pre-window refund detected")


def check_correction(db):
    # Move the second partial refund from Dec 9 to Dec 10 after approval.
    args = day(7), day(9), day(9)
    with db.cursor() as reader:
        reader.execute("BEGIN")
        prior = report(reader, *args)
        db.execute("BEGIN")
        db.execute("UPDATE refund_fact SET refund_day='2026-12-10' WHERE refund_id='a-rest'")
        assert report(db, *args)[0][3] == [day(9)]
        assert report(reader, *args) == prior
        db.execute("UPDATE approved_refund SET refund_day='2026-12-10' WHERE refund_id='a-rest'")
        db.execute("UPDATE refund_day_seal SET expected_refunds=1 WHERE refund_day='2026-12-09'")
        db.execute("UPDATE refund_day_seal SET expected_refunds=3 WHERE refund_day='2026-12-10'")
        db.execute("COMMIT")
        assert report(reader, *args) == prior
        reader.execute("COMMIT")
        revised = report(reader, *args)
    assert revised[0][-5:] == (5, 500, 2, 2, 1) and revised[2][-5:] == (3, 570, 2, 0, 0)
    assert report(db, day(7), day(7), day(10))[0][-5:] == (3, 250, 2, 0, 0)
    assert all(old[:9] == new[:9] for old, new in zip(prior, revised, strict=True))
    return revised


def reference(orders, receipts, end, cutoff):
    # Direct per-order scan, no grouping by refund before matching the original.
    member_days = defaultdict(list)
    kept = []
    for order, paid, _, member, amount in orders:
        if not end - 6 * DAY <= paid <= end:
            continue
        balance = amount - sum(n for _, parent, effective, n in receipts
                               if parent == order and effective <= cutoff)
        assert balance >= 0
        if balance:
            kept.append(balance)
            if member is not None:
                member_days[member].append(paid)
    return (len(kept), sum(kept), len(member_days),
            sum(len(dates) >= 2 for dates in member_days.values()),
            sum(len(set(dates)) >= 2 for dates in member_days.values()))


def check_reference(db):
    # A clean synthetic source for arithmetic checks. The independent mismatch tests use setup().
    rng = Random(1207)
    orders, receipts = [], []
    for i in range(1, 51):
        for _ in range(rng.randrange(8)):
            order = "p" + str(len(orders))
            member = rng.choice([None, "A", "B", "C", "D"])
            amount = rng.randint(2, 900)
            orders.append((order, day(i), rng.choice(["web", "app", None]), member, amount))
            if rng.randrange(3) != 0:
                part = rng.randint(1, amount - 1)
                when = i + rng.randrange(5)
                receipts.append(("f" + order, order, day(when), part))
                if rng.randrange(2):
                    receipts.append(("s" + order, order, day(when + rng.randrange(5)), amount - part))
    paid = Counter(row[1] for row in orders)
    returned = Counter(row[2] for row in receipts)
    load(db, orders, orders, [(day(i), paid[day(i)]) for i in range(1, 51)])
    refunds(db, receipts, receipts, [(day(i), returned[day(i)]) for i in range(1, 59)])
    for common_day in (None, day(58)):
        rows = report(db, day(7), day(50), common_day)
        assert len(rows) == 44
        for i, row in enumerate(rows, 7):
            cutoff = common_day or day(i)
            gross = reference(orders, [], day(i), cutoff)
            net = reference(orders, receipts, day(i), cutoff)
            assert row == (day(i), cutoff, [], [], *gross, *net), (row, gross, net)
    print(f"NET DuckDB {duckdb.__version__}: {len(orders)} orders, {len(receipts)} refunds, "
          "44 day-end + 44 restated windows match Python")


def check_large_amounts(db):
    # Gross and net totals exceed signed BIGINT. One cent must still keep a buyer.
    n = 2**63 - 1
    orders = [(key, day(7), "app", key, n) for key in ("a", "b", "c")]
    load(db, orders, orders, [(day(i), 3 if i == 7 else 0) for i in range(1, 8)])
    parts = [("p1", "a", day(7), n - 2), ("p2", "a", day(7), 1)]
    refunds(db, parts, parts, [(day(i), 2 if i == 7 else 0) for i in range(1, 8)])
    row, = report(db, day(7), day(7))
    assert row[4:9] == (3, 3 * n, 3, 0, 0)
    assert row[-5:] == (3, 2 * n + 1, 3, 0, 0)
    assert type(row[-4]) is int
    print("NET two same-day refunds leave one cent; total", row[-4], "buyers", row[-3])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without optimization to keep all assertions active")
    with TemporaryDirectory(prefix="net-buyers-") as tmp:
        path = str(Path(tmp) / "report.duckdb")
        with duckdb.connect(path) as db:
            setup(db)
            original = check_review(db)
            check_failures(db, original)
            check_edges(db)
            revised = check_correction(db)
        with duckdb.connect(path, read_only=True) as db:
            assert report(db, day(7), day(9), day(9)) == revised
            print("NET committed correction Dec 9 -> 10: old snapshot held, reopen", revised[0][-5:])
    with duckdb.connect() as db:
        check_reference(db)
    with duckdb.connect() as db:
        check_large_amounts(db)
