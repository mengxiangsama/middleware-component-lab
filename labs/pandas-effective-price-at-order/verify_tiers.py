"""Synthetic line snapshots, two actual pandas lookups and a separate linear scan."""
import random

import numpy as np
import pandas as pd

from tier_pricing import reconcile_tiers
from verify_replay import at
from verify_withdrawal import check


def sale(order, line, second, units, cents, book="retail"):
    return dict(order_id=order, line_id=line, warehouse="E", sku="001", price_book=book,
                ordered_at=at(second), quantity=units, snapshot_cents=cents)


def quote(start, received, revision, tiers, book="retail"):
    return dict(warehouse="E", sku="001", price_book=book, effective_at=at(start),
                received_at=at(received), revision=revision, action="SET" if tiers else "WITHDRAW",
                tier_count=len(tiers), tiers=tiers)


def table(rows):
    return pd.DataFrame(rows, dtype=object)


def exercise():
    lines = table([
        sale("A", "1", 4, 10, 80),
        sale("B", "1", 8, 10, 80),
        sale("C", "1", 4, 6, 100),
        sale("C", "2", 4, 4, 100),
        sale("D", "1", 8, 10, 70, "member"),
    ])
    old = quote(0, 0, 1, [(10, 80), (1, 100)])
    new = quote(0, 8, 2, [(1, 100)])
    history = table([new, quote(0, 0, 2, [(10, 70)], "member"), old])
    # Wrong approach: keep the latest row for each minimum independently.
    flat = history[history.price_book == "retail"].explode("tiers").sort_values("revision")
    by_minimum = dict(flat.tiers.tolist())
    unsafe = by_minimum[max(n for n in by_minimum if n <= 10)]
    check(unsafe == 80, "expected stale discount in negative control")

    early = reconcile_tiers(lines[lines.order_id == "A"], history, at(7))
    check(early.audit_received_at.item() == at(0), "future receipt leaked")
    check(early.audit_revision.item() == 1, "wrong retail revision before correction")
    check((early.audit_min_units.item(), early.audit_cents.item()) == (10, 80), "exact threshold missed")
    result = reconcile_tiers(lines, history, at(8))
    check(len(result) == len(lines), "lost or duplicated a line")
    out = result.set_index(["order_id", "line_id"])
    a, b = out.loc[("A", "1")], out.loc[("B", "1")]
    check((a.then_cents, a.audit_cents, a.then_min_units, a.audit_min_units) == (80, 100, 10, 1),
          "late correction changed checkout")
    check((a.then_status, a.audit_status, a.then_delta, a.audit_delta) == ("MATCH", "DIFFERENT", 0, -20),
          "wrong audit delta")
    check((b.then_cents, b.then_delta, b.audit_delta, b.then_revision) == (100, -20, -20, 2),
          "removed tier still active")
    check(out.loc["C"].then_cents.tolist() == [100, 100], "split lines pooled")
    check(out.loc[("D", "1")].then_cents == 70, "borrowed a different book")
    check(int(b.then_delta) * int(b.quantity) == -200, "wrong line delta")
    print(f"CHECK A qty=10 cut7={early.audit_cents.item()} cut8={a.then_cents}/{a.audit_cents} "
          f"delta={a.then_delta}/{a.audit_delta}")
    print(f"CHECK B stale-by-minimum={unsafe} selected={b.then_cents} "
          f"unit_delta={b.then_delta} line_delta={int(b.then_delta) * int(b.quantity)}")
    split = "/".join(map(str, out.loc["C"].then_cents))
    print(f"CHECK C split=6+4 prices={split} D member={out.loc[('D', '1')].then_cents}")

    # A complete replacement may also raise the minimum. Do not use the old
    # retail ladder, a lower minimum in a different warehouse or the last band.
    raised = quote(1, 8, 1, [(12, 60)])
    foreign = raised | {"warehouse": "W", "tiers": [(1, 80)]}
    other_sku = raised | {"sku": "1", "tiers": [(1, 80)]}
    replacement = pd.concat([history, table([raised, foreign, other_sku])])
    gap = reconcile_tiers(lines, replacement, at(8)).set_index(["order_id", "line_id"])
    check(gap.loc[("A", "1")].then_cents == 80, "missed original tier")
    check(gap.loc[("A", "1")].audit_status == "NO_TIER", "borrowed a tier at review")
    check(gap.loc[("B", "1")].then_status == "NO_TIER", "borrowed a tier at checkout")
    print("CHECK raised minimum=12 qty=10 A audit=NO_TIER B then=NO_TIER")

    redelivery = quote(0, 6, 1, [[1, 100], [10, 80]])
    conflict = quote(0, 9, 1, [(1, 100), (10, 80), (99, 75)])
    replay = pd.concat([table([conflict, redelivery]), history.iloc[::-1]])
    pd.testing.assert_frame_equal(result, reconcile_tiers(lines.iloc[::-1], replay, at(8)))
    refuse(lines, replay, "conflicting ladder revision")
    pd.testing.assert_frame_equal(result, reconcile_tiers(lines, history, at(8)))
    print("CHECK reordered replay=identical conflicting unused tier=blocked clean retry=identical")


