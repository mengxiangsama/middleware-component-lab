"""Replay suspended warehouse prices. All checks also run with python -O."""
import random
from datetime import timedelta
from io import StringIO

import pandas as pd

from reconcile import reconcile
from verify_replay import at, orders, prices


def history(rows):
    frame = prices([row[:-1] for row in rows])
    frame["action"] = [row[-1] for row in rows]
    return frame


def example():
    lines = orders([
        ("O1", "a", "E", "000042", at(4), 1190),
        ("O1", "b", "E", "000042", at(4), 1200),
        ("O2", "a", "E", "000042", at(7), None),
        ("O3", "a", "E", "000042", at(9), 0),
        ("O4", "a", "W", "000042", at(7), 990),
    ])
    events = history([
        ("E", "000042", at(0), at(0), 1, 1190, "SET"),
        ("E", "000042", at(3), at(7), 1, None, "WITHDRAW"),
        ("E", "000042", at(9), at(6), 1, 0, "SET"),
        ("W", "000042", at(0), at(0), 1, 990, "SET"),
    ])
    return lines, events


def check(condition, context):
    if not condition:
        raise AssertionError(context)


def check_example():
    lines, events = example()
    original = events.copy()
    first = lines.iloc[:2]
    before = reconcile(first, events, at(6))
    after = reconcile(first, events, at(7))
    check(before.audit_delta.tolist() == [0, 10], "premature withdrawal")
    check(after.then_delta.notna().all() and after.then_delta.tolist() == [0, 10],
          "changed original visibility")
    check(after.audit_status.tolist() == ["WITHDRAWN"] * 2, "inclusive receipt cut")
    check(after.audit_delta.isna().all() and after.audit_cents.isna().all(), "invented price")


    def ordered(frame):
        return frame.sort_values(["order_id", "line_id"]).reset_index(drop=True)

    out = ordered(reconcile(lines, events, at(16), require_action=True))
    pd.testing.assert_frame_equal(events, original)
    check(out.then_status.tolist() == ["MATCH", "DIFFERENT", "WITHDRAWN", "MATCH", "MATCH"],
          "exact receipt, zero restoration or scope")
    check(out.audit_status.tolist() == ["WITHDRAWN"] * 3 + ["MATCH"] * 2, "audit states")
    check(out.snapshot_missing.tolist() == [False, False, True, False, False], "missing snapshot")
    check(out.audit_cents.iloc[:3].isna().all() and out.audit_delta.iloc[:3].isna().all(),
          "missing values")
    check(out.audit_cents.iloc[3:].tolist() == [0, 990], "zero or other warehouse")
    for row in out.itertuples():
        print(f"{row.order_id}/{row.line_id} snapshot={row.snapshot_cents} "
              f"then={row.then_status}:{row.then_delta} audit={row.audit_status}:{row.audit_delta}")

    # Removing the null-priced event resurrects an earlier, still-young price.
    wrong = reconcile(first, events.dropna(subset=["cents"]), at(7))
    check(wrong.audit_cents.tolist() == [1190, 1190], "negative control")
    retry = events.iloc[[1]].assign(received_at=at(12))
    replay = pd.concat([retry, events.iloc[::-1]], ignore_index=True)
    replay["cents"] = pd.array(replay["cents"], dtype="Int64")
    pd.testing.assert_frame_equal(out, ordered(reconcile(lines.iloc[::-1], replay, at(16))))
    check(out.audit_received_at.iloc[0] == at(7), "retry changed receipt")

    # A *new* revision at the original effective time only affects its interval.
    amendment = history([("E", "000042", at(3), at(20), 2, 1150, "SET")])
    corrected = ordered(reconcile(lines, pd.concat([events, amendment]), at(20)))
    pd.testing.assert_frame_equal(out.filter(regex="^then_"), corrected.filter(regex="^then_"))
    check(corrected.audit_cents.tolist() == [1150, 1150, 1150, 0, 990], "revision scope")
    check(corrected.audit_delta.iloc[:2].tolist() == [40, 50], "restored deltas")
    check(corrected.audit_status.iloc[2] == "NO_SNAPSHOT", "snapshot status after restoration")
    print("PASS cut 6 -> 7: [0, 10] -> withdrawn; filtering lost the stop; retry stable")
    print("PASS cut 20: correction [40, 50]; original view, later zero and other warehouse intact")


def check_feed_contract():
    lines, events = example()
    # A legacy SET-only producer may omit the column. A source with the new
    # contract must reject a missing mapping even on a batch of ordinary prices.
    ordinary = events[events.action == "SET"]
    legacy = ordinary.drop(columns="action")
    pd.testing.assert_frame_equal(reconcile(lines, legacy, at(16)),
                                  reconcile(lines, ordinary, at(16), require_action=True))
    try:
        reconcile(lines, legacy, at(16), require_action=True)
    except ValueError as exc:
        check("missing action column" in str(exc), str(exc))
    else:
        raise AssertionError("a missing action mapping was accepted")

    pending = history([("E", "000042", at(0), at(0), 1, None, "WITHDRAW")])
    stopped = reconcile(lines.iloc[:2], pending, at(16), require_action=True)
    check(stopped.then_status.tolist() == ["WITHDRAWN"] * 2, "withdrawal without prior SET")
    check(stopped.then_cents.isna().all(), "withdrawal became zero")
    typed = events.copy()
    typed["cents"] = pd.array(events["cents"], dtype="Int64")
    pd.testing.assert_frame_equal(reconcile(lines, events, at(16), require_action=True),
                                  reconcile(lines, typed, at(16), require_action=True))
    print("PASS legacy SET feed and nullable cents; missing action mapping rejected in strict mode")


