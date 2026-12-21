"""Keep retail and member quotes separate in a single historical audit."""
import random

import pandas as pd

from reconcile import reconcile
from verify_cancellation import cancellations
from verify_replay import at, orders
from verify_withdrawal import check, history


def example():
    sale = orders([("P", "1", "E", "001", at(4), 990)]).assign(price_book="retail")
    prices = history([
        ("E", "001", at(0), at(0), 1, 1190, "SET"),
        ("E", "001", at(2), at(2), 1, 990, "SET"),
    ]).assign(price_book=["retail", "member"])
    return sale, prices


def unscoped(frame):
    return frame.drop(columns="price_book")


def compare():
    sale, prices = example()
    # Negative control: once both book columns have been discarded the legacy
    # warehouse/SKU feed cannot distinguish a member quote from a retail one.
    lost = reconcile(unscoped(sale), unscoped(prices), at(8))
    check(lost.then_status.item() == "MATCH" and lost.audit_delta.item() == 0, "unsafe control")
    result = reconcile(sale, prices, at(8), require_price_book=True)
    check(result.price_book.item() == "retail", "lost order book")
    check(result.then_cents.item() == result.audit_cents.item() == 1190, "borrowed member price")
    check(result.then_delta.item() == result.audit_delta.item() == -200, "false match")
    pd.testing.assert_frame_equal(result, reconcile(sale, prices, at(8)))
    print("P/1 discarded books: MATCH 0; retail: snapshot=990 then=1190 audit=1190 delta=-200/-200")


def distinct_receipts():
    sale, _ = example()
    # Equal amounts are not re-deliveries if the price books differ.
    events = history([
        ("E", "001", at(0), at(1), 1, 990, "SET"),
        ("E", "001", at(0), at(6), 1, 990, "SET"),
    ]).assign(price_book=["member", "retail"])
    empty = cancellations([]).assign(price_book=pd.Series(dtype="string"))
    initial = reconcile(sale, events, at(5), cancellations=empty, require_price_book=True)
    check(initial.then_status.item() == initial.audit_status.item() == "NO_QUOTE", "wrong receipt")
    later = reconcile(sale, events, at(6), cancellations=empty, require_price_book=True)
    check(later.then_status.item() == "NO_QUOTE" and later.audit_status.item() == "MATCH", "wrong cut")
    check(later.audit_received_at.item() == at(6), "used first receipt from another book")
    print("same version and amount: retail received at 6, unavailable at order time 4")


def revisions():
    sales = orders([
        ("R", "1", "E", "001", at(4), 1290),
        ("R", "2", "E", "001", at(4), 990),
        ("S", "1", "E", "001", at(7), 990),
        ("S", "2", "E", "001", at(7), 990),
    ]).assign(price_book=["retail", "member", "member", "partner"])
    prices = history([
        ("E", "001", at(0), at(0), 1, 1190, "SET"),
        ("E", "001", at(0), at(1), 2, 1290, "SET"),
        ("E", "001", at(0), at(10), 3, 1390, "SET"),
        ("E", "001", at(0), at(0), 1, None, "WITHDRAW"),
        ("E", "001", at(0), at(1), 2, 990, "SET"),
    ]).assign(price_book=["retail"] * 3 + ["member"] * 2)
    voids = cancellations([("E", "001", at(0), 2, at(7))]).assign(price_book="member")
    before = reconcile(sales[:2], prices, at(6), cancellations=voids, require_price_book=True)
    check(before.audit_delta.tolist() == [0, 0], "future action leaked")
    current = reconcile(sales, prices, at(7), cancellations=voids, require_price_book=True)
    check(current.then_status.tolist() == ["MATCH", "MATCH", "WITHDRAWN", "NO_QUOTE"], "order view")
    check(current.audit_status.tolist() == ["MATCH", "WITHDRAWN", "WITHDRAWN", "NO_QUOTE"], "void scope")
    check(current.audit_revision.iloc[0] == 2 and current.audit_delta.iloc[1:].isna().all(), "wrong fallback")
    check(current.order_quote_cancelled_at.notna().tolist() == [False, True, False, False], "void receipt")
    check(current.order_quote_cancelled_at.iloc[1] == at(7), "wrong receipt time")
    later = reconcile(sales, prices, at(10), cancellations=voids)
    check(later.then_delta.iloc[0] == 0 and later.audit_delta.iloc[0] == -100, "retail revision")
    check(later.audit_status.tolist()[1:] == current.audit_status.tolist()[1:], "retail leak")
    repeated = reconcile(sales.iloc[::-1], pd.concat([prices.iloc[::-1], prices.assign(received_at=at(10))]),
                         at(10), cancellations=pd.concat([voids.assign(cancelled_at=at(9)), voids]))
    pd.testing.assert_frame_equal(repeated, later)
    print("cut=7 retail v2 MATCH; member v2 void -> WITHDRAWN; partner NO_QUOTE")
    print("cut=10 retail delta=0/-100; member still WITHDRAWN; retry identical")
    return sales, prices, voids