def refuse(lines, events, message):
    try:
        reconcile_tiers(lines, events, at(60))
    except ValueError as exc:
        check(message in str(exc), str(exc))
    else:
        raise AssertionError("accepted " + message)


def boundaries():
    rows = table([sale(str(i), "1", *row) for i, row in enumerate([
        (-1, 10, 0), (2, 9, 100), (2, 10, 0), (2, 11, None), (30, 10, 0),
        (30.000001, 10, 0), (31, 10, 0), (32, 1, 105),
    ])])
    events = table([quote(0, 2, 1, [(10, 0)]), quote(31, 31, 1, []), quote(32, 32, 1, [(1, 105)])])
    result = reconcile_tiers(rows, events, at(60))
    expected = ["NO_QUOTE", "NO_TIER", "MATCH", "NO_SNAPSHOT", "MATCH", "STALE", "WITHDRAWN", "MATCH"]
    for prefix in ("then_", "audit_"):
        check(result[prefix + "status"].tolist() == expected, "availability boundaries")
        missing = result.loc[[0, 1, 5, 6], [prefix + key for key in ("min_units", "cents", "delta")]]
        check(missing.isna().all().all(), "unknown became priced")
        check(result[prefix + "cents"][3] == 0 and pd.isna(result[prefix + "delta"][3]), "missing snapshot")
    empty = reconcile_tiers(rows, events.iloc[:0], at(60))
    check(empty.then_status.eq("NO_QUOTE").all(), "empty history")
    check(reconcile_tiers(rows.iloc[:0], events, at(60)).empty, "empty order batch")
    print("CHECK " + " ".join(expected))

    threshold = 2**53 + 1
    huge = table([sale("L", str(i), 1, threshold + i, None) for i in (-1, 0)])
    prices = table([quote(0, 0, 1, [(1, 2**63 - 1), (threshold, 1)])])
    check(reconcile_tiers(huge, prices, at(60)).then_cents.tolist() == [2**63 - 1, 1], "integer precision")
    base = quote(0, 0, 1, [(1, 95), (10, 80)])
    for changes, reason in [
        (dict(tiers=[(1, 95)]), "tier count mismatch"),
        (dict(tiers=[(1, 95), (1, 80)]), "duplicate tier threshold"),
        (dict(tiers=[(1, 95), (10, 80.0)]), "invalid ladder integer"),
        (dict(tiers=[(1, 95), (True, 80)]), "invalid ladder integer"),
        (dict(action="WITHDRAW"), "WITHDRAW must be empty"),
        (dict(tiers=[], tier_count=0), "SET needs tiers"),
    ]:
        refuse(rows, table([base | changes]), reason)
    refuse(rows.assign(quantity=0), events, "quantity must be positive")
    refuse(rows.assign(quantity=True), events, "invalid quantity")
    refuse(pd.concat([rows, rows]), events, "duplicate order line")
    refuse(rows, events.drop(columns="price_book"), "complete ladder snapshots")
    print("CHECK int64=exact invalid inputs=10 blocked")


def oracle():
    rng = random.Random(1730)
    events = []
    for book in ("retail", "member"):
        for t in range(0, 45, 5):
            for rev in (1, 2):
                steps = [(k, rng.randrange(200)) for k in rng.sample(range(1, 22), 4)]
                events.append(quote(t, t + rng.randrange(-3, 15), rev, steps, book))
    rng.shuffle(events)
    orders = [sale(str(i), "1", rng.randrange(51), rng.randrange(1, 24), rng.randrange(200),
                   rng.choice(["retail", "member"])) for i in range(160)]
    count = 0
    for cut in (at(50), at(60)):
        actual = reconcile_tiers(table(orders), table(events), cut)
        for line in actual.itertuples():
            for prefix, known in [("then_", line.ordered_at), ("audit_", cut)]:
                visible = [e for e in events if e["price_book"] == line.price_book
                           and e["effective_at"] <= line.ordered_at and e["received_at"] <= known]
                best = max(visible, key=lambda e: (e["effective_at"], e["revision"]), default=None)
                band = max((pair for pair in best["tiers"] if pair[0] <= line.quantity),
                           default=None) if best else None
                status = getattr(line, prefix + "status")
                if best is None or line.ordered_at - best["effective_at"] > pd.Timedelta(seconds=30):
                    check(status == ("NO_QUOTE" if best is None else "STALE"), "scan: visibility")
                elif band is None:
                    check(status == "NO_TIER", "scan: no applicable price")
                else:
                    check((getattr(line, prefix + "min_units"), getattr(line, prefix + "cents")) == band,
                          "scan: tier differs")
                    delta = line.snapshot_cents - band[1]
                    check(getattr(line, prefix + "delta") == delta, "scan: delta")
                    check(status == ("MATCH" if delta == 0 else "DIFFERENT"), "scan: status")
                count += 1
    check(count == 640, "incomplete scan")
    print(f"PASS pandas={pd.__version__} numpy={np.__version__} linear comparisons={count}")


if __name__ == "__main__":
    exercise()
    boundaries()
    oracle()