def check_rejections():
    lines, events = example()
    previous = reconcile(lines, events, at(16))
    for version, action, amount, reason in [
        (2, "WITHDRAW", 1190, "must not carry"), (2, "WITHDRAW", 0, "must not carry"),
        (2, "SET", None, "invalid cents"), (2, None, 1, "invalid price action"),
        (2, "DELETE", None, "invalid price action"), (1, "SET", 1190, "conflicting amounts or actions"),
    ]:
        later = history([("E", "000042", at(3), at(17), version, amount, action)])
        broken = pd.concat([events, later])
        pd.testing.assert_frame_equal(previous, reconcile(lines, broken, at(16)))
        try:
            reconcile(lines, broken, at(17), require_action=True)
        except ValueError as exc:
            check(reason in str(exc), str(exc))
        else:
            raise AssertionError((action, amount, "not rejected"))
    pd.testing.assert_frame_equal(previous, reconcile(lines, events, at(16)))
    print("PASS 6 bad batches rejected at receipt; prior cut reproducible; clean rerun stable")


def check_csv():
    # A blank for a withdrawal must not force the other amounts through float64.
    big = 2**53 + 1
    text = (
        "warehouse,sku,effective_at,received_at,revision,cents,action\n"
        f"E,000042,{at(0)},{at(0)},1,{big},SET\n"
        f"E,000042,{at(3)},{at(3)},1,,WITHDRAW\n"
        f"E,000042,{at(9)},{at(9)},1,0,SET\n"
    )
    inferred = pd.read_csv(StringIO(text))
    check(int(inferred.cents[0]) == big - 1 and inferred.sku[0] == 42, "inference control")
    typed = pd.read_csv(StringIO(text), keep_default_na=False, na_values={"cents": [""]},
                        dtype={"warehouse": "string", "sku": "string", "action": "string",
                               "revision": "Int64", "cents": "Int64"})
    lines = orders([("O", str(t), "E", "000042", at(t), price)
                    for t, price in [(0, big), (3, big), (9, 0)]])
    out = reconcile(lines, typed, at(10), require_action=True)
    check(out.audit_status.tolist() == ["MATCH", "WITHDRAWN", "MATCH"], "CSV transition")
    check(out.audit_cents.iloc[0] == big and pd.isna(out.audit_cents.iloc[1])
          and out.audit_cents.iloc[2] == 0, "CSV precision")
    print(f"PASS CSV inferred={int(inferred.cents[0])} typed={big} -> withdrawn -> 0 SKU=000042")


def check_oracle():
    # Independent scan over the original events, including a long suspension,
    # an older withdrawal arriving after a newer price and simultaneous receipts.
    rng = random.Random(642)
    source = [
        ("E", "01", at(0), at(0), 1, 1000, "SET"),
        ("E", "01", at(2), at(3), 2, None, "WITHDRAW"),
        ("E", "1", at(1), at(9), 8, None, "WITHDRAW"),
        ("E", "1", at(4), at(4), 1, 0, "SET"),
        ("E", "1", at(4), at(10), 2, 10, "SET"),
        ("E", "1", at(4), at(10), 3, None, "WITHDRAW"),
    ]
    for sku in ("01", "1"):
        for effect in range(0, 46, 3):
            for revision in (1, 2, 3):
                cents = rng.choice([None, 0, 500, 2**53 + 1])
                source.append(("W", sku, at(effect), at(effect + rng.randint(-5, 20)),
                               revision, cents, "WITHDRAW" if cents is None else "SET"))
    rng.shuffle(source)
    rows = [(f"{w}-{sku}-{s}", "a", w, sku, at(s), 1000)
            for w in ("E", "W") for sku in ("01", "1") for s in range(-1, 51)]
    rng.shuffle(rows)
    checks = 0
    for cut in (at(50), at(70)):
        result = reconcile(orders(rows), history(source), cut)
        check(len(result) == len(rows), "order line count")
        for row in result.itertuples():
            for view, known in (("then", row.ordered_at), ("audit", cut)):
                candidates = (q for q in source if q[:2] == (row.warehouse, row.sku)
                              and q[2] <= row.ordered_at and q[3] <= known)
                winner = max(candidates, key=lambda q: (q[2], q[4]), default=None)
                status, price = "NO_QUOTE", None
                if winner:
                    _, _, effect, receipt, revision, cents, action = winner
                    check(getattr(row, view + "_effective_at") == effect, "effect")
                    check(getattr(row, view + "_received_at") == receipt, "receipt")
                    check(getattr(row, view + "_revision") == revision, "revision")
                    if action == "WITHDRAW":
                        status = "WITHDRAWN"
                    elif row.ordered_at - effect > timedelta(seconds=30):
                        status = "STALE"
                    else:
                        price = cents
                        status = "MATCH" if price == row.snapshot_cents else "DIFFERENT"
                check(getattr(row, view + "_status") == status, (row.order_id, view, status))
                amount = getattr(row, view + "_cents")
                delta = getattr(row, view + "_delta")
                if price is None:
                    check(pd.isna(amount) and pd.isna(delta), "reference must be absent")
                else:
                    check(amount == price and delta == row.snapshot_cents - price, "price or delta")
                checks += 1
    print(f"PASS {checks} independent checks across two cuts and two views")


if __name__ == "__main__":
    check_example()
    check_feed_contract()
    check_rejections()
    check_csv()
    check_oracle()