def invalid(sales, prices, voids):
    missing = "missing price_book"
    dropped = list(map(unscoped, (sales, prices, voids)))
    bad = [
        (sales, dropped[1], voids, False, missing),
        (dropped[0], prices, voids, False, missing),
        (sales, prices, dropped[2], False, missing),
        (dropped[0], dropped[1], voids, False, missing),
        (*dropped, True, missing),
        (sales.assign(price_book="  "), prices, voids, True, "invalid price_book"),
        (sales, prices.assign(price_book=1), voids, True, "invalid price_book"),
        (sales, prices, voids.assign(price_book=pd.NA), True, "invalid price_book"),
        (sales, prices, voids.assign(price_book="partner"), True, "unknown cancellation target"),
        (pd.concat([sales, sales[:1].assign(price_book="member")]), prices, voids, True, "duplicate order"),
        (sales, pd.concat([prices, prices.iloc[[4]].assign(cents=989)]), voids, True, "conflicting amounts"),
    ]
    for orders_in, events, log, strict, message in bad:
        try:
            reconcile(orders_in, events, at(10), cancellations=log, require_price_book=strict)
        except ValueError as exc:
            check(message in str(exc), (message, str(exc)))
        else:
            raise AssertionError(message)
    print(f"PASS {len(bad)} invalid batches rejected")


def compare_separate_runs():
    """Match every field against replaying one isolated book at a time."""
    rng = random.Random(81)
    line_sets, event_sets, void_sets = [], [], []
    for book in ["01", "1", "member"]:
        sales, events, voids = [], [], []
        for warehouse, sku in [("E", "001"), ("W", "001"), ("E", "1")]:
            for t in range(0, 61, 2):
                sales.append((book, str(len(sales)), warehouse, sku, at(t), 990))
            for start in [0, 5, 19]:
                for version in (1, 2, 3):
                    received = rng.randrange(30)
                    cents = rng.choice([0, 990, 1100, None])
                    events.append((warehouse, sku, at(start), at(received), version, cents,
                                   "WITHDRAW" if cents is None else "SET"))
                    if rng.randrange(2):
                        voids.append((warehouse, sku, at(start), version, at(received + rng.randrange(15))))
        line_sets.append(orders(sales).assign(price_book=book))
        event_sets.append(history(events).assign(price_book=book))
        void_sets.append(cancellations(voids).assign(price_book=book))

    lines, prices, logs = [pd.concat(frames).sample(frac=1, random_state=81)
                           for frames in (line_sets, event_sets, void_sets)]
    comparisons = 0
    for cut in [at(20), at(60)]:
        batch = lines[lines.ordered_at <= cut]
        for log in (None, logs):
            combined = reconcile(batch, prices, cut, cancellations=log, require_price_book=True)
            check(len(combined) == len(batch), "lost order lines")
            for book in batch.price_book.unique():
                def single(frame):
                    return unscoped(frame[frame.price_book == book])

                expected = reconcile(single(batch), single(prices), cut,
                                     cancellations=None if log is None else single(log))
                pd.testing.assert_frame_equal(single(combined).reset_index(drop=True), expected)
                comparisons += len(expected)
    print(f"PASS {comparisons} rows match separate books across two cuts, with and without voids")


if __name__ == "__main__":
    compare()
    distinct_receipts()
    invalid(*revisions())
    compare_separate_runs()
